from datetime import date
import io
from docx import Document as DocxDocument
import pytest

from ai_engine.extraction.deterministic import (
    compute_relative_due_date,
    extract_deterministic_signals,
    parse_explicit_date,
    validate_entity_deterministically,
)
from ai_engine.retrieval.retriever import ContractRetriever, rrf_fuse
from ai_engine.risk_engine.scorer import compute_transparent_risk_score
from ai_engine.verification.trustworthiness import (
    compute_final_verification_status,
    deterministic_claim_consistency_check,
    verify_and_resolve_evidence,
)
from app.core.constants import CUAD_41_CATEGORIES
from app.core.exceptions import OCRRequiredError
from app.services.document_processor import process_contract_bytes


def test_cuad_41_categories_count_and_uniqueness():
    assert len(CUAD_41_CATEGORIES) == 41
    ids = [c["id"] for c in CUAD_41_CATEGORIES]
    names = [c["name"] for c in CUAD_41_CATEGORIES]
    assert len(set(ids)) == 41
    assert len(set(names)) == 41
    assert "Cap on Liability" in names
    assert "Uncapped Liability" in names
    assert "Liquidated Damages" in names


def test_txt_and_docx_processing_and_chunking():
    txt = (
        b"MASTER SERVICE AGREEMENT\n\n"
        b"1. PAYMENT TERMS\nCustomer shall pay USD 50,000 within 30 days of invoice receipt.\n\n"
        b"2. TERMINATION\nEither party may terminate upon 60 days notice, subject to Section 1."
    )
    proc = process_contract_bytes("service.txt", txt, "text/plain")
    assert proc.file_extension == ".txt"
    assert not proc.has_verified_pagination
    assert proc.page_count is None
    assert len(proc.sections) >= 2
    assert any(c.cross_references for c in proc.chunks)

    # Create valid DOCX in memory
    doc = DocxDocument()
    doc.add_heading("1. Confidentiality", level=1)
    doc.add_paragraph("Recipient shall protect confidential information for five years.")
    tbl = doc.add_table(rows=2, cols=2)
    tbl.rows[0].cells[0].text = "Milestone"
    tbl.rows[0].cells[1].text = "Fee"
    tbl.rows[1].cells[0].text = "Go-Live"
    tbl.rows[1].cells[1].text = "USD 25,000"
    buf = io.BytesIO()
    doc.save(buf)

    proc_docx = process_contract_bytes(
        "test.docx",
        buf.getvalue(),
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    )
    assert proc_docx.file_extension == ".docx"
    assert "Go-Live | USD 25,000" in proc_docx.normalized_text
    assert any(c.chunk_type == "table" for c in proc_docx.chunks)


def test_scanned_pdf_detection():
    # Minimal valid PDF with 1 empty page (no text stream)
    empty_pdf = (
        b"%PDF-1.4\n"
        b"1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n"
        b"2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj\n"
        b"3 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] >> endobj\n"
        b"xref\n0 4\n0000000000 65535 f \n0000000009 00000 n \n0000000058 00000 n \n0000000115 00000 n \n"
        b"trailer << /Size 4 /Root 1 0 R >>\nstartxref\n190\n%%EOF"
    )
    with pytest.raises(OCRRequiredError):
        process_contract_bytes("scanned.pdf", empty_pdf, "application/pdf")


def test_bm25_retrieval_and_rrf():
    chunks = [
        {"id": "c1", "chunk_index": 0, "chunk_type": "child", "heading": "Payment", "content": "Invoices are due net 30 days.", "cross_references": []},
        {"id": "c2", "chunk_index": 1, "chunk_type": "child", "heading": "Limitation of Liability", "content": "Aggregate damages cap shall not exceed fees paid.", "cross_references": []},
        {"id": "c3", "chunk_index": 2, "chunk_type": "child", "heading": "Governing Law", "content": "Governed by laws of New York.", "cross_references": []},
    ]
    retriever = ContractRetriever(chunks)
    assert retriever.active_mode_label == "lexical_bm25_expanded"
    res = retriever.retrieve("liability cap consequential damages", top_k=2)
    assert res[0].chunk["id"] == "c2"

    fused = rrf_fuse([["c2", "c1"], ["c2", "c3"]])
    assert fused["c2"] > fused["c1"]


def test_deterministic_dates_money_and_relative_deadlines():
    d = parse_explicit_date("February 1, 2026")
    assert d == date(2026, 2, 1)

    signals = extract_deterministic_signals("Fee is USD 120,000 with 1.5% monthly interest on January 31, 2027.")
    assert "USD 120,000" in signals["monetary_amounts"]
    assert "1.5%" in signals["percentages"]

    valid, norm, _ = validate_entity_deterministically("effective_date", "February 1, 2026", "Effective February 1, 2026")
    assert valid is True and norm == "2026-02-01"

    # Known trigger date -> deterministic calculation succeeds
    due = compute_relative_due_date("30 days after Effective Date", {"effective_date": date(2026, 2, 1)})
    assert due == date(2026, 3, 3)

    # Unknown trigger event -> MUST return None (never invent dates)
    unknown_due = compute_relative_due_date("within 30 days of invoice receipt", {"effective_date": date(2026, 2, 1)})
    assert unknown_due is None


def test_trustworthiness_rejects_fabricated_quotes_and_checks_numbers():
    chunks_by_id = {
        "c1": {
            "id": "c1",
            "page_start": 4,
            "paragraph_ref": "sec-4",
            "char_start": 100,
            "char_end": 220,
            "content": "Service Provider's aggregate liability shall not exceed USD 100,000.",
        }
    }
    # Fabricated quote + wrong chunk ID must be rejected
    bad = verify_and_resolve_evidence(
        [
            {"chunk_id": "non-existent", "quote": "Service Provider's aggregate liability"},
            {"chunk_id": "c1", "quote": "Completely fabricated quote not in text"},
        ],
        chunks_by_id,
    )
    assert bad == []

    # Valid quote resolves backend page_number=4
    good = verify_and_resolve_evidence(
        [{"chunk_id": "c1", "quote": "aggregate liability shall not exceed USD 100,000"}],
        chunks_by_id,
    )
    assert len(good) == 1
    assert good[0].page_number == 4
    assert good[0].is_exact_match is True

    # Deterministic check catches fabricated percentage/amount
    ok, _ = deterministic_claim_consistency_check("Liability is capped at USD 999,999.", [good[0].quote])
    assert ok is False

    status, needs_rev = compute_final_verification_status(True, False, None)
    assert status == "conflicting_evidence" and needs_rev is True


def test_transparent_risk_score_refuses_incomplete_docs():
    unscored = compute_transparent_risk_score([], [], extraction_quality="ocr_required", completed_stages=1, total_stages=10)
    assert unscored["score"] is None
    assert "Incomplete" in unscored["indicator_label"]

    scored = compute_transparent_risk_score(
        [{"severity": "High", "risk_category": "Liability", "risk_title": "Uncapped", "verification_status": "source_matched"}],
        [{"presence_status": "present", "verification_status": "source_matched"}],
        extraction_quality="good",
        completed_stages=10,
        total_stages=10,
    )
    assert scored["score"] == 15.0
    assert scored["coverage_percent"] == 100.0


def test_settings_url_and_cors_normalization():
    from app.core.config import Settings

    cfg = Settings(
        supabase_url=' "https://xyzproject.supabase.co/rest/v1/" ',
        allowed_origins=' "https://app.vercel.app/", http://localhost:5173/ ',
        groq_api_key=' "gsk_test_123" ',
    )
    assert cfg.supabase_url == "https://xyzproject.supabase.co"
    assert cfg.cors_origins == ["https://app.vercel.app", "http://localhost:5173"]
    assert cfg.groq_api_key == "gsk_test_123"


def test_groq_provider_sdk_compatible_kwargs():
    from types import SimpleNamespace
    from ai_engine.providers.groq_provider import GroqProvider
    from ai_engine.providers.base import ModelDescriptor
    from app.core.config import Settings

    captured_kwargs = {}

    class FakeCompletions:
        def create(self, **kwargs):
            captured_kwargs.update(kwargs)
            return SimpleNamespace(
                choices=[SimpleNamespace(message=SimpleNamespace(content='{"contract_type": "Service agreement"}'))],
                usage=SimpleNamespace(prompt_tokens=10, completion_tokens=5, total_tokens=15),
            )

    provider = GroqProvider(settings=Settings(groq_api_key="gsk_test_dummy"))
    provider._model_registry = {
        "fast": ModelDescriptor(model_id="openai/gpt-oss-20b", role="fast", available=True),
        "primary": ModelDescriptor(model_id="openai/gpt-oss-120b", role="primary", available=True),
    }
    provider._client = SimpleNamespace(chat=SimpleNamespace(completions=FakeCompletions()))

    resp = provider.generate_json("sys", "user", model_role="fast", max_tokens=700)
    assert resp.parsed_json == {"contract_type": "Service agreement"}
    assert "reasoning_effort" not in captured_kwargs
    assert captured_kwargs["max_tokens"] == 2048


def test_groq_provider_parses_rate_limit_retry_after():
    from types import SimpleNamespace
    import httpx
    from groq import RateLimitError
    from ai_engine.providers.groq_provider import GroqProvider
    from ai_engine.providers.base import ModelDescriptor
    from app.core.config import Settings
    from app.core.exceptions import RateLimitExceededError

    class AlwaysRateLimitedCompletions:
        def create(self, **kwargs):
            req = httpx.Request("POST", "https://api.groq.com/openai/v1/chat/completions")
            resp = httpx.Response(429, request=req)
            raise RateLimitError(
                "Rate limit reached for model `openai/gpt-oss-20b`. Please try again in 35.4s.",
                response=resp,
                body=None,
            )

    provider = GroqProvider(settings=Settings(groq_api_key="gsk_test_dummy"))
    provider._model_registry = {
        "fast": ModelDescriptor(model_id="openai/gpt-oss-20b", role="fast", available=True),
    }
    provider._client = SimpleNamespace(chat=SimpleNamespace(completions=AlwaysRateLimitedCompletions()))

    try:
        provider.generate_json("sys", "user", model_role="fast")
        assert False, "Expected RateLimitExceededError"
    except RateLimitExceededError as exc:
        assert exc.retry_after_seconds == 36
        assert "~36s" in exc.message


def test_groq_provider_fails_over_to_alternate_discovered_model():
    from types import SimpleNamespace
    import httpx
    from groq import RateLimitError
    from ai_engine.providers.groq_provider import GroqProvider
    from ai_engine.providers.base import ModelDescriptor
    from app.core.config import Settings

    calls = []

    class FailoverCompletions:
        def create(self, **kwargs):
            calls.append(kwargs["model"])
            if kwargs["model"] == "openai/gpt-oss-120b":
                req = httpx.Request("POST", "https://api.groq.com/openai/v1/chat/completions")
                raise RateLimitError(
                    "Rate limit reached. Please try again in 40s.",
                    response=httpx.Response(429, request=req),
                    body=None,
                )
            return SimpleNamespace(
                choices=[SimpleNamespace(message=SimpleNamespace(content='{"ok": true}'))],
                usage=SimpleNamespace(prompt_tokens=10, completion_tokens=5, total_tokens=15),
            )

    provider = GroqProvider(settings=Settings(groq_api_key="gsk_test_dummy"))
    provider._model_registry = {
        "primary": ModelDescriptor(model_id="openai/gpt-oss-120b", role="primary", available=True),
    }
    provider._discovered_models = [
        {"id": "openai/gpt-oss-120b"},
        {"id": "llama-3.3-70b-versatile"},
        {"id": "whisper-large-v3"},
    ]
    provider._client = SimpleNamespace(chat=SimpleNamespace(completions=FailoverCompletions()))

    resp = provider.generate_json("sys", "user", model_role="primary")
    assert calls == ["openai/gpt-oss-120b", "llama-3.3-70b-versatile"]
    assert resp.model_id == "llama-3.3-70b-versatile"
    assert resp.parsed_json == {"ok": True}


def test_fallback_ai_provider_uses_fallback_on_rate_limit():
    from ai_engine.providers.base import AIProvider, AIResponse, ModelDescriptor
    from ai_engine.providers.gemini_provider import FallbackAIProvider
    from app.core.exceptions import RateLimitExceededError

    class RateLimitedPrimary(AIProvider):
        def discover_and_validate_models(self):
            return {"fast": ModelDescriptor(model_id="groq-fast", role="fast", available=True)}

        def generate_json(self, *args, **kwargs):
            raise RateLimitExceededError("rate limited", retry_after_seconds=30)

        def get_model_status_summary(self):
            return {"provider": "groq", "credentials_configured": True, "models": {}}

    class HealthyFallback(AIProvider):
        def discover_and_validate_models(self):
            return {"fast": ModelDescriptor(model_id="gemini-2.5-flash-lite", role="fast", available=True)}

        def generate_json(self, *args, **kwargs):
            return AIResponse(
                content='{"ok": true}',
                parsed_json={"ok": True},
                model_id="gemini-2.5-flash-lite",
                input_tokens=12,
                output_tokens=6,
                total_tokens=18,
                latency_ms=100,
            )

        def get_model_status_summary(self):
            return {"provider": "gemini", "credentials_configured": True, "models": {}}

    hybrid = FallbackAIProvider(primary=RateLimitedPrimary(), fallback=HealthyFallback())
    resp = hybrid.generate_json("sys", "user", model_role="fast")
    assert resp.model_id == "gemini-2.5-flash-lite"
    assert resp.parsed_json == {"ok": True}
    summary = hybrid.get_model_status_summary()
    assert summary["fallback_provider"] == "gemini"




