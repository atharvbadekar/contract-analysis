from collections import defaultdict
from datetime import datetime, timezone
import json
from typing import Any, Optional
import uuid

import pytest
from fastapi.testclient import TestClient

from ai_engine.providers.base import AIProvider, AIResponse, ModelDescriptor
from app.api.routes import get_ai_provider
from app.auth.security import CurrentUser, get_current_user
from app.main import app
from app.services.supabase_client import DatabaseAndStorageProvider, get_db_provider


class InMemoryDBProvider(DatabaseAndStorageProvider):
    """Test-only in-memory DatabaseAndStorageProvider implementing full org isolation."""

    def __init__(self) -> None:
        self.tables: dict[str, list[dict[str, Any]]] = defaultdict(list)
        self.storage: dict[tuple[str, str], bytes] = {}

    def get_user_organization_membership(
        self, user_id: str, preferred_org_id: Optional[str], user_token: str
    ) -> Optional[dict[str, Any]]:
        for row in self.tables["organization_members"]:
            if row["user_id"] == user_id and (preferred_org_id is None or row["organization_id"] == preferred_org_id):
                return row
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
        rows = list(self.tables[table])
        if organization_id is not None:
            rows = [r for r in rows if r.get("organization_id") == organization_id]
        if filters:
            for k, v in filters.items():
                if isinstance(v, list):
                    rows = [r for r in rows if r.get(k) in v]
                elif v is None:
                    rows = [r for r in rows if r.get(k) is None]
                else:
                    rows = [r for r in rows if r.get(k) == v]
        if order_by:
            rows.sort(key=lambda r: (r.get(order_by) is None, r.get(order_by)), reverse=desc)
        if limit:
            rows = rows[:limit]
        return rows

    def get_by_id(self, table: str, record_id: str, organization_id: str) -> Optional[dict[str, Any]]:
        for r in self.tables[table]:
            if r.get("id") == record_id and r.get("organization_id") == organization_id:
                return r
        return None

    def insert(self, table: str, data: dict[str, Any] | list[dict[str, Any]]) -> list[dict[str, Any]]:
        items = data if isinstance(data, list) else [data]
        inserted = []
        now = datetime.now(timezone.utc).isoformat()
        for item in items:
            row = dict(item)
            row.setdefault("id", str(uuid.uuid4()))
            row.setdefault("created_at", now)
            self.tables[table].append(row)
            inserted.append(row)
        return inserted

    def update(
        self, table: str, record_id: str, organization_id: Optional[str], data: dict[str, Any]
    ) -> Optional[dict[str, Any]]:
        for r in self.tables[table]:
            if r.get("id") == record_id and (organization_id is None or r.get("organization_id") == organization_id):
                r.update(data)
                r["updated_at"] = datetime.now(timezone.utc).isoformat()
                return r
        return None

    def delete(self, table: str, record_id: str, organization_id: str) -> None:
        self.tables[table] = [
            r
            for r in self.tables[table]
            if not (r.get("id") == record_id and r.get("organization_id") == organization_id)
        ]

    def upload_bytes(self, bucket: str, path: str, content: bytes, content_type: str) -> str:
        self.storage[(bucket, path)] = content
        return path

    def download_bytes(self, bucket: str, path: str) -> bytes:
        return self.storage[(bucket, path)]

    def create_signed_url(self, bucket: str, path: str, expires_in: int = 300) -> str:
        return f"https://example.test/signed/{bucket}/{path}?exp={expires_in}"

    def delete_storage_object(self, bucket: str, path: str) -> None:
        self.storage.pop((bucket, path), None)

    def claim_job(self, job_id: str, worker_id: str, lease_seconds: int = 120) -> Optional[dict[str, Any]]:
        for j in self.tables["analysis_jobs"]:
            if j.get("id") == job_id and j.get("status") not in ("completed", "failed", "cancelled"):
                j["lease_owner"] = worker_id
                j["lease_expires_at"] = "2099-01-01T00:00:00Z"
                return j
        return None

    def health_check(self) -> bool:
        return True

    def log_audit(self, organization_id, user_id, event_type, resource_type, resource_id=None, details=None, ip_address=None):
        self.insert(
            "audit_events",
            {
                "organization_id": organization_id,
                "user_id": user_id,
                "event_type": event_type,
                "resource_type": resource_type,
                "resource_id": resource_id,
                "details": details or {},
            },
        )


class MockTestAIProvider(AIProvider):
    """Explicit test-only AI mock extracting real chunk_ids & substrings from supplied prompts."""

    def __init__(self) -> None:
        self.calls: list[str] = []
        self.fail_next_with_rate_limit = False

    def discover_and_validate_models(self) -> dict[str, ModelDescriptor]:
        return {
            "primary": ModelDescriptor("openai/gpt-oss-120b", "primary", True, 131072, "openai"),
            "fast": ModelDescriptor("openai/gpt-oss-20b", "fast", True, 131072, "openai"),
            "verifier": ModelDescriptor("qwen/qwen3-32b", "verifier", True, 131072, "qwen", is_independent_family=True),
        }

    def resolve_model(self, role: str) -> ModelDescriptor:
        return self.discover_and_validate_models().get(role, self.discover_and_validate_models()["fast"])

    def get_model_status_summary(self) -> dict[str, Any]:
        return {
            "provider": "groq",
            "credentials_configured": True,
            "allow_paid_inference": False,
            "models": {
                k: {
                    "model_id": v.model_id,
                    "role": v.role,
                    "available": v.available,
                    "context_window": v.context_window,
                    "is_independent_family": v.is_independent_family,
                }
                for k, v in self.discover_and_validate_models().items()
            },
        }

    def _extract_first_chunk(self, prompt: str) -> tuple[str, str]:
        import re
        m = re.search(r"\[CHUNK id=([^\s|]+).*?\]\n(.*?)\n\[/CHUNK\]", prompt, re.DOTALL)
        if not m:
            return "missing", ""
        cid = m.group(1)
        body = m.group(2).strip()
        snippet = body[:120] if len(body) > 20 else body
        return cid, snippet

    def generate_json(
        self,
        system_prompt: str,
        user_prompt: str,
        model_role: str = "fast",
        temperature: float = 0.0,
        max_tokens: int = 2048,
        organization_id: Optional[str] = None,
        job_id: Optional[str] = None,
        operation: str = "inference",
    ) -> AIResponse:
        from app.core.exceptions import RateLimitExceededError

        if self.fail_next_with_rate_limit:
            self.fail_next_with_rate_limit = False
            raise RateLimitExceededError("Simulated 429 rate limit in test", retry_after_seconds=5)

        self.calls.append(operation)
        cid, snippet = self._extract_first_chunk(user_prompt)

        payload: dict[str, Any] = {}
        if operation == "contract_classification":
            payload = {
                "contract_type": "Master service agreement",
                "title": "Master Service Agreement",
                "rationale": "Identified from agreement header.",
                "evidence": [{"chunk_id": cid, "quote": snippet}],
            }
        elif operation == "entity_extraction":
            payload = {
                "entities": [
                    {
                        "entity_type": "effective_date",
                        "entity_value": "February 1, 2026",
                        "normalized_value": "2026-02-01",
                        "status": "present",
                        "evidence": [{"chunk_id": cid, "quote": snippet}],
                    },
                    {
                        "entity_type": "governing_law",
                        "entity_value": "State of New York",
                        "status": "present",
                        "evidence": [{"chunk_id": cid, "quote": snippet}],
                    },
                ]
            }
        elif operation.startswith("clause_group_"):
            import re
            cat_ids = re.findall(r'"category_id":\s*"([^"]+)"', user_prompt)
            cat_names = re.findall(r'"category_name":\s*"([^"]+)"', user_prompt)
            findings = []
            for idx, (cat_id, cat_name) in enumerate(zip(cat_ids, cat_names)):
                if idx == 0 and snippet:
                    findings.append({
                        "category_id": cat_id,
                        "category_name": cat_name,
                        "presence_status": "present",
                        "contractual_fact": "Provision identified in retrieved excerpt.",
                        "plain_english_explanation": "Clause verified against source text.",
                        "business_implications": "Requires standard commercial review.",
                        "relevant_parties": ["Customer", "Service Provider"],
                        "conditions": [],
                        "exceptions": [],
                        "evidence": [{"chunk_id": cid, "quote": snippet}],
                    })
                else:
                    findings.append({
                        "category_id": cat_id,
                        "category_name": cat_name,
                        "presence_status": "not_found",
                        "evidence": [],
                    })
            payload = {"findings": findings}
        elif operation == "risk_analysis":
            payload = {
                "risks": [
                    {
                        "risk_category": "Unlimited liability",
                        "risk_title": "Uncapped Liability Carve-Outs",
                        "severity": "High",
                        "affected_party": "Customer",
                        "plain_english_explanation": "Liability is uncapped for specific breaches.",
                        "business_impact": "Uncapped financial exposure for excluded claims.",
                        "conditions": [],
                        "exceptions": ["Confidentiality", "IP indemnification"],
                        "suggested_review_question": "Should IP or confidentiality carve-outs have a super-cap?",
                        "negotiation_recommendation": "Propose a 2x-3x super-cap on carve-out obligations.",
                        "applicable_playbook_rule": "flag_uncapped_liability",
                        "evidence": [{"chunk_id": cid, "quote": snippet}],
                    }
                ]
            }
        elif operation == "obligation_extraction":
            payload = {
                "obligations": [
                    {
                        "responsible_party": "Customer",
                        "beneficiary": "Service Provider",
                        "required_action": "Pay undisputed invoices",
                        "trigger_event": "Receipt of invoice",
                        "deadline_text": "within 30 days of effective date",
                        "explicit_iso_date": None,
                        "is_relative_deadline": True,
                        "recurrence": "quarterly",
                        "conditions": [],
                        "exceptions": [],
                        "consequences": "Late interest at 1.5% per month",
                        "evidence": [{"chunk_id": cid, "quote": snippet}],
                    }
                ]
            }
        elif operation == "missing_provisions":
            payload = {
                "provisions": [
                    {
                        "provision_name": "Scope of work",
                        "status": "found",
                        "practical_relevance": "Defines deliverables.",
                        "evidence": [{"chunk_id": cid, "quote": snippet}],
                    },
                    {
                        "provision_name": "Force Majeure",
                        "status": "not_found",
                        "practical_relevance": "Clarifies excused non-performance during extraordinary events.",
                        "evidence": [],
                    },
                ]
            }
        elif operation == "contradiction_detection":
            payload = {
                "contradictions": [
                    {
                        "topic": "Payment Window",
                        "conflict_status": "potential_conflict",
                        "description": "General Net 30 vs Schedule A 15-day expedited payment.",
                        "precedence_note": "Schedule A explicitly states notwithstanding Section 2.1.",
                        "evidence_a": [{"chunk_id": cid, "quote": snippet}],
                        "evidence_b": [{"chunk_id": cid, "quote": snippet}],
                    }
                ]
            }
        elif operation == "claim_verification":
            payload = {"label": "supported", "rationale": "Exact quotation directly supports the claim."}
        elif operation == "summary_generation":
            payload = {
                "executive_summary": "Persisted findings indicate a Master Service Agreement with Net 30 terms and uncapped carve-outs.",
                "plain_english_summary": "This service agreement covers cloud data migration with standard caps and specific exceptions.",
                "detailed_legal_review": "Detailed review synthesized from persisted entities, risks, and obligations.",
                "citations": [],
            }
        elif operation == "contract_qa":
            if "cryptocurrency" in user_prompt.lower() or "mars" in user_prompt.lower():
                payload = {
                    "insufficient_evidence": True,
                    "direct_answer": "Insufficient contractual evidence was found to answer this question reliably.",
                    "detailed_explanation": "No clause mentions this topic.",
                    "conditions_and_exceptions": [],
                    "evidence": [],
                }
            else:
                payload = {
                    "insufficient_evidence": False,
                    "direct_answer": "Yes, provisions governing this topic are explicitly stated in the contract.",
                    "detailed_explanation": "Grounded directly in the retrieved excerpt.",
                    "conditions_and_exceptions": ["Subject to written notice requirements."],
                    "evidence": [{"chunk_id": cid, "quote": snippet}],
                }
        elif operation == "contract_comparison":
            payload = {
                "overall_summary": "Material differences observed in payment and liability sections.",
                "material_changes": [],
            }

        return AIResponse(
            content=json.dumps(payload),
            parsed_json=payload,
            model_id="openai/gpt-oss-20b" if model_role == "fast" else "openai/gpt-oss-120b",
            input_tokens=150,
            output_tokens=80,
            total_tokens=230,
            latency_ms=42,
        )


@pytest.fixture()
def test_env():
    db = InMemoryDBProvider()
    ai = MockTestAIProvider()
    org_id = "11111111-1111-1111-1111-111111111111"
    user_id = "22222222-2222-2222-2222-222222222222"
    db.insert("organizations", {"id": org_id, "name": "Test Org", "slug": "test-org", "daily_token_budget": 150000})
    db.insert("profiles", {"id": user_id, "email": "analyst@example.test", "full_name": "Test Analyst", "ai_processing_consent": True})
    db.insert("organization_members", {"organization_id": org_id, "user_id": user_id, "role": "Owner"})

    user = CurrentUser(
        user_id=user_id,
        email="analyst@example.test",
        organization_id=org_id,
        role="Owner",
        access_token="test-token",
    )

    app.dependency_overrides[get_db_provider] = lambda: db
    app.dependency_overrides[get_ai_provider] = lambda: ai
    app.dependency_overrides[get_current_user] = lambda: user

    with TestClient(app) as client:
        yield client, db, ai, user

    app.dependency_overrides.clear()
