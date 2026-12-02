from datetime import datetime, timezone
import json
from typing import Any, Optional
import uuid

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import Response

from ai_engine.orchestration.pipeline import ContractAnalysisOrchestrator
from ai_engine.providers.base import AIProvider
from ai_engine.providers.gemini_provider import FallbackAIProvider, GeminiProvider
from ai_engine.providers.groq_provider import GroqProvider
from ai_engine.reasoning.comparison import compute_contract_diff
from app.auth.security import (
    ADMIN_ROLES,
    ALL_ROLES,
    REVIEW_ROLES,
    WRITE_ROLES,
    CurrentUser,
    get_current_user,
    require_roles,
)
from app.core.config import Settings, get_settings
from app.core.constants import CONTRACT_TYPES, CUAD_41_CATEGORIES, CUAD_SCHEMA_VERSION, EXTENDED_CONTRACT_CATEGORIES
from app.core.exceptions import NotFoundError, OCRRequiredError, ValidationError
from app.reporting.generator import (
    generate_csv_export,
    generate_docx_report,
    generate_json_export,
    generate_pdf_report,
)
from app.schemas.contracts import (
    AnalyzeRequest,
    BudgetUpdateRequest,
    ChatRequest,
    CompareRequest,
    ConsentUpdateRequest,
    ContractUpdateRequest,
    JobAdvanceRequest,
    PlaybookCreateRequest,
    ReportRequest,
    ReviewDecisionRequest,
)
from app.services.document_processor import process_contract_bytes
from app.services.supabase_client import DatabaseAndStorageProvider, get_db_provider


router = APIRouter()

_ai_provider_instance: Optional[AIProvider] = None


def get_ai_provider(
    settings: Settings = Depends(get_settings),
    db: DatabaseAndStorageProvider = Depends(get_db_provider),
) -> AIProvider:
    global _ai_provider_instance
    if _ai_provider_instance is None:
        provider_pref = settings.ai_provider.lower()
        has_groq = settings.is_groq_configured
        has_gemini = settings.is_gemini_configured

        if provider_pref == "gemini" or (has_gemini and not has_groq):
            gem = GeminiProvider(settings=settings, db_provider=db)
            _ai_provider_instance = (
                FallbackAIProvider(primary=gem, fallback=GroqProvider(settings=settings, db_provider=db))
                if has_groq
                else gem
            )
        elif has_groq and has_gemini:
            groq = GroqProvider(settings=settings, db_provider=db)
            gem = GeminiProvider(settings=settings, db_provider=db)
            _ai_provider_instance = (
                FallbackAIProvider(primary=gem, fallback=groq)
                if provider_pref == "auto"
                else FallbackAIProvider(primary=groq, fallback=gem)
            )
        else:
            _ai_provider_instance = GroqProvider(settings=settings, db_provider=db)
    return _ai_provider_instance


# ============================================================
# Health & Readiness
# ============================================================
@router.get("/health", tags=["System"])
def health_check(settings: Settings = Depends(get_settings)) -> dict[str, Any]:
    return {
        "status": "ok",
        "service": settings.app_name,
        "environment": settings.app_env,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


@router.get("/ready", tags=["System"])
def readiness_check(
    settings: Settings = Depends(get_settings),
    db: DatabaseAndStorageProvider = Depends(get_db_provider),
    ai: AIProvider = Depends(get_ai_provider),
) -> dict[str, Any]:
    missing = settings.missing_credentials()
    db_ok = db.health_check() if settings.is_supabase_configured else False
    model_status = ai.get_model_status_summary()
    return {
        "status": "ready" if (not missing and db_ok) else "degraded",
        "missing_credentials": missing,
        "supabase_connected": db_ok,
        "ai_provider": model_status.get("provider"),
        "ai_configured": model_status.get("credentials_configured"),
        "allow_paid_inference": settings.allow_paid_inference,
    }


# ============================================================
# User, Profile, Consent & Organization
# ============================================================
@router.get("/api/v1/me", tags=["Auth & Account"])
def get_me(
    user: CurrentUser = Depends(get_current_user),
    db: DatabaseAndStorageProvider = Depends(get_db_provider),
) -> dict[str, Any]:
    profiles = db.select("profiles", None, filters={"id": user.user_id}, limit=1)
    profile = profiles[0] if profiles else {}
    org = db.get_by_id("organizations", user.organization_id, user.organization_id) or {}
    return {
        "user_id": user.user_id,
        "email": user.email,
        "full_name": profile.get("full_name"),
        "role": user.role,
        "organization_id": user.organization_id,
        "organization_name": org.get("name"),
        "ai_processing_consent": profile.get("ai_processing_consent", False),
        "ai_consent_updated_at": profile.get("ai_consent_updated_at"),
    }


@router.patch("/api/v1/me/consent", tags=["Auth & Account"])
def update_ai_consent(
    body: ConsentUpdateRequest,
    user: CurrentUser = Depends(get_current_user),
    db: DatabaseAndStorageProvider = Depends(get_db_provider),
) -> dict[str, Any]:
    updated = db.update(
        "profiles",
        user.user_id,
        None,
        {
            "ai_processing_consent": body.ai_processing_consent,
            "ai_consent_updated_at": datetime.now(timezone.utc).isoformat(),
        },
    )
    db.log_audit(
        user.organization_id,
        user.user_id,
        "ai_consent_updated",
        "profile",
        user.user_id,
        {"ai_processing_consent": body.ai_processing_consent},
    )
    return {"ai_processing_consent": (updated or {}).get("ai_processing_consent", body.ai_processing_consent)}


@router.delete("/api/v1/me", tags=["Auth & Account"])
def delete_my_account_data(
    user: CurrentUser = Depends(get_current_user),
    db: DatabaseAndStorageProvider = Depends(get_db_provider),
) -> dict[str, Any]:
    db.log_audit(user.organization_id, user.user_id, "account_deletion_requested", "profile", user.user_id)
    # Remove user's organization membership and profile; Supabase Auth user deletion requires Admin Auth API
    if hasattr(db, "admin"):
        try:
            db.admin.auth.admin.delete_user(user.user_id)
            return {"deleted": True, "message": "Account and associated workspace access removed."}
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"Failed to delete auth account: {exc}") from exc
    return {"deleted": False}


@router.get("/api/v1/organization", tags=["Organization"])
def get_organization(
    user: CurrentUser = Depends(get_current_user),
    db: DatabaseAndStorageProvider = Depends(get_db_provider),
) -> dict[str, Any]:
    org = db.get_by_id("organizations", user.organization_id, user.organization_id)
    members = db.select("organization_members", user.organization_id)
    return {"organization": org, "members": members}


@router.patch("/api/v1/organization/budget", tags=["Organization"])
def update_org_budget(
    body: BudgetUpdateRequest,
    user: CurrentUser = Depends(require_roles(ADMIN_ROLES)),
    db: DatabaseAndStorageProvider = Depends(get_db_provider),
) -> dict[str, Any]:
    updated = db.update(
        "organizations",
        user.organization_id,
        None,
        {
            "daily_token_budget": body.daily_token_budget,
            "monthly_request_budget": body.monthly_request_budget,
        },
    )
    db.log_audit(user.organization_id, user.user_id, "budget_updated", "organization", user.organization_id, body.model_dump())
    return {"organization": updated}


# ============================================================
# Dashboard & Reference Taxonomies
# ============================================================
@router.get("/api/v1/dashboard", tags=["Dashboard"])
def get_dashboard(
    user: CurrentUser = Depends(get_current_user),
    db: DatabaseAndStorageProvider = Depends(get_db_provider),
) -> dict[str, Any]:
    org_id = user.organization_id
    contracts = db.select("contracts", org_id, filters={"is_archived": False}, order_by="created_at", desc=True, limit=200)
    jobs = db.select("analysis_jobs", org_id, order_by="created_at", desc=True, limit=100)
    risks = db.select("risk_findings", org_id, order_by="created_at", desc=True, limit=300)
    obligations = db.select("obligations", org_id, order_by="due_date", desc=False, limit=100)
    audits = db.select("audit_events", org_id, order_by="created_at", desc=True, limit=15)

    completed_analyses = sum(1 for c in contracts if c.get("status") == "completed")
    pending_analyses = sum(1 for j in jobs if j.get("status") not in ("completed", "failed", "cancelled"))
    high_priority = [r for r in risks if r.get("severity") in ("Critical", "High")]

    type_dist: dict[str, int] = {}
    for c in contracts:
        ct = c.get("contract_type") or "Other"
        type_dist[ct] = type_dist.get(ct, 0) + 1

    risk_dist = {"Critical": 0, "High": 0, "Medium": 0, "Low": 0, "Informational": 0}
    for r in risks:
        sev = r.get("severity", "Medium")
        if sev in risk_dist:
            risk_dist[sev] += 1

    upcoming_obligations = [o for o in obligations if o.get("due_date")][:10]

    # Honest monthly/daily analysis trends derived from real DB rows
    trend_map: dict[str, int] = {}
    for c in contracts:
        day = str(c.get("created_at", ""))[:10]
        if day:
            trend_map[day] = trend_map.get(day, 0) + 1
    trends = [{"date": d, "contracts": cnt} for d, cnt in sorted(trend_map.items())[-14:]]

    return {
        "metrics": {
            "total_contracts": len(contracts),
            "completed_analyses": completed_analyses,
            "pending_analyses": pending_analyses,
            "high_priority_findings": len(high_priority),
            "upcoming_obligations_count": len(upcoming_obligations),
        },
        "contract_type_distribution": [{"name": k, "value": v} for k, v in type_dist.items()],
        "risk_distribution": [{"name": k, "value": v} for k, v in risk_dist.items()],
        "analysis_trends": trends,
        "upcoming_obligations": upcoming_obligations,
        "recent_activity": audits,
        "recent_contracts": contracts[:8],
    }


@router.get("/api/v1/taxonomies", tags=["System"])
def get_taxonomies() -> dict[str, Any]:
    return {
        "cuad_version": CUAD_SCHEMA_VERSION,
        "cuad_41": CUAD_41_CATEGORIES,
        "extended_categories": EXTENDED_CONTRACT_CATEGORIES,
        "contract_types": CONTRACT_TYPES,
    }


# ============================================================
# Contracts & Upload
# ============================================================
@router.get("/api/v1/contracts", tags=["Contracts"])
def list_contracts(
    search: Optional[str] = Query(default=None),
    contract_type: Optional[str] = Query(default=None),
    status: Optional[str] = Query(default=None),
    include_archived: bool = Query(default=False),
    user: CurrentUser = Depends(get_current_user),
    db: DatabaseAndStorageProvider = Depends(get_db_provider),
) -> dict[str, Any]:
    filters: dict[str, Any] = {}
    if not include_archived:
        filters["is_archived"] = False
    if contract_type:
        filters["contract_type"] = contract_type
    if status:
        filters["status"] = status

    rows = db.select("contracts", user.organization_id, filters=filters, order_by="created_at", desc=True, limit=200)
    if search:
        q = search.lower()
        rows = [
            r
            for r in rows
            if q in (r.get("title") or "").lower()
            or q in (r.get("original_filename") or "").lower()
            or any(q in t.lower() for t in (r.get("tags") or []))
        ]
    return {"contracts": rows}


@router.post("/api/v1/contracts/upload", tags=["Contracts"])
async def upload_contract(
    request: Request,
    file: UploadFile = File(...),
    title: Optional[str] = Form(default=None),
    contract_type: str = Form(default="Other"),
    reviewing_party: str = Form(default="Customer"),
    business_role: str = Form(default="Buyer"),
    governing_jurisdiction: Optional[str] = Form(default=None),
    tags: Optional[str] = Form(default=None),
    contract_id: Optional[str] = Form(default=None),
    user: CurrentUser = Depends(require_roles(WRITE_ROLES)),
    settings: Settings = Depends(get_settings),
    db: DatabaseAndStorageProvider = Depends(get_db_provider),
) -> dict[str, Any]:
    raw_bytes = await file.read()
    filename = file.filename or "contract.txt"

    ocr_required = False
    quality_note = None
    try:
        processed = process_contract_bytes(filename, raw_bytes, file.content_type, settings)
    except OCRRequiredError as ocr_exc:
        # Store metadata safely and clearly report OCR is required
        raise HTTPException(status_code=422, detail={"code": "ocr_required", "message": ocr_exc.message}) from ocr_exc

    org_id = user.organization_id
    parsed_tags = [t.strip() for t in (tags or "").split(",") if t.strip()]

    if contract_id:
        existing_contract = db.get_by_id("contracts", contract_id, org_id)
        if not existing_contract:
            raise NotFoundError("Target contract not found for new version upload.")
        existing_versions = db.select("contract_versions", org_id, filters={"contract_id": contract_id})
        next_ver_num = len(existing_versions) + 1
        contract = existing_contract
    else:
        next_ver_num = 1
        ct_val = contract_type if contract_type in CONTRACT_TYPES else "Other"
        c_rows = db.insert(
            "contracts",
            {
                "organization_id": org_id,
                "uploaded_by": user.user_id,
                "title": (title or processed.title_guess)[:200],
                "original_filename": filename,
                "contract_type": ct_val,
                "reviewing_party": reviewing_party,
                "business_role": business_role,
                "governing_jurisdiction": governing_jurisdiction,
                "tags": parsed_tags,
                "status": "uploaded",
                "is_archived": False,
            },
        )
        contract = c_rows[0]

    import re

    safe_filename = re.sub(r"[^A-Za-z0-9._-]+", "_", filename).strip("._") or "contract"
    version_uuid = str(uuid.uuid4())
    storage_path = f"{org_id}/{contract['id']}/{version_uuid}_{safe_filename}"
    db.upload_bytes("contracts-private", storage_path, raw_bytes, processed.mime_type)

    ver_rows = db.insert(
        "contract_versions",
        {
            "id": version_uuid,
            "contract_id": contract["id"],
            "organization_id": org_id,
            "version_number": next_ver_num,
            "storage_bucket": "contracts-private",
            "storage_path": storage_path,
            "mime_type": processed.mime_type,
            "file_extension": processed.file_extension,
            "file_size_bytes": processed.file_size_bytes,
            "sha256_checksum": processed.sha256_checksum,
            "page_count": processed.page_count,
            "char_count": processed.char_count,
            "word_count": processed.word_count,
            "extraction_quality": processed.extraction_quality,
            "quality_notes": processed.quality_notes or quality_note,
            "normalized_text": processed.normalized_text,
            "uploaded_by": user.user_id,
        },
    )
    version = ver_rows[0]

    # Persist pages
    if processed.pages:
        db.insert(
            "document_pages",
            [
                {
                    "contract_version_id": version["id"],
                    "organization_id": org_id,
                    "page_number": p.page_number,
                    "text_content": p.text,
                    "char_start": p.char_start,
                    "char_end": p.char_end,
                    "char_count": len(p.text),
                }
                for p in processed.pages
            ],
        )

    # Persist sections & map section IDs
    section_id_map: dict[str, str] = {}
    if processed.sections:
        sec_inserted = db.insert(
            "document_sections",
            [
                {
                    "contract_version_id": version["id"],
                    "organization_id": org_id,
                    "section_number": s.section_number,
                    "heading": s.heading,
                    "level": s.level,
                    "page_start": s.page_start,
                    "page_end": s.page_end,
                    "char_start": s.char_start,
                    "char_end": s.char_end,
                    "paragraph_ref": s.paragraph_ref,
                }
                for s in processed.sections
            ],
        )
        for src, ins in zip(processed.sections, sec_inserted):
            section_id_map[src.temp_id] = str(ins["id"])

    # Persist hierarchical chunks (parents first, then children)
    parent_id_map: dict[int, str] = {}
    parent_chunks = [c for c in processed.chunks if c.chunk_type == "parent"]
    if parent_chunks:
        ins_parents = db.insert(
            "document_chunks",
            [
                {
                    "contract_version_id": version["id"],
                    "organization_id": org_id,
                    "section_id": section_id_map.get(c.metadata.get("section_temp_id", "")),
                    "chunk_index": c.chunk_index,
                    "chunk_type": c.chunk_type,
                    "heading": c.heading,
                    "section_number": c.section_number,
                    "page_start": c.page_start,
                    "page_end": c.page_end,
                    "paragraph_ref": c.paragraph_ref,
                    "char_start": c.char_start,
                    "char_end": c.char_end,
                    "token_estimate": c.token_estimate,
                    "content": c.content,
                    "cross_references": c.cross_references,
                    "metadata": c.metadata,
                }
                for c in parent_chunks
            ],
        )
        for c, ins in zip(parent_chunks, ins_parents):
            parent_id_map[c.chunk_index] = str(ins["id"])

    child_chunks = [c for c in processed.chunks if c.chunk_type != "parent"]
    if child_chunks:
        db.insert(
            "document_chunks",
            [
                {
                    "contract_version_id": version["id"],
                    "organization_id": org_id,
                    "section_id": section_id_map.get(c.metadata.get("section_temp_id", "")),
                    "parent_chunk_id": parent_id_map.get(c.parent_temp_index) if c.parent_temp_index is not None else None,
                    "chunk_index": c.chunk_index,
                    "chunk_type": c.chunk_type,
                    "heading": c.heading,
                    "section_number": c.section_number,
                    "page_start": c.page_start,
                    "page_end": c.page_end,
                    "paragraph_ref": c.paragraph_ref,
                    "char_start": c.char_start,
                    "char_end": c.char_end,
                    "token_estimate": c.token_estimate,
                    "content": c.content,
                    "cross_references": c.cross_references,
                    "metadata": c.metadata,
                }
                for c in child_chunks
            ],
        )

    contract = db.update(
        "contracts",
        contract["id"],
        org_id,
        {"latest_version_id": version["id"]},
    ) or contract

    db.log_audit(
        org_id,
        user.user_id,
        "contract_uploaded",
        "contract",
        contract["id"],
        {"filename": filename, "checksum": processed.sha256_checksum, "version_number": next_ver_num},
        ip_address=request.client.host if request.client else None,
    )

    return {
        "contract": contract,
        "version": {k: v for k, v in version.items() if k != "normalized_text"},
        "stats": {
            "page_count": processed.page_count,
            "section_count": len(processed.sections),
            "chunk_count": len(processed.chunks),
            "word_count": processed.word_count,
            "extraction_quality": processed.extraction_quality,
            "ocr_required": ocr_required,
        },
    }


@router.get("/api/v1/contracts/{contract_id}", tags=["Contracts"])
def get_contract_detail(
    contract_id: str,
    user: CurrentUser = Depends(get_current_user),
    db: DatabaseAndStorageProvider = Depends(get_db_provider),
) -> dict[str, Any]:
    contract = db.get_by_id("contracts", contract_id, user.organization_id)
    if not contract:
        raise NotFoundError("Contract not found.")
    versions = db.select(
        "contract_versions",
        user.organization_id,
        filters={"contract_id": contract_id},
        order_by="version_number",
        desc=True,
    )
    sanitized_versions = [{k: v for k, v in ver.items() if k != "normalized_text"} for ver in versions]
    jobs = db.select("analysis_jobs", user.organization_id, filters={"contract_id": contract_id}, order_by="created_at", desc=True, limit=10)
    return {"contract": contract, "versions": sanitized_versions, "jobs": jobs}


@router.patch("/api/v1/contracts/{contract_id}", tags=["Contracts"])
def update_contract_metadata(
    contract_id: str,
    body: ContractUpdateRequest,
    user: CurrentUser = Depends(require_roles(WRITE_ROLES)),
    db: DatabaseAndStorageProvider = Depends(get_db_provider),
) -> dict[str, Any]:
    existing = db.get_by_id("contracts", contract_id, user.organization_id)
    if not existing:
        raise NotFoundError("Contract not found.")
    patch = {k: v for k, v in body.model_dump().items() if v is not None}
    updated = db.update("contracts", contract_id, user.organization_id, patch)
    return {"contract": updated}


@router.delete("/api/v1/contracts/{contract_id}", tags=["Contracts"])
def delete_contract(
    contract_id: str,
    user: CurrentUser = Depends(require_roles(ADMIN_ROLES)),
    db: DatabaseAndStorageProvider = Depends(get_db_provider),
) -> dict[str, Any]:
    contract = db.get_by_id("contracts", contract_id, user.organization_id)
    if not contract:
        raise NotFoundError("Contract not found.")
    versions = db.select("contract_versions", user.organization_id, filters={"contract_id": contract_id})
    for ver in versions:
        try:
            db.delete_storage_object(ver.get("storage_bucket", "contracts-private"), ver["storage_path"])
        except Exception:
            pass
    db.delete("contracts", contract_id, user.organization_id)
    db.log_audit(user.organization_id, user.user_id, "contract_deleted", "contract", contract_id)
    return {"deleted": True, "contract_id": contract_id}


@router.get("/api/v1/contracts/{contract_id}/document-url", tags=["Contracts"])
def get_contract_signed_url(
    contract_id: str,
    user: CurrentUser = Depends(get_current_user),
    db: DatabaseAndStorageProvider = Depends(get_db_provider),
) -> dict[str, Any]:
    contract = db.get_by_id("contracts", contract_id, user.organization_id)
    if not contract or not contract.get("latest_version_id"):
        raise NotFoundError("Contract version not found.")
    version = db.get_by_id("contract_versions", contract["latest_version_id"], user.organization_id)
    if not version:
        raise NotFoundError("Contract version not found.")
    signed_url = db.create_signed_url(version.get("storage_bucket", "contracts-private"), version["storage_path"], expires_in=300)
    return {
        "signed_url": signed_url,
        "mime_type": version.get("mime_type"),
        "file_extension": version.get("file_extension"),
        "expires_in_seconds": 300,
    }


@router.get("/api/v1/contracts/{contract_id}/content", tags=["Contracts"])
def get_contract_structured_content(
    contract_id: str,
    user: CurrentUser = Depends(get_current_user),
    db: DatabaseAndStorageProvider = Depends(get_db_provider),
) -> dict[str, Any]:
    contract = db.get_by_id("contracts", contract_id, user.organization_id)
    if not contract or not contract.get("latest_version_id"):
        raise NotFoundError("Contract version not found.")
    vid = contract["latest_version_id"]
    version = db.get_by_id("contract_versions", vid, user.organization_id)
    pages = db.select("document_pages", user.organization_id, filters={"contract_version_id": vid}, order_by="page_number", desc=False)
    sections = db.select("document_sections", user.organization_id, filters={"contract_version_id": vid}, order_by="char_start", desc=False)
    chunks = db.select("document_chunks", user.organization_id, filters={"contract_version_id": vid}, order_by="chunk_index", desc=False)
    return {
        "version_id": vid,
        "mime_type": (version or {}).get("mime_type"),
        "file_extension": (version or {}).get("file_extension"),
        "page_count": (version or {}).get("page_count"),
        "extraction_quality": (version or {}).get("extraction_quality"),
        "quality_notes": (version or {}).get("quality_notes"),
        "pages": pages,
        "sections": sections,
        "chunks": [c for c in chunks if c.get("chunk_type") != "parent"],
        "normalized_text": (version or {}).get("normalized_text") or "",
    }


# ============================================================
# Analysis Jobs & Resumable Execution
# ============================================================
@router.post("/api/v1/contracts/{contract_id}/analyze", tags=["Analysis"])
def start_contract_analysis(
    contract_id: str,
    body: AnalyzeRequest,
    user: CurrentUser = Depends(require_roles(WRITE_ROLES)),
    db: DatabaseAndStorageProvider = Depends(get_db_provider),
    ai: AIProvider = Depends(get_ai_provider),
) -> dict[str, Any]:
    contract = db.get_by_id("contracts", contract_id, user.organization_id)
    if not contract or not contract.get("latest_version_id"):
        raise NotFoundError("Contract or uploaded version not found.")
    version = db.get_by_id("contract_versions", contract["latest_version_id"], user.organization_id)
    if not version:
        raise NotFoundError("Contract version not found.")

    # Update optional metadata overrides
    patch = {}
    if body.contract_type and body.contract_type in CONTRACT_TYPES:
        patch["contract_type"] = body.contract_type
    if body.reviewing_party:
        patch["reviewing_party"] = body.reviewing_party
    if body.business_role:
        patch["business_role"] = body.business_role
    if body.governing_jurisdiction is not None:
        patch["governing_jurisdiction"] = body.governing_jurisdiction
    if patch:
        contract = db.update("contracts", contract_id, user.organization_id, patch) or contract

    orchestrator = ContractAnalysisOrchestrator(db, ai)
    job = orchestrator.create_analysis_job(
        organization_id=user.organization_id,
        user_id=user.user_id,
        contract=contract,
        version=version,
        analysis_mode=body.analysis_mode,
        playbook_id=body.playbook_id,
        reviewing_party=body.reviewing_party,
        consent_confirmed=body.consent_confirmed,
        redact_pii=body.redact_pii,
        idempotency_key=body.idempotency_key,
    )
    db.log_audit(user.organization_id, user.user_id, "analysis_started", "analysis_job", job["id"], {"mode": body.analysis_mode})
    # Execute initial bounded validation/extraction stages synchronously
    snapshot = orchestrator.advance_job(job["id"], user.organization_id, max_stages=2)
    return snapshot


@router.get("/api/v1/jobs/{job_id}", tags=["Jobs"])
def get_job_status(
    job_id: str,
    user: CurrentUser = Depends(get_current_user),
    db: DatabaseAndStorageProvider = Depends(get_db_provider),
) -> dict[str, Any]:
    job = db.get_by_id("analysis_jobs", job_id, user.organization_id)
    if not job:
        raise NotFoundError("Analysis job not found.")
    stages = db.select("analysis_stages", user.organization_id, filters={"job_id": job_id}, order_by="stage_order", desc=False)
    return {"job": job, "stages": stages}


@router.post("/api/v1/jobs/{job_id}/advance", tags=["Jobs"])
def advance_analysis_job(
    job_id: str,
    body: Optional[JobAdvanceRequest] = None,
    user: CurrentUser = Depends(require_roles(WRITE_ROLES)),
    db: DatabaseAndStorageProvider = Depends(get_db_provider),
    ai: AIProvider = Depends(get_ai_provider),
) -> dict[str, Any]:
    max_stages = body.max_stages if body else 1
    orchestrator = ContractAnalysisOrchestrator(db, ai)
    return orchestrator.advance_job(job_id, user.organization_id, max_stages=max_stages)


@router.post("/api/v1/jobs/{job_id}/resume", tags=["Jobs"])
def resume_analysis_job(
    job_id: str,
    user: CurrentUser = Depends(require_roles(WRITE_ROLES)),
    db: DatabaseAndStorageProvider = Depends(get_db_provider),
    ai: AIProvider = Depends(get_ai_provider),
) -> dict[str, Any]:
    job = db.get_by_id("analysis_jobs", job_id, user.organization_id)
    if not job:
        raise NotFoundError("Analysis job not found.")
    if job["status"] in ("completed", "cancelled"):
        return {"job": job}
    # Reset failed/rate_limited stages back to pending so orchestrator resumes from checkpoint
    stages = db.select("analysis_stages", user.organization_id, filters={"job_id": job_id})
    for st in stages:
        if st["status"] in ("rate_limited", "failed", "running"):
            db.update("analysis_stages", st["id"], user.organization_id, {"status": "pending", "error_message": None})
    db.update("analysis_jobs", job_id, user.organization_id, {"status": "queued", "error_message": None, "lease_owner": None, "lease_expires_at": None})
    orchestrator = ContractAnalysisOrchestrator(db, ai)
    return orchestrator.advance_job(job_id, user.organization_id, max_stages=1)


@router.post("/api/v1/jobs/{job_id}/cancel", tags=["Jobs"])
def cancel_analysis_job(
    job_id: str,
    user: CurrentUser = Depends(require_roles(WRITE_ROLES)),
    db: DatabaseAndStorageProvider = Depends(get_db_provider),
) -> dict[str, Any]:
    job = db.get_by_id("analysis_jobs", job_id, user.organization_id)
    if not job:
        raise NotFoundError("Analysis job not found.")
    updated = db.update("analysis_jobs", job_id, user.organization_id, {"status": "cancelled", "lease_owner": None, "lease_expires_at": None})
    db.log_audit(user.organization_id, user.user_id, "analysis_cancelled", "analysis_job", job_id)
    return {"job": updated}


# ============================================================
# Persisted Analysis Findings Endpoints
# ============================================================
def _get_latest_run(contract_id: str, org_id: str, db: DatabaseAndStorageProvider) -> dict[str, Any]:
    contract = db.get_by_id("contracts", contract_id, org_id)
    if not contract:
        raise NotFoundError("Contract not found.")
    runs = db.select("analysis_runs", org_id, filters={"contract_id": contract_id}, order_by="created_at", desc=True, limit=1)
    if not runs:
        raise NotFoundError("No analysis run exists for this contract yet.")
    return runs[0]


@router.get("/api/v1/contracts/{contract_id}/analysis", tags=["Analysis"])
def get_contract_analysis(
    contract_id: str,
    user: CurrentUser = Depends(get_current_user),
    db: DatabaseAndStorageProvider = Depends(get_db_provider),
) -> dict[str, Any]:
    org_id = user.organization_id
    contract = db.get_by_id("contracts", contract_id, org_id)
    if not contract:
        raise NotFoundError("Contract not found.")
    runs = db.select("analysis_runs", org_id, filters={"contract_id": contract_id}, order_by="created_at", desc=True, limit=1)
    if not runs:
        return {"contract": contract, "run": None}
    run = runs[0]
    run_id = run["id"]
    vid = run["contract_version_id"]

    return {
        "contract": contract,
        "run": run,
        "entities": db.select("extracted_entities", org_id, filters={"analysis_run_id": run_id}),
        "clauses": db.select("clause_findings", org_id, filters={"analysis_run_id": run_id}),
        "risks": db.select("risk_findings", org_id, filters={"analysis_run_id": run_id}),
        "obligations": db.select("obligations", org_id, filters={"analysis_run_id": run_id}),
        "missing_provisions": db.select("missing_provisions", org_id, filters={"analysis_run_id": run_id}),
        "contradictions": db.select("contradictions", org_id, filters={"analysis_run_id": run_id}),
        "verifications": db.select("claim_verifications", org_id, filters={"analysis_run_id": run_id}),
        "evidence_spans": db.select("evidence_spans", org_id, filters={"contract_version_id": vid}),
        "reviews": db.select("review_decisions", org_id, order_by="created_at", desc=True, limit=100),
        "audits": db.select("audit_events", org_id, filters={"resource_id": contract_id}, order_by="created_at", desc=True, limit=50),
    }


@router.get("/api/v1/contracts/{contract_id}/clauses", tags=["Analysis"])
def get_contract_clauses(
    contract_id: str,
    user: CurrentUser = Depends(get_current_user),
    db: DatabaseAndStorageProvider = Depends(get_db_provider),
) -> dict[str, Any]:
    run = _get_latest_run(contract_id, user.organization_id, db)
    clauses = db.select("clause_findings", user.organization_id, filters={"analysis_run_id": run["id"]})
    return {"analysis_run_id": run["id"], "clauses": clauses}


@router.get("/api/v1/contracts/{contract_id}/risks", tags=["Analysis"])
def get_contract_risks(
    contract_id: str,
    user: CurrentUser = Depends(get_current_user),
    db: DatabaseAndStorageProvider = Depends(get_db_provider),
) -> dict[str, Any]:
    run = _get_latest_run(contract_id, user.organization_id, db)
    risks = db.select("risk_findings", user.organization_id, filters={"analysis_run_id": run["id"]})
    return {"analysis_run_id": run["id"], "risk_score": run.get("risk_score"), "breakdown": run.get("risk_score_breakdown"), "risks": risks}


@router.get("/api/v1/contracts/{contract_id}/obligations", tags=["Analysis"])
def get_contract_obligations(
    contract_id: str,
    user: CurrentUser = Depends(get_current_user),
    db: DatabaseAndStorageProvider = Depends(get_db_provider),
) -> dict[str, Any]:
    run = _get_latest_run(contract_id, user.organization_id, db)
    obligations = db.select("obligations", user.organization_id, filters={"analysis_run_id": run["id"]})
    return {"analysis_run_id": run["id"], "obligations": obligations}


@router.get("/api/v1/obligations/all", tags=["Analysis"])
def list_all_obligations(
    user: CurrentUser = Depends(get_current_user),
    db: DatabaseAndStorageProvider = Depends(get_db_provider),
) -> dict[str, Any]:
    obligations = db.select("obligations", user.organization_id, order_by="due_date", desc=False, limit=300)
    contracts = db.select("contracts", user.organization_id, limit=200)
    runs = db.select("analysis_runs", user.organization_id, limit=200)
    run_to_contract = {r["id"]: r["contract_id"] for r in runs}
    contract_titles = {c["id"]: c["title"] for c in contracts}
    enriched = []
    for o in obligations:
        cid = run_to_contract.get(o.get("analysis_run_id"))
        enriched.append({**o, "contract_id": cid, "contract_title": contract_titles.get(cid, "Contract")})
    return {"obligations": enriched}


@router.get("/api/v1/contracts/{contract_id}/contradictions", tags=["Analysis"])
def get_contract_contradictions(
    contract_id: str,
    user: CurrentUser = Depends(get_current_user),
    db: DatabaseAndStorageProvider = Depends(get_db_provider),
) -> dict[str, Any]:
    run = _get_latest_run(contract_id, user.organization_id, db)
    contradictions = db.select("contradictions", user.organization_id, filters={"analysis_run_id": run["id"]})
    missing = db.select("missing_provisions", user.organization_id, filters={"analysis_run_id": run["id"]})
    return {"analysis_run_id": run["id"], "contradictions": contradictions, "missing_provisions": missing}


@router.get("/api/v1/contracts/{contract_id}/evidence", tags=["Analysis"])
def get_contract_evidence(
    contract_id: str,
    user: CurrentUser = Depends(get_current_user),
    db: DatabaseAndStorageProvider = Depends(get_db_provider),
) -> dict[str, Any]:
    contract = db.get_by_id("contracts", contract_id, user.organization_id)
    if not contract or not contract.get("latest_version_id"):
        raise NotFoundError("Contract version not found.")
    spans = db.select("evidence_spans", user.organization_id, filters={"contract_version_id": contract["latest_version_id"]})
    return {"evidence_spans": spans}


# ============================================================
# Contract Assistant Chat (Grounded QA)
# ============================================================
@router.get("/api/v1/contracts/{contract_id}/chat", tags=["Assistant"])
def get_chat_history(
    contract_id: str,
    user: CurrentUser = Depends(get_current_user),
    db: DatabaseAndStorageProvider = Depends(get_db_provider),
) -> dict[str, Any]:
    sessions = db.select("chat_sessions", user.organization_id, filters={"contract_id": contract_id}, order_by="created_at", desc=True, limit=1)
    if not sessions:
        return {"session": None, "messages": []}
    messages = db.select("chat_messages", user.organization_id, filters={"session_id": sessions[0]["id"]}, order_by="created_at", desc=False)
    return {"session": sessions[0], "messages": messages}


@router.post("/api/v1/contracts/{contract_id}/chat", tags=["Assistant"])
def chat_with_contract(
    contract_id: str,
    body: ChatRequest,
    user: CurrentUser = Depends(require_roles(ALL_ROLES)),
    db: DatabaseAndStorageProvider = Depends(get_db_provider),
    ai: AIProvider = Depends(get_ai_provider),
) -> dict[str, Any]:
    if not body.consent_confirmed:
        raise ValidationError("External AI inference consent is required to ask contract questions.")
    contract = db.get_by_id("contracts", contract_id, user.organization_id)
    if not contract or not contract.get("latest_version_id"):
        raise NotFoundError("Contract not found.")
    version = db.get_by_id("contract_versions", contract["latest_version_id"], user.organization_id)
    if not version:
        raise NotFoundError("Contract version not found.")

    session_id = body.session_id
    if not session_id:
        existing_sessions = db.select("chat_sessions", user.organization_id, filters={"contract_id": contract_id}, limit=1)
        if existing_sessions:
            session_id = existing_sessions[0]["id"]
        else:
            s_rows = db.insert(
                "chat_sessions",
                {
                    "organization_id": user.organization_id,
                    "contract_id": contract_id,
                    "user_id": user.user_id,
                    "title": f"Assistant: {contract['title'][:50]}",
                },
            )
            session_id = s_rows[0]["id"]

    db.insert(
        "chat_messages",
        {
            "session_id": session_id,
            "organization_id": user.organization_id,
            "role": "user",
            "content": body.question,
        },
    )

    orchestrator = ContractAnalysisOrchestrator(db, ai)
    result = orchestrator.answer_contract_question(user.organization_id, contract, version, body.question)

    db.insert(
        "chat_messages",
        {
            "session_id": session_id,
            "organization_id": user.organization_id,
            "role": "assistant",
            "content": result["direct_answer"],
            "structured_response": result,
            "evidence_span_ids": result.get("evidence_span_ids") or [],
            "verification_status": result["verification_status"],
            "requires_human_review": result["requires_human_review"],
        },
    )
    return {"session_id": session_id, **result}


# ============================================================
# Contract Comparison
# ============================================================
@router.post("/api/v1/contracts/compare", tags=["Comparison"])
def compare_contracts(
    body: CompareRequest,
    user: CurrentUser = Depends(get_current_user),
    db: DatabaseAndStorageProvider = Depends(get_db_provider),
    ai: AIProvider = Depends(get_ai_provider),
) -> dict[str, Any]:
    ca = db.get_by_id("contracts", body.contract_a_id, user.organization_id)
    cb = db.get_by_id("contracts", body.contract_b_id, user.organization_id)
    if not ca or not cb:
        raise NotFoundError("One or both contracts not found.")
    va_id = body.version_a_id or ca.get("latest_version_id")
    vb_id = body.version_b_id or cb.get("latest_version_id")
    va = db.get_by_id("contract_versions", va_id, user.organization_id) if va_id else None
    vb = db.get_by_id("contract_versions", vb_id, user.organization_id) if vb_id else None
    if not va or not vb:
        raise NotFoundError("Contract versions missing for comparison.")

    secs_a = db.select("document_sections", user.organization_id, filters={"contract_version_id": va["id"]}, order_by="char_start", desc=False)
    secs_b = db.select("document_sections", user.organization_id, filters={"contract_version_id": vb["id"]}, order_by="char_start", desc=False)
    text_a = va.get("normalized_text") or ""
    text_b = vb.get("normalized_text") or ""

    # Populate section texts from normalized_text offsets
    for s in secs_a:
        s["text"] = text_a[s.get("char_start", 0) : s.get("char_end", 0)]
    for s in secs_b:
        s["text"] = text_b[s.get("char_start", 0) : s.get("char_end", 0)]

    use_ai = bool(body.explain_with_ai and body.consent_confirmed)
    diff_result = compute_contract_diff(
        secs_a,
        secs_b,
        text_a,
        text_b,
        ai_provider=ai if use_ai else None,
        explain_with_ai=use_ai,
        organization_id=user.organization_id,
    )
    return {
        "contract_a": {"id": ca["id"], "title": ca["title"], "version_id": va["id"]},
        "contract_b": {"id": cb["id"], "title": cb["title"], "version_id": vb["id"]},
        **diff_result,
    }


# ============================================================
# Human Review Decisions
# ============================================================
@router.post("/api/v1/findings/{finding_id}/review", tags=["Human Review"])
def submit_review_decision(
    finding_id: str,
    body: ReviewDecisionRequest,
    user: CurrentUser = Depends(require_roles(REVIEW_ROLES)),
    db: DatabaseAndStorageProvider = Depends(get_db_provider),
) -> dict[str, Any]:
    rows = db.insert(
        "review_decisions",
        {
            "organization_id": user.organization_id,
            "finding_type": body.finding_type,
            "finding_id": finding_id,
            "reviewer_id": user.user_id,
            "decision": body.decision,
            "reviewer_notes": body.reviewer_notes,
            "edited_content": body.edited_content,
        },
    )
    table_map = {"clause": "clause_findings", "risk": "risk_findings"}
    tbl = table_map.get(body.finding_type)
    if tbl and body.decision == "approved":
        db.update(tbl, finding_id, user.organization_id, {"requires_human_review": False})
    db.log_audit(user.organization_id, user.user_id, "finding_reviewed", body.finding_type, finding_id, {"decision": body.decision})
    return {"review": rows[0]}


# ============================================================
# Reports & Exports
# ============================================================
@router.post("/api/v1/contracts/{contract_id}/reports", tags=["Reports"])
def generate_report(
    contract_id: str,
    body: ReportRequest,
    user: CurrentUser = Depends(require_roles(ALL_ROLES)),
    db: DatabaseAndStorageProvider = Depends(get_db_provider),
) -> dict[str, Any]:
    org_id = user.organization_id
    contract = db.get_by_id("contracts", contract_id, org_id)
    if not contract:
        raise NotFoundError("Contract not found.")
    run = _get_latest_run(contract_id, org_id, db)
    version = db.get_by_id("contract_versions", run["contract_version_id"], org_id)
    playbook = None
    if run.get("playbook_id"):
        pb_rows = db.select("business_playbooks", None, filters={"id": run["playbook_id"]}, limit=1)
        playbook = pb_rows[0] if pb_rows else None

    bundle = {
        "contract": contract,
        "version": {k: v for k, v in (version or {}).items() if k != "normalized_text"},
        "run": run,
        "playbook": playbook,
        "entities": db.select("extracted_entities", org_id, filters={"analysis_run_id": run["id"]}),
        "clauses": db.select("clause_findings", org_id, filters={"analysis_run_id": run["id"]}),
        "risks": db.select("risk_findings", org_id, filters={"analysis_run_id": run["id"]}),
        "obligations": db.select("obligations", org_id, filters={"analysis_run_id": run["id"]}),
        "missing_provisions": db.select("missing_provisions", org_id, filters={"analysis_run_id": run["id"]}),
        "contradictions": db.select("contradictions", org_id, filters={"analysis_run_id": run["id"]}),
        "evidence_spans": db.select("evidence_spans", org_id, filters={"contract_version_id": run["contract_version_id"]}),
    }

    if body.file_format == "pdf":
        file_bytes = generate_pdf_report(bundle, report_type=body.report_type)
        mime = "application/pdf"
    elif body.file_format == "docx":
        file_bytes = generate_docx_report(bundle, report_type=body.report_type)
        mime = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    elif body.file_format == "csv":
        file_bytes = generate_csv_export(bundle)
        mime = "text/csv"
    else:
        file_bytes = generate_json_export(bundle)
        mime = "application/json"

    report_id = str(uuid.uuid4())
    storage_path = f"{org_id}/{contract_id}/report_{report_id}_{body.report_type}.{body.file_format}"
    db.upload_bytes("reports-private", storage_path, file_bytes, mime)

    rep_rows = db.insert(
        "reports",
        {
            "id": report_id,
            "organization_id": org_id,
            "contract_id": contract_id,
            "analysis_run_id": run["id"],
            "report_type": body.report_type,
            "file_format": body.file_format,
            "storage_bucket": "reports-private",
            "storage_path": storage_path,
            "file_size_bytes": len(file_bytes),
            "generated_by": user.user_id,
        },
    )
    db.log_audit(org_id, user.user_id, "report_generated", "report", report_id, {"format": body.file_format, "type": body.report_type})
    return {"report": rep_rows[0], "download_url": f"/api/v1/reports/{report_id}/download"}


@router.get("/api/v1/contracts/{contract_id}/reports", tags=["Reports"])
def list_contract_reports(
    contract_id: str,
    user: CurrentUser = Depends(get_current_user),
    db: DatabaseAndStorageProvider = Depends(get_db_provider),
) -> dict[str, Any]:
    reports = db.select("reports", user.organization_id, filters={"contract_id": contract_id}, order_by="created_at", desc=True)
    return {"reports": reports}


@router.get("/api/v1/reports/{report_id}/download", tags=["Reports"])
def download_report(
    report_id: str,
    user: CurrentUser = Depends(get_current_user),
    db: DatabaseAndStorageProvider = Depends(get_db_provider),
) -> Response:
    report = db.get_by_id("reports", report_id, user.organization_id)
    if not report:
        raise NotFoundError("Report not found.")
    file_bytes = db.download_bytes(report.get("storage_bucket", "reports-private"), report["storage_path"])
    fmt = report["file_format"]
    mime_map = {
        "pdf": "application/pdf",
        "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        "csv": "text/csv",
        "json": "application/json",
    }
    filename = f"AEGIS_AI_{report['report_type']}_{report['contract_id'][:8]}.{fmt}"
    return Response(
        content=file_bytes,
        media_type=mime_map.get(fmt, "application/octet-stream"),
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


# ============================================================
# Business Playbooks
# ============================================================
@router.get("/api/v1/playbooks", tags=["Playbooks"])
def list_playbooks(
    user: CurrentUser = Depends(get_current_user),
    db: DatabaseAndStorageProvider = Depends(get_db_provider),
) -> dict[str, Any]:
    system_pbs = db.select("business_playbooks", None, filters={"organization_id": None})
    org_pbs = db.select("business_playbooks", user.organization_id, order_by="created_at", desc=True)
    return {"playbooks": org_pbs + system_pbs}


@router.post("/api/v1/playbooks", tags=["Playbooks"])
def create_playbook(
    body: PlaybookCreateRequest,
    user: CurrentUser = Depends(require_roles(WRITE_ROLES)),
    db: DatabaseAndStorageProvider = Depends(get_db_provider),
) -> dict[str, Any]:
    rows = db.insert(
        "business_playbooks",
        {
            "organization_id": user.organization_id,
            "is_default": False,
            "is_illustrative": False,
            "created_by": user.user_id,
            **body.model_dump(),
        },
    )
    return {"playbook": rows[0]}


# ============================================================
# Models, API Usage & Research Evaluation
# ============================================================
@router.get("/api/v1/models/status", tags=["Models & Usage"])
def get_models_status(
    refresh: bool = Query(default=False),
    user: CurrentUser = Depends(get_current_user),
    ai: AIProvider = Depends(get_ai_provider),
) -> dict[str, Any]:
    if refresh:
        ai.discover_and_validate_models()
    return ai.get_model_status_summary()


@router.get("/api/v1/usage", tags=["Models & Usage"])
def get_api_usage(
    user: CurrentUser = Depends(get_current_user),
    db: DatabaseAndStorageProvider = Depends(get_db_provider),
) -> dict[str, Any]:
    org_id = user.organization_id
    org = db.get_by_id("organizations", org_id, org_id) or {}
    rows = db.select("api_usage", org_id, order_by="created_at", desc=True, limit=500)
    jobs = db.select("analysis_jobs", org_id, filters={"status": "completed"}, limit=500)

    by_model: dict[str, dict[str, int]] = {}
    in_tok = out_tok = tot_tok = rate_limits = failed = 0
    for r in rows:
        mid = r.get("model_id", "unknown")
        if mid not in by_model:
            by_model[mid] = {"requests": 0, "input_tokens": 0, "output_tokens": 0, "total_tokens": 0}
        by_model[mid]["requests"] += 1
        by_model[mid]["input_tokens"] += int(r.get("input_tokens", 0))
        by_model[mid]["output_tokens"] += int(r.get("output_tokens", 0))
        by_model[mid]["total_tokens"] += int(r.get("total_tokens", 0))
        in_tok += int(r.get("input_tokens", 0))
        out_tok += int(r.get("output_tokens", 0))
        tot_tok += int(r.get("total_tokens", 0))
        if r.get("status") == "rate_limited":
            rate_limits += 1
        elif r.get("status") == "error":
            failed += 1

    return {
        "summary": {
            "requests_made": len(rows),
            "input_tokens": in_tok,
            "output_tokens": out_tok,
            "total_tokens": tot_tok,
            "analysis_jobs_completed": len(jobs),
            "rate_limit_events": rate_limits,
            "failed_requests": failed,
            "by_model": by_model,
            "daily_token_budget": org.get("daily_token_budget", 150000),
            "monthly_request_budget": org.get("monthly_request_budget", 10000),
        },
        "recent_events": rows[:40],
    }


@router.get("/api/v1/evaluation/results", tags=["Research"])
def get_evaluation_results(
    user: CurrentUser = Depends(get_current_user),
    db: DatabaseAndStorageProvider = Depends(get_db_provider),
) -> dict[str, Any]:
    results = db.select("evaluation_runs", user.organization_id, order_by="created_at", desc=True, limit=100)
    return {"results": results}


@router.post("/api/v1/evaluation/import", tags=["Research"])
async def import_evaluation_result(
    file: UploadFile = File(...),
    user: CurrentUser = Depends(require_roles(WRITE_ROLES)),
    db: DatabaseAndStorageProvider = Depends(get_db_provider),
) -> dict[str, Any]:
    raw = await file.read()
    try:
        payload = json.loads(raw.decode("utf-8"))
    except Exception as exc:
        raise ValidationError(f"Invalid JSON evaluation file: {exc}") from exc

    records = payload if isinstance(payload, list) else [payload]
    to_insert = []
    for rec in records:
        if not isinstance(rec, dict) or not rec.get("experiment_name"):
            raise ValidationError("Each evaluation record must include 'experiment_name' and 'metrics'.")
        to_insert.append(
            {
                "organization_id": user.organization_id,
                "experiment_name": rec["experiment_name"],
                "dataset_name": rec.get("dataset_name", "CUAD"),
                "configuration_name": rec.get("configuration_name", "Proposed System"),
                "sample_count": int(rec.get("sample_count", 0)),
                "metrics": rec.get("metrics", {}),
                "per_category_metrics": rec.get("per_category_metrics", {}),
                "ablation_details": rec.get("ablation_details", {}),
                "error_taxonomy": rec.get("error_taxonomy", {}),
                "created_by": user.user_id,
            }
        )
    inserted = db.insert("evaluation_runs", to_insert)
    return {"imported": len(inserted), "results": inserted}
