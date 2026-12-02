from datetime import date, datetime, timezone
import json
import time
from typing import Any, Optional
import uuid

from ai_engine.extraction.deterministic import (
    compute_relative_due_date,
    parse_explicit_date,
    redact_pii_for_inference,
    validate_entity_deterministically,
)
from ai_engine.prompts.templates import (
    CLASSIFICATION_PROMPT_V1,
    CONTRADICTION_DETECTION_PROMPT_V1,
    CORE_SYSTEM_INSTRUCTION,
    ENTITY_EXTRACTION_PROMPT_V1,
    GROUPED_CLAUSE_PROMPT_V1,
    MISSING_PROVISION_PROMPT_V1,
    OBLIGATION_EXTRACTION_PROMPT_V1,
    QA_PROMPT_V1,
    RISK_ANALYSIS_PROMPT_V1,
    SUMMARY_PROMPT_V1,
    wrap_untrusted_evidence,
)
from ai_engine.providers.base import AIProvider
from ai_engine.retrieval.retriever import ContractRetriever
from ai_engine.risk_engine.scorer import compute_transparent_risk_score, deduplicate_risks
from ai_engine.verification.trustworthiness import (
    compute_final_verification_status,
    deterministic_claim_consistency_check,
    verify_and_resolve_evidence,
    verify_claim_with_ai,
)
from app.core.constants import (
    CONTRACT_TYPES,
    CUAD_41_CATEGORIES,
    CUAD_GROUP_ORDER,
    DEFAULT_MISSING_CHECKLIST,
    EXTENDED_CONTRACT_CATEGORIES,
    MISSING_PROVISION_CHECKLISTS,
)
from app.core.exceptions import (
    NotFoundError,
    QuotaExhaustedError,
    RateLimitExceededError,
    ValidationError,
)
from app.services.supabase_client import DatabaseAndStorageProvider


PIPELINE_STAGES = [
    "validating",
    "extracting_text",
    "indexing",
    "extracting_entities",
    "analyzing_clauses",
    "analyzing_risks",
    "extracting_obligations",
    "checking_contradictions",
    "verifying_evidence",
    "generating_summary",
]

FAST_MODE_CORE_CATEGORY_IDS = {
    "cuad_01_document_name",
    "cuad_02_parties",
    "cuad_04_effective_date",
    "cuad_05_expiration_date",
    "cuad_06_renewal_term",
    "cuad_07_notice_period_renewal",
    "cuad_08_governing_law",
    "cuad_10_non_compete",
    "cuad_11_exclusivity",
    "cuad_16_termination_for_convenience",
    "cuad_19_anti_assignment",
    "cuad_24_ip_ownership_assignment",
    "cuad_26_license_grant",
    "cuad_35_uncapped_liability",
    "cuad_36_cap_on_liability",
    "cuad_37_liquidated_damages",
    "cuad_38_warranty_duration",
    "cuad_39_insurance",
}


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class ContractAnalysisOrchestrator:
    def __init__(self, db: DatabaseAndStorageProvider, ai: AIProvider) -> None:
        self.db = db
        self.ai = ai

    def _persist_evidence_spans(
        self,
        raw_evidence: list[dict[str, Any]],
        chunks_by_id: dict[str, dict[str, Any]],
        organization_id: str,
        version_id: str,
    ) -> list[str]:
        verified = verify_and_resolve_evidence(raw_evidence, chunks_by_id)
        if not verified:
            return []
        rows = [
            {
                "organization_id": organization_id,
                "contract_version_id": version_id,
                "chunk_id": ev.chunk_id,
                "page_number": ev.page_number,
                "paragraph_ref": ev.paragraph_ref,
                "char_start": ev.char_start,
                "char_end": ev.char_end,
                "quote": ev.quote,
                "is_exact_match": ev.is_exact_match,
                "match_method": ev.match_method,
            }
            for ev in verified
        ]
        inserted = self.db.insert("evidence_spans", rows)
        return [str(r["id"]) for r in inserted if r.get("id")]

    def _prepare_chunks(self, chunks: list[dict[str, Any]], redact_pii: bool) -> list[dict[str, Any]]:
        if not redact_pii:
            return chunks
        out = []
        for c in chunks:
            copy_c = dict(c)
            copy_c["content"] = redact_pii_for_inference(c.get("content", ""))
            out.append(copy_c)
        return out

    def create_analysis_job(
        self,
        organization_id: str,
        user_id: str,
        contract: dict[str, Any],
        version: dict[str, Any],
        analysis_mode: str,
        playbook_id: Optional[str],
        reviewing_party: Optional[str],
        consent_confirmed: bool,
        redact_pii: bool,
        idempotency_key: Optional[str] = None,
    ) -> dict[str, Any]:
        if not consent_confirmed:
            raise ValidationError("Explicit consent for external AI inference is required before starting analysis.")

        if version.get("extraction_quality") == "ocr_required":
            raise ValidationError("Document requires OCR before analysis can proceed.")

        idem = idempotency_key or f"{version['id']}::{analysis_mode}::{uuid.uuid4().hex[:8]}"

        # Check idempotency
        existing = self.db.select(
            "analysis_jobs",
            organization_id,
            filters={"idempotency_key": idem},
            limit=1,
        )
        if existing:
            return existing[0]

        job_rows = self.db.insert(
            "analysis_jobs",
            {
                "organization_id": organization_id,
                "contract_id": contract["id"],
                "contract_version_id": version["id"],
                "playbook_id": playbook_id,
                "initiated_by": user_id,
                "idempotency_key": idem,
                "analysis_mode": analysis_mode,
                "status": "queued",
                "current_stage": "queued",
                "completed_stages": 0,
                "total_stages": len(PIPELINE_STAGES),
                "progress_percent": 0.0,
                "consent_confirmed": consent_confirmed,
                "redact_pii": redact_pii,
            },
        )
        job = job_rows[0]

        stage_rows = [
            {
                "job_id": job["id"],
                "organization_id": organization_id,
                "stage_name": name,
                "stage_order": idx,
                "status": "pending",
            }
            for idx, name in enumerate(PIPELINE_STAGES, start=1)
        ]
        self.db.insert("analysis_stages", stage_rows)

        model_status = self.ai.get_model_status_summary().get("models", {})
        run_rows = self.db.insert(
            "analysis_runs",
            {
                "job_id": job["id"],
                "organization_id": organization_id,
                "contract_id": contract["id"],
                "contract_version_id": version["id"],
                "playbook_id": playbook_id,
                "analysis_mode": analysis_mode,
                "predicted_contract_type": contract.get("contract_type"),
                "reviewing_party": reviewing_party or contract.get("reviewing_party") or "Customer",
                "primary_model": model_status.get("primary", {}).get("model_id"),
                "fast_model": model_status.get("fast", {}).get("model_id"),
                "verifier_model": model_status.get("verifier", {}).get("model_id"),
                "independent_verifier_used": bool(model_status.get("verifier", {}).get("is_independent_family")),
                "status": "in_progress",
            },
        )
        run = run_rows[0]

        self.db.update(
            "contracts",
            contract["id"],
            organization_id,
            {"status": "processing", "latest_analysis_run_id": run["id"]},
        )
        return job

    def advance_job(self, job_id: str, organization_id: str, max_stages: int = 1) -> dict[str, Any]:
        worker_id = f"worker-{uuid.uuid4().hex[:8]}"
        job = self.db.get_by_id("analysis_jobs", job_id, organization_id)
        if not job:
            raise NotFoundError("Analysis job not found.")

        if job["status"] in ("completed", "cancelled", "failed"):
            return self._job_snapshot(job_id, organization_id)

        claimed = self.db.claim_job(job_id, worker_id, lease_seconds=120)
        if not claimed:
            # Either leased by another active worker or already terminal
            return self._job_snapshot(job_id, organization_id)

        try:
            stages = self.db.select(
                "analysis_stages",
                organization_id,
                filters={"job_id": job_id},
                order_by="stage_order",
                desc=False,
            )
            runs = self.db.select("analysis_runs", organization_id, filters={"job_id": job_id}, limit=1)
            if not runs:
                raise NotFoundError("Analysis run record missing.")
            run = runs[0]
            contract = self.db.get_by_id("contracts", job["contract_id"], organization_id)
            version = self.db.get_by_id("contract_versions", job["contract_version_id"], organization_id)
            if not contract or not version:
                raise NotFoundError("Contract or version missing for analysis job.")

            playbook = (
                self.db.get_by_id("business_playbooks", job["playbook_id"], organization_id)
                if job.get("playbook_id")
                else None
            )
            if not playbook and job.get("playbook_id"):
                # Try system illustrative playbook (organization_id IS NULL)
                pb_rows = self.db.select("business_playbooks", None, filters={"id": job["playbook_id"]}, limit=1)
                playbook = pb_rows[0] if pb_rows else None

            raw_chunks = self.db.select(
                "document_chunks",
                organization_id,
                filters={"contract_version_id": version["id"]},
                order_by="chunk_index",
                desc=False,
            )
            chunks = self._prepare_chunks(raw_chunks, bool(job.get("redact_pii")))
            chunks_by_id = {str(c["id"]): c for c in chunks}

            executed = 0
            for stage in stages:
                if stage["status"] in ("completed", "skipped"):
                    continue
                if executed >= max_stages:
                    break

                # Re-check cancellation before starting next stage
                fresh_job = self.db.get_by_id("analysis_jobs", job_id, organization_id)
                if fresh_job and fresh_job["status"] == "cancelled":
                    break

                stage_name = stage["stage_name"]
                self.db.update(
                    "analysis_jobs",
                    job_id,
                    organization_id,
                    {"status": stage_name, "current_stage": stage_name},
                )
                self.db.update(
                    "analysis_stages",
                    stage["id"],
                    organization_id,
                    {
                        "status": "running",
                        "started_at": _now_iso(),
                        "attempt_count": int(stage.get("attempt_count", 0)) + 1,
                    },
                )

                t0 = time.perf_counter()
                try:
                    summary_meta = self._execute_stage(
                        stage_name=stage_name,
                        job=job,
                        run=run,
                        contract=contract,
                        version=version,
                        playbook=playbook,
                        chunks=chunks,
                        chunks_by_id=chunks_by_id,
                    )
                    latency_ms = int((time.perf_counter() - t0) * 1000)
                    is_partial_stage = bool(summary_meta.pop("_stage_incomplete", False))
                    self.db.update(
                        "analysis_stages",
                        stage["id"],
                        organization_id,
                        {
                            "status": "pending" if is_partial_stage else "completed",
                            "latency_ms": latency_ms,
                            "output_summary": summary_meta,
                            "error_message": None,
                            "completed_at": None if is_partial_stage else _now_iso(),
                        },
                    )
                    executed += 1
                    # Refresh run in case stage updated it
                    run = self.db.select("analysis_runs", organization_id, filters={"id": run["id"]}, limit=1)[0]
                    contract = self.db.get_by_id("contracts", contract["id"], organization_id) or contract
                    if is_partial_stage:
                        break

                except (RateLimitExceededError, QuotaExhaustedError) as rl_exc:
                    self.db.update(
                        "analysis_stages",
                        stage["id"],
                        organization_id,
                        {"status": "rate_limited", "error_message": rl_exc.message},
                    )
                    completed_count = self._count_completed_stages(job_id, organization_id)
                    pct = round((completed_count / len(PIPELINE_STAGES)) * 100.0, 2)
                    self.db.update(
                        "analysis_jobs",
                        job_id,
                        organization_id,
                        {
                            "status": "rate_limited",
                            "completed_stages": completed_count,
                            "progress_percent": pct,
                            "error_message": rl_exc.message,
                            "lease_owner": None,
                            "lease_expires_at": None,
                        },
                    )
                    self.db.update(
                        "contracts",
                        contract["id"],
                        organization_id,
                        {"status": "partially_completed" if completed_count > 0 else "processing"},
                    )
                    return self._job_snapshot(job_id, organization_id)

                except Exception as stage_exc:
                    retries = int(job.get("retry_count", 0)) + 1
                    self.db.update(
                        "analysis_stages",
                        stage["id"],
                        organization_id,
                        {"status": "failed", "error_message": str(stage_exc)},
                    )
                    completed_count = self._count_completed_stages(job_id, organization_id)
                    pct = round((completed_count / len(PIPELINE_STAGES)) * 100.0, 2)
                    final_job_status = "partially_completed" if completed_count >= 3 else "failed"
                    self.db.update(
                        "analysis_jobs",
                        job_id,
                        organization_id,
                        {
                            "status": final_job_status,
                            "retry_count": retries,
                            "completed_stages": completed_count,
                            "progress_percent": pct,
                            "error_message": f"Stage '{stage_name}' failed: {stage_exc}",
                            "lease_owner": None,
                            "lease_expires_at": None,
                        },
                    )
                    self.db.update(
                        "contracts",
                        contract["id"],
                        organization_id,
                        {"status": final_job_status},
                    )
                    self.db.update(
                        "analysis_runs",
                        run["id"],
                        organization_id,
                        {"status": final_job_status},
                    )
                    return self._job_snapshot(job_id, organization_id)

            # Update job completion state cleanly
            completed_count = self._count_completed_stages(job_id, organization_id)
            pct = round((completed_count / len(PIPELINE_STAGES)) * 100.0, 2)
            all_done = completed_count >= len(PIPELINE_STAGES)

            if all_done:
                self.db.update(
                    "analysis_jobs",
                    job_id,
                    organization_id,
                    {
                        "status": "completed",
                        "current_stage": "completed",
                        "completed_stages": completed_count,
                        "progress_percent": 100.0,
                        "completed_at": _now_iso(),
                        "lease_owner": None,
                        "lease_expires_at": None,
                    },
                )
                self.db.update("contracts", contract["id"], organization_id, {"status": "completed"})
                self.db.update("analysis_runs", run["id"], organization_id, {"status": "completed"})
            else:
                # Release lease cleanly so next frontend poll can advance next bounded stage
                next_stage = next((s["stage_name"] for s in stages if s["status"] == "pending"), "queued")
                self.db.update(
                    "analysis_jobs",
                    job_id,
                    organization_id,
                    {
                        "status": next_stage,
                        "completed_stages": completed_count,
                        "progress_percent": pct,
                        "lease_owner": None,
                        "lease_expires_at": None,
                    },
                )

            return self._job_snapshot(job_id, organization_id)

        finally:
            # Ensure lease is never stuck if unexpected exit occurs
            try:
                cur = self.db.get_by_id("analysis_jobs", job_id, organization_id)
                if cur and cur.get("lease_owner") == worker_id:
                    self.db.update(
                        "analysis_jobs",
                        job_id,
                        organization_id,
                        {"lease_owner": None, "lease_expires_at": None},
                    )
            except Exception:
                pass

    def _count_completed_stages(self, job_id: str, organization_id: str) -> int:
        stages = self.db.select("analysis_stages", organization_id, filters={"job_id": job_id})
        return sum(1 for s in stages if s.get("status") in ("completed", "skipped"))

    def _job_snapshot(self, job_id: str, organization_id: str) -> dict[str, Any]:
        job = self.db.get_by_id("analysis_jobs", job_id, organization_id)
        stages = self.db.select(
            "analysis_stages",
            organization_id,
            filters={"job_id": job_id},
            order_by="stage_order",
            desc=False,
        )
        return {"job": job, "stages": stages}

    def _execute_stage(
        self,
        stage_name: str,
        job: dict[str, Any],
        run: dict[str, Any],
        contract: dict[str, Any],
        version: dict[str, Any],
        playbook: Optional[dict[str, Any]],
        chunks: list[dict[str, Any]],
        chunks_by_id: dict[str, dict[str, Any]],
    ) -> dict[str, Any]:
        org_id = job["organization_id"]
        run_id = run["id"]
        version_id = version["id"]
        mode = job.get("analysis_mode", "balanced")
        searchable_chunks = [c for c in chunks if c.get("chunk_type") != "parent"] or chunks

        if stage_name == "validating":
            if not job.get("consent_confirmed"):
                raise ValidationError("AI processing consent missing.")
            if version.get("extraction_quality") == "ocr_required":
                raise ValidationError("OCR required.")
            return {"valid": True, "checksum": version.get("sha256_checksum")}

        if stage_name == "extracting_text":
            return {
                "char_count": version.get("char_count", 0),
                "word_count": version.get("word_count", 0),
                "quality": version.get("extraction_quality"),
            }

        if stage_name == "indexing":
            if not searchable_chunks:
                raise ValidationError("No indexed document chunks found.")
            head_chunks = searchable_chunks[:3]
            prompt = CLASSIFICATION_PROMPT_V1.format(
                contract_types=", ".join(CONTRACT_TYPES),
                evidence_block=wrap_untrusted_evidence(head_chunks),
            )
            resp = self.ai.generate_json(
                system_prompt=CORE_SYSTEM_INSTRUCTION,
                user_prompt=prompt,
                model_role="fast",
                max_tokens=700,
                organization_id=org_id,
                job_id=job["id"],
                operation="contract_classification",
            )
            parsed = resp.parsed_json or {}
            pred_type = parsed.get("contract_type")
            if pred_type not in CONTRACT_TYPES:
                pred_type = contract.get("contract_type") or "Other"
            self.db.update(
                "analysis_runs",
                run_id,
                org_id,
                {"predicted_contract_type": pred_type},
            )
            if contract.get("contract_type") == "Other" and pred_type != "Other":
                self.db.update("contracts", contract["id"], org_id, {"contract_type": pred_type})
            return {"chunk_count": len(searchable_chunks), "predicted_contract_type": pred_type}

        if stage_name == "extracting_entities":
            retriever = ContractRetriever(chunks)
            selected = retriever.retrieve(
                "parties effective date execution date expiration renewal payment amount governing law jurisdiction",
                top_k=6,
            )
            context_chunks = [r.chunk for r in selected] or searchable_chunks[:5]
            prompt = ENTITY_EXTRACTION_PROMPT_V1.format(
                evidence_block=wrap_untrusted_evidence(context_chunks)
            )
            resp = self.ai.generate_json(
                system_prompt=CORE_SYSTEM_INSTRUCTION,
                user_prompt=prompt,
                model_role="fast",
                max_tokens=1600,
                organization_id=org_id,
                job_id=job["id"],
                operation="entity_extraction",
            )
            raw_entities = (resp.parsed_json or {}).get("entities", [])
            source_text = version.get("normalized_text") or ""
            to_insert = []
            for ent in raw_entities:
                if not isinstance(ent, dict):
                    continue
                etype = str(ent.get("entity_type") or "").strip()
                if not etype:
                    continue
                val = ent.get("entity_value")
                status = ent.get("status", "not_found")
                if status not in ("present", "not_found", "ambiguous"):
                    status = "ambiguous"
                det_valid, norm_val, notes = validate_entity_deterministically(etype, val, source_text)
                ev_ids = self._persist_evidence_spans(
                    ent.get("evidence") or [], chunks_by_id, org_id, version_id
                )
                if status == "present" and not ev_ids:
                    status = "ambiguous"
                    notes = (notes or "") + " No exact source quote matched."
                to_insert.append(
                    {
                        "analysis_run_id": run_id,
                        "organization_id": org_id,
                        "entity_type": etype,
                        "entity_value": val,
                        "normalized_value": norm_val or ent.get("normalized_value"),
                        "status": status,
                        "deterministic_valid": det_valid,
                        "validation_notes": notes,
                        "evidence_span_ids": ev_ids,
                    }
                )
            self.db.insert("extracted_entities", to_insert)
            return {"entities_extracted": len(to_insert), "retrieval_mode": retriever.active_mode_label}

        if stage_name == "analyzing_clauses":
            retriever = ContractRetriever(chunks)
            reviewing_party = run.get("reviewing_party") or "Customer"
            contract_type = run.get("predicted_contract_type") or contract.get("contract_type") or "Other"
            existing_clauses = self.db.select("clause_findings", org_id, filters={"analysis_run_id": run_id})
            done_cat_ids = {c.get("category_id") for c in existing_clauses if c.get("category_id")}

            # Group CUAD categories to stay within free-tier API quotas
            groups: dict[str, list[dict[str, Any]]] = {}
            unprocessed_cats: list[dict[str, Any]] = []
            for cat in CUAD_41_CATEGORIES:
                if cat["id"] in done_cat_ids:
                    continue
                if mode == "fast" and cat["id"] not in FAST_MODE_CORE_CATEGORY_IDS:
                    unprocessed_cats.append(cat)
                    continue
                groups.setdefault(cat["group"], []).append(cat)

            inserted_count = 0
            groups_processed_this_call = 0
            max_groups_per_call = 1
            remaining_groups = False

            for grp_name in CUAD_GROUP_ORDER:
                cats = groups.get(grp_name)
                if not cats:
                    continue
                if groups_processed_this_call >= max_groups_per_call:
                    remaining_groups = True
                    break
                query = " ".join(c["name"] + " " + c["description"] for c in cats)
                retrieved = retriever.retrieve(query, top_k=3)
                ctx_chunks = [r.chunk for r in retrieved] or searchable_chunks[:3]
                prompt = GROUPED_CLAUSE_PROMPT_V1.format(
                    reviewing_party=reviewing_party,
                    contract_type=contract_type,
                    categories_json=json.dumps(
                        [{"category_id": c["id"], "category_name": c["name"], "description": c["description"]} for c in cats],
                        ensure_ascii=False,
                    ),
                    evidence_block=wrap_untrusted_evidence(ctx_chunks),
                )
                use_role = "primary" if (mode == "deep" or grp_name in ("liability_and_risk", "ip_and_licensing")) else "fast"
                resp = self.ai.generate_json(
                    system_prompt=CORE_SYSTEM_INSTRUCTION,
                    user_prompt=prompt,
                    model_role=use_role,
                    max_tokens=2048,
                    organization_id=org_id,
                    job_id=job["id"],
                    operation=f"clause_group_{grp_name}",
                )
                findings = (resp.parsed_json or {}).get("findings", [])
                by_id = {f.get("category_id"): f for f in findings if isinstance(f, dict)}

                batch_rows = []
                for cat in cats:
                    f = by_id.get(cat["id"], {})
                    p_status = f.get("presence_status", "not_found")
                    if p_status not in ("present", "not_found", "ambiguous", "conflicting", "not_applicable"):
                        p_status = "ambiguous"
                    ev_ids = self._persist_evidence_spans(
                        f.get("evidence") or [], chunks_by_id, org_id, version_id
                    )
                    v_status = "source_matched" if ev_ids else ("not_applicable" if p_status == "not_found" else "insufficient_evidence")
                    if v_status == "not_applicable":
                        v_status = "human_review_required"
                    batch_rows.append(
                        {
                            "analysis_run_id": run_id,
                            "organization_id": org_id,
                            "taxonomy": "CUAD_41",
                            "category_id": cat["id"],
                            "category_name": cat["name"],
                            "presence_status": p_status,
                            "contractual_fact": f.get("contractual_fact"),
                            "plain_english_explanation": f.get("plain_english_explanation"),
                            "business_implications": f.get("business_implications"),
                            "relevant_parties": f.get("relevant_parties") or [],
                            "conditions": f.get("conditions") or [],
                            "exceptions": f.get("exceptions") or [],
                            "evidence_span_ids": ev_ids,
                            "verification_status": v_status,
                            "requires_human_review": True,
                        }
                    )
                self.db.insert("clause_findings", batch_rows)
                inserted_count += len(batch_rows)
                groups_processed_this_call += 1

            if remaining_groups:
                return {"_stage_incomplete": True, "cuad_processed_batch": inserted_count}

            if unprocessed_cats:
                self.db.insert(
                    "clause_findings",
                    [
                        {
                            "analysis_run_id": run_id,
                            "organization_id": org_id,
                            "taxonomy": "CUAD_41",
                            "category_id": c["id"],
                            "category_name": c["name"],
                            "presence_status": "unprocessed",
                            "plain_english_explanation": "Skipped in Fast analysis mode; run Balanced or Deep mode for full CUAD coverage.",
                            "verification_status": "human_review_required",
                            "requires_human_review": True,
                        }
                        for c in unprocessed_cats
                    ],
                )

            # Extended non-CUAD contract categories (kept separate from CUAD_41)
            remaining_ext = [c for c in EXTENDED_CONTRACT_CATEGORIES if c["id"] not in done_cat_ids]
            if not remaining_ext:
                return {"cuad_processed": inserted_count, "extended_processed": 0}
            ext_query = " ".join(c["name"] + " " + c["description"] for c in remaining_ext)
            ext_chunks = [r.chunk for r in retriever.retrieve(ext_query, top_k=4)] or searchable_chunks[:4]
            ext_prompt = GROUPED_CLAUSE_PROMPT_V1.format(
                reviewing_party=reviewing_party,
                contract_type=contract_type,
                categories_json=json.dumps(
                    [{"category_id": c["id"], "category_name": c["name"], "description": c["description"]} for c in remaining_ext],
                    ensure_ascii=False,
                ),
                evidence_block=wrap_untrusted_evidence(ext_chunks),
            )
            ext_resp = self.ai.generate_json(
                system_prompt=CORE_SYSTEM_INSTRUCTION,
                user_prompt=ext_prompt,
                model_role="fast",
                max_tokens=2048,
                organization_id=org_id,
                job_id=job["id"],
                operation="clause_group_extended",
            )
            ext_by_id = {
                f.get("category_id"): f
                for f in (ext_resp.parsed_json or {}).get("findings", [])
                if isinstance(f, dict)
            }
            ext_rows = []
            for cat in remaining_ext:
                f = ext_by_id.get(cat["id"], {})
                p_status = f.get("presence_status", "not_found")
                if p_status not in ("present", "not_found", "ambiguous", "conflicting", "not_applicable"):
                    p_status = "ambiguous"
                ev_ids = self._persist_evidence_spans(
                    f.get("evidence") or [], chunks_by_id, org_id, version_id
                )
                ext_rows.append(
                    {
                        "analysis_run_id": run_id,
                        "organization_id": org_id,
                        "taxonomy": "CUSTOM_EXTENDED",
                        "category_id": cat["id"],
                        "category_name": cat["name"],
                        "presence_status": p_status,
                        "contractual_fact": f.get("contractual_fact"),
                        "plain_english_explanation": f.get("plain_english_explanation"),
                        "business_implications": f.get("business_implications"),
                        "relevant_parties": f.get("relevant_parties") or [],
                        "conditions": f.get("conditions") or [],
                        "exceptions": f.get("exceptions") or [],
                        "evidence_span_ids": ev_ids,
                        "verification_status": "source_matched" if ev_ids else "human_review_required",
                        "requires_human_review": True,
                    }
                )
            self.db.insert("clause_findings", ext_rows)
            return {"cuad_processed": inserted_count, "extended_processed": len(ext_rows)}

        if stage_name == "analyzing_risks":
            retriever = ContractRetriever(chunks)
            retrieved = retriever.retrieve(
                "liability indemnification renewal termination unilateral amendment intellectual property non-compete payment penalty warranty audit exclusivity",
                top_k=5,
            )
            ctx_chunks = [r.chunk for r in retrieved] or searchable_chunks[:5]
            pb_summary = {
                "name": (playbook or {}).get("name", "Default Illustrative Policy"),
                "preferred_payment_days": (playbook or {}).get("preferred_payment_days", 30),
                "acceptable_liability_cap_months": (playbook or {}).get("acceptable_liability_cap_months", 12),
                "preferred_termination_notice_days": (playbook or {}).get("preferred_termination_notice_days", 30),
                "allow_auto_renewal": (playbook or {}).get("allow_auto_renewal", False),
                "risk_rules": (playbook or {}).get("risk_rules", {}),
            }
            prompt = RISK_ANALYSIS_PROMPT_V1.format(
                reviewing_party=run.get("reviewing_party") or "Customer",
                business_role=contract.get("business_role") or "Buyer",
                playbook_json=json.dumps(pb_summary, ensure_ascii=False),
                evidence_block=wrap_untrusted_evidence(ctx_chunks),
            )
            resp = self.ai.generate_json(
                system_prompt=CORE_SYSTEM_INSTRUCTION,
                user_prompt=prompt,
                model_role="primary",
                max_tokens=2200,
                organization_id=org_id,
                job_id=job["id"],
                operation="risk_analysis",
            )
            raw_risks = (resp.parsed_json or {}).get("risks", [])
            prepared_risks = []
            for r in raw_risks:
                if not isinstance(r, dict):
                    continue
                sev = r.get("severity", "Medium")
                if sev not in ("Critical", "High", "Medium", "Low", "Informational"):
                    sev = "Medium"
                ev_ids = self._persist_evidence_spans(
                    r.get("evidence") or [], chunks_by_id, org_id, version_id
                )
                prepared_risks.append(
                    {
                        "analysis_run_id": run_id,
                        "organization_id": org_id,
                        "risk_category": str(r.get("risk_category") or "Commercial Risk"),
                        "risk_title": str(r.get("risk_title") or "Flagged Clause Risk"),
                        "severity": sev,
                        "affected_party": str(r.get("affected_party") or run.get("reviewing_party") or "Reviewing Party"),
                        "plain_english_explanation": str(r.get("plain_english_explanation") or ""),
                        "business_impact": str(r.get("business_impact") or ""),
                        "conditions": r.get("conditions") or [],
                        "exceptions": r.get("exceptions") or [],
                        "suggested_review_question": r.get("suggested_review_question"),
                        "negotiation_recommendation": r.get("negotiation_recommendation"),
                        "applicable_playbook_rule": r.get("applicable_playbook_rule"),
                        "evidence_span_ids": ev_ids,
                        "verification_status": "source_matched" if ev_ids else "insufficient_evidence",
                        "requires_human_review": True,
                    }
                )
            deduped = deduplicate_risks(prepared_risks)
            self.db.insert("risk_findings", deduped)
            return {"risks_identified": len(deduped)}

        if stage_name == "extracting_obligations":
            retriever = ContractRetriever(chunks)
            retrieved = retriever.retrieve(
                "shall must deliver pay notify report renew deadline within days business days invoice",
                top_k=5,
            )
            ctx_chunks = [r.chunk for r in retrieved] or searchable_chunks[:5]
            prompt = OBLIGATION_EXTRACTION_PROMPT_V1.format(
                evidence_block=wrap_untrusted_evidence(ctx_chunks)
            )
            resp = self.ai.generate_json(
                system_prompt=CORE_SYSTEM_INSTRUCTION,
                user_prompt=prompt,
                model_role="fast",
                max_tokens=2000,
                organization_id=org_id,
                job_id=job["id"],
                operation="obligation_extraction",
            )

            # Gather known trigger dates from extracted_entities
            known_dates: dict[str, date] = {}
            entities = self.db.select("extracted_entities", org_id, filters={"analysis_run_id": run_id})
            for ent in entities:
                if ent.get("entity_type") in ("effective_date", "execution_date", "expiry_date"):
                    d = parse_explicit_date(ent.get("normalized_value") or ent.get("entity_value"))
                    if d:
                        known_dates[ent["entity_type"]] = d

            ob_rows = []
            for ob in (resp.parsed_json or {}).get("obligations", []):
                if not isinstance(ob, dict) or not ob.get("required_action"):
                    continue
                ev_ids = self._persist_evidence_spans(
                    ob.get("evidence") or [], chunks_by_id, org_id, version_id
                )
                due_d = parse_explicit_date(ob.get("explicit_iso_date"))
                if due_d is None and ob.get("is_relative_deadline"):
                    due_d = compute_relative_due_date(ob.get("deadline_text"), known_dates)

                ob_rows.append(
                    {
                        "analysis_run_id": run_id,
                        "organization_id": org_id,
                        "responsible_party": str(ob.get("responsible_party") or "Unspecified Party"),
                        "beneficiary": ob.get("beneficiary"),
                        "required_action": str(ob.get("required_action")),
                        "trigger_event": ob.get("trigger_event"),
                        "deadline_text": ob.get("deadline_text"),
                        "due_date": due_d.isoformat() if due_d else None,
                        "is_relative_deadline": bool(ob.get("is_relative_deadline", False)),
                        "recurrence": ob.get("recurrence"),
                        "conditions": ob.get("conditions") or [],
                        "exceptions": ob.get("exceptions") or [],
                        "consequences": ob.get("consequences"),
                        "evidence_span_ids": ev_ids,
                        "verification_status": "source_matched" if ev_ids else "insufficient_evidence",
                    }
                )
            self.db.insert("obligations", ob_rows)
            return {"obligations_extracted": len(ob_rows)}

        if stage_name == "checking_contradictions":
            retriever = ContractRetriever(chunks)
            # 1. Missing provisions checklist
            ctype = run.get("predicted_contract_type") or contract.get("contract_type") or "Other"
            checklist = MISSING_PROVISION_CHECKLISTS.get(ctype, DEFAULT_MISSING_CHECKLIST)
            chk_query = " ".join(name for name, _ in checklist)
            chk_chunks = [r.chunk for r in retriever.retrieve(chk_query, top_k=4)] or searchable_chunks[:5]
            mp_prompt = MISSING_PROVISION_PROMPT_V1.format(
                contract_type=ctype,
                checklist_json=json.dumps([{"name": n, "relevance": rel} for n, rel in checklist]),
                evidence_block=wrap_untrusted_evidence(chk_chunks),
            )
            mp_resp = self.ai.generate_json(
                system_prompt=CORE_SYSTEM_INSTRUCTION,
                user_prompt=mp_prompt,
                model_role="fast",
                max_tokens=1500,
                organization_id=org_id,
                job_id=job["id"],
                operation="missing_provisions",
            )
            mp_rows = []
            for p in (mp_resp.parsed_json or {}).get("provisions", []):
                if not isinstance(p, dict):
                    continue
                st = p.get("status", "requires_review")
                if st not in ("found", "not_found", "ambiguous", "not_applicable", "requires_review"):
                    st = "requires_review"
                ev_ids = self._persist_evidence_spans(
                    p.get("evidence") or [], chunks_by_id, org_id, version_id
                )
                mp_rows.append(
                    {
                        "analysis_run_id": run_id,
                        "organization_id": org_id,
                        "provision_name": str(p.get("provision_name") or "Expected Provision"),
                        "status": st,
                        "practical_relevance": str(p.get("practical_relevance") or ""),
                        "evidence_span_ids": ev_ids,
                    }
                )
            self.db.insert("missing_provisions", mp_rows)

            # 2. Contradiction detection
            con_chunks = [
                r.chunk
                for r in retriever.retrieve(
                    "payment days notice period termination liability cap renewal ownership precedence notwithstanding",
                    top_k=5,
                )
            ] or searchable_chunks[:5]
            con_prompt = CONTRADICTION_DETECTION_PROMPT_V1.format(
                evidence_block=wrap_untrusted_evidence(con_chunks)
            )
            con_resp = self.ai.generate_json(
                system_prompt=CORE_SYSTEM_INSTRUCTION,
                user_prompt=con_prompt,
                model_role="primary",
                max_tokens=1600,
                organization_id=org_id,
                job_id=job["id"],
                operation="contradiction_detection",
            )
            con_rows = []
            for c in (con_resp.parsed_json or {}).get("contradictions", []):
                if not isinstance(c, dict):
                    continue
                ev_a = self._persist_evidence_spans(c.get("evidence_a") or [], chunks_by_id, org_id, version_id)
                ev_b = self._persist_evidence_spans(c.get("evidence_b") or [], chunks_by_id, org_id, version_id)
                c_status = c.get("conflict_status", "potential_conflict")
                if c_status not in ("potential_conflict", "reconciled_by_exception", "confirmed_discrepancy", "uncertain"):
                    c_status = "potential_conflict"
                con_rows.append(
                    {
                        "analysis_run_id": run_id,
                        "organization_id": org_id,
                        "topic": str(c.get("topic") or "Potential Inconsistency"),
                        "conflict_status": c_status,
                        "description": str(c.get("description") or ""),
                        "precedence_note": c.get("precedence_note"),
                        "evidence_a_span_ids": ev_a,
                        "evidence_b_span_ids": ev_b,
                        "verification_status": "source_matched" if (ev_a and ev_b) else "insufficient_evidence",
                    }
                )
            self.db.insert("contradictions", con_rows)
            return {"missing_provisions": len(mp_rows), "contradictions": len(con_rows)}

        if stage_name == "verifying_evidence":
            # Verify risks & key present clauses via Trustworthiness Engine
            risks = self.db.select("risk_findings", org_id, filters={"analysis_run_id": run_id})
            clauses = self.db.select("clause_findings", org_id, filters={"analysis_run_id": run_id})
            spans = self.db.select("evidence_spans", org_id, filters={"contract_version_id": version_id})
            spans_by_id = {str(s["id"]): s for s in spans}

            verifications_to_insert = []
            ai_verifications_budget = 6 if mode == "deep" else (3 if mode == "balanced" else 0)
            ai_used = 0

            # Verify high/critical risks first
            for r in risks:
                ev_objs = []
                ev_texts = []
                for sid in r.get("evidence_span_ids") or []:
                    sp = spans_by_id.get(str(sid))
                    if sp:
                        ev_texts.append(sp.get("quote", ""))
                        chunk = chunks_by_id.get(str(sp.get("chunk_id")))
                        if chunk:
                            from ai_engine.verification.trustworthiness import VerifiedEvidenceResult
                            ev_objs.append(
                                VerifiedEvidenceResult(
                                    chunk_id=str(sp["chunk_id"]),
                                    quote=sp["quote"],
                                    page_number=sp.get("page_number"),
                                    paragraph_ref=sp.get("paragraph_ref"),
                                    char_start=sp.get("char_start"),
                                    char_end=sp.get("char_end"),
                                    is_exact_match=bool(sp.get("is_exact_match")),
                                    match_method=sp.get("match_method", "exact_substring"),
                                )
                            )

                det_ok, det_note = deterministic_claim_consistency_check(r.get("plain_english_explanation", ""), ev_texts)
                v_label = None
                v_rationale = det_note
                v_model = "deterministic"
                indep_used = False

                if ev_objs and ai_used < ai_verifications_budget and r.get("severity") in ("Critical", "High"):
                    v_label, v_rationale, v_model, indep_used = verify_claim_with_ai(
                        self.ai,
                        f"{r.get('risk_title')}: {r.get('plain_english_explanation')}",
                        ev_objs,
                        chunks_by_id,
                        searchable_chunks,
                        org_id,
                        job["id"],
                    )
                    ai_used += 1

                final_status, needs_review = compute_final_verification_status(
                    has_matched_evidence=bool(ev_objs),
                    deterministic_passed=det_ok,
                    verifier_label=v_label,
                )
                self.db.update(
                    "risk_findings",
                    r["id"],
                    org_id,
                    {"verification_status": final_status, "requires_human_review": needs_review},
                )
                verifications_to_insert.append(
                    {
                        "analysis_run_id": run_id,
                        "organization_id": org_id,
                        "finding_type": "risk",
                        "finding_id": r["id"],
                        "claim_text": r.get("plain_english_explanation") or r.get("risk_title"),
                        "exact_quote_matched": bool(ev_objs),
                        "deterministic_check_passed": det_ok,
                        "verifier_model": v_model,
                        "independent_model_used": indep_used,
                        "verifier_label": v_label or ("supported" if det_ok and ev_objs else "unverified"),
                        "verifier_rationale": v_rationale,
                        "final_status": final_status,
                    }
                )

            # Deterministic check on present clauses
            for c in clauses:
                if c.get("presence_status") not in ("present", "ambiguous", "conflicting"):
                    continue
                ev_ids = c.get("evidence_span_ids") or []
                ev_texts = [spans_by_id[str(sid)]["quote"] for sid in ev_ids if str(sid) in spans_by_id]
                det_ok, det_note = deterministic_claim_consistency_check(c.get("contractual_fact") or "", ev_texts)
                final_status, needs_review = compute_final_verification_status(
                    has_matched_evidence=bool(ev_texts),
                    deterministic_passed=det_ok,
                    verifier_label=None,
                )
                self.db.update(
                    "clause_findings",
                    c["id"],
                    org_id,
                    {"verification_status": final_status, "requires_human_review": needs_review},
                )

            if verifications_to_insert:
                self.db.insert("claim_verifications", verifications_to_insert)

            return {"claims_verified": len(verifications_to_insert), "ai_verifier_calls": ai_used}

        if stage_name == "generating_summary":
            entities = self.db.select("extracted_entities", org_id, filters={"analysis_run_id": run_id})
            clauses = self.db.select("clause_findings", org_id, filters={"analysis_run_id": run_id})
            risks = self.db.select("risk_findings", org_id, filters={"analysis_run_id": run_id})
            obligations = self.db.select("obligations", org_id, filters={"analysis_run_id": run_id})
            missing = self.db.select("missing_provisions", org_id, filters={"analysis_run_id": run_id})
            contradictions = self.db.select("contradictions", org_id, filters={"analysis_run_id": run_id})

            completed_stages = self._count_completed_stages(job["id"], org_id) + 1
            score_info = compute_transparent_risk_score(
                risks=risks,
                clause_findings=clauses,
                extraction_quality=version.get("extraction_quality", "good"),
                playbook=playbook,
                completed_stages=min(len(PIPELINE_STAGES), completed_stages),
                total_stages=len(PIPELINE_STAGES),
            )

            persisted_payload = {
                "contract_title": contract.get("title"),
                "contract_type": run.get("predicted_contract_type"),
                "reviewing_party": run.get("reviewing_party"),
                "entities": [
                    {"type": e["entity_type"], "value": e.get("entity_value"), "status": e["status"]}
                    for e in entities if e.get("status") != "not_found"
                ],
                "present_clauses": [
                    {
                        "category": c["category_name"],
                        "fact": c.get("contractual_fact"),
                        "verification": c.get("verification_status"),
                    }
                    for c in clauses if c.get("presence_status") == "present"
                ][:25],
                "risks": [
                    {"title": r["risk_title"], "severity": r["severity"], "impact": r["business_impact"]}
                    for r in risks
                ],
                "obligations": [
                    {"party": o["responsible_party"], "action": o["required_action"], "deadline": o.get("deadline_text")}
                    for o in obligations[:15]
                ],
                "missing_provisions": [
                    {"name": m["provision_name"], "status": m["status"]}
                    for m in missing if m.get("status") in ("not_found", "requires_review")
                ],
                "contradictions": [
                    {"topic": ct["topic"], "status": ct["conflict_status"], "description": ct["description"]}
                    for ct in contradictions
                ],
            }

            prompt = SUMMARY_PROMPT_V1.format(
                persisted_findings_json=json.dumps(persisted_payload, ensure_ascii=False)
            )
            resp = self.ai.generate_json(
                system_prompt=CORE_SYSTEM_INSTRUCTION,
                user_prompt=prompt,
                model_role="primary",
                max_tokens=1800,
                organization_id=org_id,
                job_id=job["id"],
                operation="summary_generation",
            )
            parsed = resp.parsed_json or {}
            self.db.update(
                "analysis_runs",
                run_id,
                org_id,
                {
                    "risk_score": score_info.get("score"),
                    "risk_score_breakdown": score_info,
                    "coverage_percent": score_info.get("coverage_percent", 0.0),
                    "executive_summary": parsed.get("executive_summary") or "Executive summary generated from persisted findings.",
                    "plain_english_summary": parsed.get("plain_english_summary") or "",
                    "detailed_legal_review": parsed.get("detailed_legal_review") or "",
                    "summary_citations": parsed.get("citations") or [],
                },
            )
            return {"risk_score": score_info.get("score"), "coverage_percent": score_info.get("coverage_percent")}

        return {}

    def answer_contract_question(
        self,
        organization_id: str,
        contract: dict[str, Any],
        version: dict[str, Any],
        question: str,
        redact_pii: bool = False,
    ) -> dict[str, Any]:
        raw_chunks = self.db.select(
            "document_chunks",
            organization_id,
            filters={"contract_version_id": version["id"]},
            order_by="chunk_index",
            desc=False,
        )
        chunks = self._prepare_chunks(raw_chunks, redact_pii)
        chunks_by_id = {str(c["id"]): c for c in chunks}
        retriever = ContractRetriever(chunks)
        retrieved = retriever.retrieve(question, top_k=8)

        if not retrieved:
            return {
                "insufficient_evidence": True,
                "direct_answer": "Insufficient contractual evidence was found to answer this question reliably.",
                "detailed_explanation": "No indexed contract text matched the query.",
                "conditions_and_exceptions": [],
                "evidence": [],
                "verification_status": "insufficient_evidence",
                "requires_human_review": True,
            }

        ctx_chunks = [r.chunk for r in retrieved]
        prompt = QA_PROMPT_V1.format(
            question=question,
            evidence_block=wrap_untrusted_evidence(ctx_chunks),
        )
        resp = self.ai.generate_json(
            system_prompt=CORE_SYSTEM_INSTRUCTION,
            user_prompt=prompt,
            model_role="primary",
            max_tokens=1400,
            organization_id=organization_id,
            operation="contract_qa",
        )
        parsed = resp.parsed_json or {}
        insufficient = bool(parsed.get("insufficient_evidence", False))
        verified_ev = verify_and_resolve_evidence(parsed.get("evidence") or [], chunks_by_id)

        if insufficient or not verified_ev:
            return {
                "insufficient_evidence": True,
                "direct_answer": "Insufficient contractual evidence was found to answer this question reliably.",
                "detailed_explanation": parsed.get("detailed_explanation")
                or "No verified verbatim source quotation matched your question in the selected agreement.",
                "conditions_and_exceptions": parsed.get("conditions_and_exceptions") or [],
                "evidence": [],
                "verification_status": "insufficient_evidence",
                "requires_human_review": True,
            }

        det_ok, _ = deterministic_claim_consistency_check(
            parsed.get("direct_answer", ""), [e.quote for e in verified_ev]
        )
        ev_ids = self._persist_evidence_spans(
            [{"chunk_id": e.chunk_id, "quote": e.quote} for e in verified_ev],
            chunks_by_id,
            organization_id,
            version["id"],
        )
        first_ev = verified_ev[0]
        loc_ref = f"Page {first_ev.page_number}" if first_ev.page_number else (first_ev.paragraph_ref or "Matched Section")

        return {
            "insufficient_evidence": False,
            "direct_answer": parsed.get("direct_answer") or "",
            "detailed_explanation": parsed.get("detailed_explanation") or "",
            "source_quotation": first_ev.quote,
            "section_or_page_ref": loc_ref,
            "conditions_and_exceptions": parsed.get("conditions_and_exceptions") or [],
            "evidence_span_ids": ev_ids,
            "evidence": [
                {
                    "chunk_id": e.chunk_id,
                    "page_number": e.page_number,
                    "paragraph_ref": e.paragraph_ref,
                    "char_start": e.char_start,
                    "char_end": e.char_end,
                    "quote": e.quote,
                    "is_exact_match": e.is_exact_match,
                    "match_method": e.match_method,
                }
                for e in verified_ev
            ],
            "verification_status": "source_matched" if det_ok else "partially_supported",
            "requires_human_review": not det_ok,
        }
