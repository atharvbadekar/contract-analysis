from dataclasses import dataclass
from typing import Iterable, Optional
import time
import jwt
from jwt import PyJWKClient
from fastapi import Depends, Header
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
import httpx

from app.core.config import Settings, get_settings
from app.core.exceptions import AuthenticationError, AuthorizationError


security_scheme = HTTPBearer(auto_error=False)

ALL_ROLES = ("Owner", "Administrator", "Analyst", "Reviewer", "Viewer")
WRITE_ROLES = ("Owner", "Administrator", "Analyst")
REVIEW_ROLES = ("Owner", "Administrator", "Analyst", "Reviewer")
ADMIN_ROLES = ("Owner", "Administrator")


@dataclass(frozen=True)
class CurrentUser:
    user_id: str
    email: str
    organization_id: str
    role: str
    access_token: str

    def has_role(self, allowed: Iterable[str]) -> bool:
        return self.role in set(allowed)


class SupabaseTokenVerifier:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._jwks_client: Optional[PyJWKClient] = None
        self._jwks_url = (
            f"{settings.supabase_url.rstrip('/')}/auth/v1/.well-known/jwks.json"
            if settings.supabase_url
            else ""
        )

    def _get_jwks_client(self) -> Optional[PyJWKClient]:
        if not self._jwks_url:
            return None
        if self._jwks_client is None:
            self._jwks_client = PyJWKClient(self._jwks_url, cache_keys=True, lifespan=3600)
        return self._jwks_client

    async def verify_token(self, token: str) -> dict:
        if not self.settings.is_supabase_configured:
            raise AuthenticationError("Supabase authentication is not configured on the server.")

        expected_issuer = f"{self.settings.supabase_url.rstrip('/')}/auth/v1"

        # 1. Try asymmetric JWKS verification (modern Supabase RS256 / ES256 keys)
        try:
            unverified_header = jwt.get_unverified_header(token)
            alg = unverified_header.get("alg", "")
            if alg in ("RS256", "ES256", "EdDSA") and self._jwks_url:
                client = self._get_jwks_client()
                if client is not None:
                    signing_key = client.get_signing_key_from_jwt(token)
                    payload = jwt.decode(
                        token,
                        signing_key.key,
                        algorithms=[alg],
                        audience="authenticated",
                        issuer=expected_issuer,
                    )
                    if payload.get("exp", 0) < time.time():
                        raise AuthenticationError("Token expired")
                    return payload
        except jwt.PyJWTError:
            pass
        except Exception:
            pass

        # 2. Fallback: verify token directly via Supabase Auth /auth/v1/user endpoint
        # This validates signature, expiration, and session revocation authoritatively on Supabase.
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                resp = await client.get(
                    f"{expected_issuer}/user",
                    headers={
                        "Authorization": f"Bearer {token}",
                        "apikey": self.settings.supabase_anon_key,
                    },
                )
            if resp.status_code != 200:
                raise AuthenticationError("Invalid or expired Supabase access token.")
            user_data = resp.json()
            if not user_data.get("id"):
                raise AuthenticationError("Authenticated token missing user subject.")
            return {
                "sub": user_data["id"],
                "email": user_data.get("email", ""),
                "aud": "authenticated",
                "iss": expected_issuer,
            }
        except AuthenticationError:
            raise
        except httpx.HTTPError as exc:
            raise AuthenticationError(f"Unable to verify authentication with Supabase: {exc}") from exc


_verifier_instance: Optional[SupabaseTokenVerifier] = None


def get_token_verifier(settings: Settings = Depends(get_settings)) -> SupabaseTokenVerifier:
    global _verifier_instance
    if _verifier_instance is None:
        _verifier_instance = SupabaseTokenVerifier(settings)
    return _verifier_instance


async def get_current_user(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(security_scheme),
    x_organization_id: Optional[str] = Header(default=None, alias="X-Organization-ID"),
    settings: Settings = Depends(get_settings),
    verifier: SupabaseTokenVerifier = Depends(get_token_verifier),
) -> CurrentUser:
    if not credentials or credentials.scheme.lower() != "bearer" or not credentials.credentials:
        raise AuthenticationError("Missing Bearer authentication token.")

    token = credentials.credentials.strip()
    claims = await verifier.verify_token(token)
    user_id = claims.get("sub")
    if not user_id:
        raise AuthenticationError("Invalid token subject.")
    email = claims.get("email", "")

    # Resolve organization membership using Supabase (never trust frontend user_id)
    from app.services.supabase_client import get_db_provider_for_settings

    db = get_db_provider_for_settings(settings)
    membership = db.get_user_organization_membership(
        user_id=user_id,
        preferred_org_id=x_organization_id,
        user_token=token,
    )
    if not membership:
        raise AuthorizationError("No active organization membership found for this account.")

    return CurrentUser(
        user_id=user_id,
        email=email,
        organization_id=membership["organization_id"],
        role=membership["role"],
        access_token=token,
    )


def require_roles(allowed_roles: Iterable[str]):
    allowed = tuple(allowed_roles)

    async def _role_guard(user: CurrentUser = Depends(get_current_user)) -> CurrentUser:
        if not user.has_role(allowed):
            raise AuthorizationError(f"Operation requires one of roles: {', '.join(allowed)}")
        return user

    return _role_guard
