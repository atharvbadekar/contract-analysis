from abc import ABC, abstractmethod
from datetime import datetime, timezone
from typing import Any, Optional
from supabase import Client, create_client

from app.core.config import Settings, get_settings
from app.core.exceptions import AuthorizationError, ExternalServiceError, NotFoundError


class DatabaseAndStorageProvider(ABC):
    """Provider abstraction interface allowing Supabase to be replaced in the future."""

    @abstractmethod
    def get_user_organization_membership(
        self, user_id: str, preferred_org_id: Optional[str], user_token: str
    ) -> Optional[dict[str, Any]]:
        pass

    @abstractmethod
    def select(
        self,
        table: str,
        organization_id: Optional[str],
        filters: Optional[dict[str, Any]] = None,
        order_by: Optional[str] = None,
        desc: bool = True,
        limit: Optional[int] = None,
    ) -> list[dict[str, Any]]:
        pass

    @abstractmethod
    def get_by_id(self, table: str, record_id: str, organization_id: str) -> Optional[dict[str, Any]]:
        pass

    @abstractmethod
    def insert(self, table: str, data: dict[str, Any] | list[dict[str, Any]]) -> list[dict[str, Any]]:
        pass

    @abstractmethod
    def update(
        self, table: str, record_id: str, organization_id: Optional[str], data: dict[str, Any]
    ) -> Optional[dict[str, Any]]:
        pass

    @abstractmethod
    def delete(self, table: str, record_id: str, organization_id: str) -> None:
        pass

    @abstractmethod
    def upload_bytes(self, bucket: str, path: str, content: bytes, content_type: str) -> str:
        pass

    @abstractmethod
    def download_bytes(self, bucket: str, path: str) -> bytes:
        pass

    @abstractmethod
    def create_signed_url(self, bucket: str, path: str, expires_in: int = 300) -> str:
        pass

    @abstractmethod
    def delete_storage_object(self, bucket: str, path: str) -> None:
        pass

    @abstractmethod
    def claim_job(self, job_id: str, worker_id: str, lease_seconds: int = 120) -> Optional[dict[str, Any]]:
        pass

    @abstractmethod
    def health_check(self) -> bool:
        pass


class SupabaseProvider(DatabaseAndStorageProvider):
    """Supabase implementation using service-role client with strict explicit organization isolation."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._admin_client: Optional[Client] = None

    @property
    def admin(self) -> Client:
        if not self.settings.supabase_url or not self.settings.supabase_service_role_key:
            raise ExternalServiceError(
                "Supabase credentials (SUPABASE_URL / SUPABASE_SERVICE_ROLE_KEY) are not configured.",
                code="supabase_not_configured",
                status_code=503,
            )
        if self._admin_client is None:
            self._admin_client = create_client(
                self.settings.supabase_url,
                self.settings.supabase_service_role_key,
            )
        return self._admin_client

    def get_user_organization_membership(
        self, user_id: str, preferred_org_id: Optional[str], user_token: str
    ) -> Optional[dict[str, Any]]:
        query = (
            self.admin.table("organization_members")
            .select("organization_id, role")
            .eq("user_id", user_id)
        )
        if preferred_org_id:
            query = query.eq("organization_id", preferred_org_id)
        resp = query.limit(1).execute()
        rows = resp.data or []
        if rows:
            return rows[0]
        if preferred_org_id:
            # Explicit org requested, but user is not a member
            raise AuthorizationError("Access denied for the requested organization.")

        # Self-heal: if user signed up before DB triggers were applied, provision profile + workspace
        try:
            email = ""
            full_name = "Workspace Owner"
            try:
                user_resp = self.admin.auth.admin.get_user_by_id(user_id)
                auth_user = getattr(user_resp, "user", None)
                if auth_user:
                    email = getattr(auth_user, "email", "") or ""
                    meta = getattr(auth_user, "user_metadata", None) or {}
                    full_name = meta.get("full_name") or (email.split("@")[0] if email else full_name)
            except Exception:
                pass

            existing_profile = (
                self.admin.table("profiles").select("id, default_organization_id").eq("id", user_id).limit(1).execute().data
                or []
            )
            if not existing_profile:
                self.admin.table("profiles").insert(
                    {"id": user_id, "email": email, "full_name": full_name}
                ).execute()

            slug = f"org-{user_id.replace('-', '')[:12]}"
            org_rows = (
                self.admin.table("organizations")
                .insert({"name": "Personal Workspace", "slug": slug, "created_by": user_id})
                .execute()
                .data
                or []
            )
            if org_rows:
                org_id = org_rows[0]["id"]
                self.admin.table("organization_members").insert(
                    {"organization_id": org_id, "user_id": user_id, "role": "Owner"}
                ).execute()
                self.admin.table("profiles").update({"default_organization_id": org_id}).eq("id", user_id).execute()
                return {"organization_id": org_id, "role": "Owner"}
        except Exception:
            pass
        return None

    def select(
        self,
        table: str,
        organization_id: Optional[str],
        filters: Optional[dict[str, Any]] = None,
        order_by: Optional[str] = None,
        desc: bool = True,
        limit: Optional[int] = None,
    ) -> list[dict[str, Any]]:
        q = self.admin.table(table).select("*")
        if organization_id is not None:
            q = q.eq("organization_id", organization_id)
        if filters:
            for key, val in filters.items():
                if isinstance(val, list):
                    q = q.in_(key, val)
                elif val is None:
                    q = q.is_(key, "null")
                else:
                    q = q.eq(key, val)
        if order_by:
            q = q.order(order_by, desc=desc)
        if limit:
            q = q.limit(limit)
        return q.execute().data or []

    def get_by_id(self, table: str, record_id: str, organization_id: str) -> Optional[dict[str, Any]]:
        rows = (
            self.admin.table(table)
            .select("*")
            .eq("id", record_id)
            .eq("organization_id", organization_id)
            .limit(1)
            .execute()
            .data
            or []
        )
        return rows[0] if rows else None

    def insert(self, table: str, data: dict[str, Any] | list[dict[str, Any]]) -> list[dict[str, Any]]:
        if isinstance(data, list) and not data:
            return []
        resp = self.admin.table(table).insert(data).execute()
        return resp.data or []

    def update(
        self, table: str, record_id: str, organization_id: Optional[str], data: dict[str, Any]
    ) -> Optional[dict[str, Any]]:
        q = self.admin.table(table).update(data).eq("id", record_id)
        if organization_id is not None:
            q = q.eq("organization_id", organization_id)
        rows = q.execute().data or []
        return rows[0] if rows else None

    def delete(self, table: str, record_id: str, organization_id: str) -> None:
        existing = self.get_by_id(table, record_id, organization_id)
        if not existing:
            raise NotFoundError(f"Record not found in {table}")
        self.admin.table(table).delete().eq("id", record_id).eq("organization_id", organization_id).execute()

    def upload_bytes(self, bucket: str, path: str, content: bytes, content_type: str) -> str:
        try:
            self.admin.storage.from_(bucket).upload(
                path=path,
                file=content,
                file_options={"content-type": content_type, "upsert": "true"},
            )
        except Exception as exc:
            if "bucket" in str(exc).lower() and "not found" in str(exc).lower():
                self.admin.storage.create_bucket(bucket, options={"public": False})
                self.admin.storage.from_(bucket).upload(
                    path=path,
                    file=content,
                    file_options={"content-type": content_type, "upsert": "true"},
                )
            else:
                raise
        return path

    def download_bytes(self, bucket: str, path: str) -> bytes:
        return self.admin.storage.from_(bucket).download(path)

    def create_signed_url(self, bucket: str, path: str, expires_in: int = 300) -> str:
        res = self.admin.storage.from_(bucket).create_signed_url(path, expires_in)
        if isinstance(res, dict):
            return res.get("signedURL") or res.get("signedUrl") or ""
        return str(res)

    def delete_storage_object(self, bucket: str, path: str) -> None:
        self.admin.storage.from_(bucket).remove([path])

    def claim_job(self, job_id: str, worker_id: str, lease_seconds: int = 120) -> Optional[dict[str, Any]]:
        try:
            resp = self.admin.rpc(
                "claim_analysis_job",
                {"p_job_id": job_id, "p_worker_id": worker_id, "p_lease_seconds": lease_seconds},
            ).execute()
            rows = resp.data or []
            return rows[0] if rows else None
        except Exception as exc:
            # Fallback if migration 002_atomic_job_claim.sql has not been applied yet
            if "claim_analysis_job" in str(exc) or "PGRST202" in str(exc):
                from datetime import timedelta

                now = datetime.now(timezone.utc)
                expires = (now + timedelta(seconds=lease_seconds)).isoformat()
                rows = (
                    self.admin.table("analysis_jobs")
                    .update(
                        {
                            "lease_owner": worker_id,
                            "lease_expires_at": expires,
                            "started_at": now.isoformat(),
                            "updated_at": now.isoformat(),
                        }
                    )
                    .eq("id", job_id)
                    .not_.in_("status", ["completed", "failed", "cancelled"])
                    .execute()
                    .data
                    or []
                )
                return rows[0] if rows else None
            raise

    def health_check(self) -> bool:
        try:
            self.admin.table("model_configurations").select("id").limit(1).execute()
            return True
        except Exception:
            return False

    def log_audit(
        self,
        organization_id: str,
        user_id: Optional[str],
        event_type: str,
        resource_type: str,
        resource_id: Optional[str] = None,
        details: Optional[dict[str, Any]] = None,
        ip_address: Optional[str] = None,
    ) -> None:
        try:
            self.insert(
                "audit_events",
                {
                    "organization_id": organization_id,
                    "user_id": user_id,
                    "event_type": event_type,
                    "resource_type": resource_type,
                    "resource_id": resource_id,
                    "details": details or {},
                    "ip_address": ip_address,
                    "created_at": datetime.now(timezone.utc).isoformat(),
                },
            )
        except Exception:
            # Never crash primary workflow on secondary audit insert failure
            pass


_db_provider: Optional[SupabaseProvider] = None


def get_db_provider_for_settings(settings: Settings) -> DatabaseAndStorageProvider:
    global _db_provider
    if _db_provider is None:
        _db_provider = SupabaseProvider(settings)
    return _db_provider


def get_db_provider() -> DatabaseAndStorageProvider:
    return get_db_provider_for_settings(get_settings())
