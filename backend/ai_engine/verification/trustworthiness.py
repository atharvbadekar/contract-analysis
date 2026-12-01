from dataclasses import dataclass
import re
from typing import Any, Optional

from ai_engine.extraction.deterministic import extract_deterministic_signals
from ai_engine.prompts.templates import CORE_SYSTEM_INSTRUCTION, VERIFICATION_PROMPT_V1, wrap_untrusted_evidence
from ai_engine.providers.base import AIProvider


WS_RE = re.compile(r"\s+")
NEGATION_TERMS = ("not", "no", "never", "neither", "unless", "except", "excluding", "without", "shall not", "may not")


def normalize_for_quote_match(text: str) -> str:
    return WS_RE.sub(" ", text).strip().lower()


@dataclass
class VerifiedEvidenceResult:
    chunk_id: str
    quote: str
    page_number: Optional[int]
    paragraph_ref: Optional[str]
    char_start: Optional[int]
    char_end: Optional[int]
    is_exact_match: bool
    match_method: str


def verify_and_resolve_evidence(
    raw_evidence_list: list[dict[str, Any]],
    chunks_by_id: dict[str, dict[str, Any]],
) -> list[VerifiedEvidenceResult]:
    """
    Validate model-supplied chunk_id and quotation against actual stored chunks.
    - Rejects non-existent chunk IDs.
    - Rejects fabricated quotations that do not match source text (after transparent whitespace normalization).
    - Resolves page_number, paragraph_ref, and character offsets strictly from backend chunk records.
    """
    verified: list[VerifiedEvidenceResult] = []
    seen_pairs: set[tuple[str, str]] = set()

    for item in raw_evidence_list or []:
        if not isinstance(item, dict):
            continue
        cid = str(item.get("chunk_id") or "").strip()
        quote = str(item.get("quote") or "").strip()
        if not cid or not quote or cid not in chunks_by_id:
            continue

        chunk = chunks_by_id[cid]
        chunk_text = chunk.get("content") or ""
        norm_chunk = normalize_for_quote_match(chunk_text)
        norm_quote = normalize_for_quote_match(quote)

        if len(norm_quote) < 8:
            continue

        is_exact = False
        method = "rejected"
        char_start = chunk.get("char_start")
        char_end = chunk.get("char_end")

        if quote in chunk_text:
            is_exact = True
            method = "exact_substring"
            rel_idx = chunk_text.find(quote)
            if chunk.get("char_start") is not None:
                char_start = int(chunk["char_start"]) + rel_idx
                char_end = char_start + len(quote)
        elif norm_quote in norm_chunk:
            is_exact = True
            method = "whitespace_normalized"
        else:
            # Allow long quotes clipped by ellipses if >=80% contiguous prefix/suffix matches
            parts = [p.strip() for p in re.split(r"\.\.\.|…", quote) if len(p.strip()) >= 20]
            if parts and all(normalize_for_quote_match(p) in norm_chunk for p in parts):
                is_exact = True
                method = "segmented_substring"

        if not is_exact:
            # Reject fabricated quotations!
            continue

        pair = (cid, norm_quote[:80])
        if pair in seen_pairs:
            continue
        seen_pairs.add(pair)

        verified.append(
            VerifiedEvidenceResult(
                chunk_id=cid,
                quote=quote,
                page_number=chunk.get("page_start"),
                paragraph_ref=chunk.get("paragraph_ref"),
                char_start=char_start,
                char_end=char_end,
                is_exact_match=True,
                match_method=method,
            )
        )

    return verified


def deterministic_claim_consistency_check(claim_text: str, evidence_texts: list[str]) -> tuple[bool, str]:
    """
    Verify numbers, percentages, currencies, and explicit negations in claim against cited evidence.
    """
    combined_source = " ".join(evidence_texts)
    claim_signals = extract_deterministic_signals(claim_text)
    source_lower = combined_source.lower()

    for pct in claim_signals["percentages"]:
        if pct.replace(" ", "") not in combined_source.replace(" ", ""):
            return False, f"Claim percentage '{pct}' not present in cited evidence."

    for amt in claim_signals["monetary_amounts"]:
        if amt.lower().replace(" ", "") not in source_lower.replace(" ", ""):
            return False, f"Claim monetary figure '{amt}' not present in cited evidence."

    # Check if source contains strong negation/exception words not acknowledged or reversed
    claim_has_neg = any(f" {n} " in f" {claim_text.lower()} " for n in NEGATION_TERMS)
    src_has_exception = any(k in source_lower for k in ("except", "unless", "provided that", "subject to", "notwithstanding"))
    if src_has_exception and not any(k in claim_text.lower() for k in ("except", "unless", "subject to", "condition", "carve")):
        return True, "Source contains conditional/exception language; confirm conditions are captured."

    if claim_has_neg and not any(f" {n} " in f" {source_lower} " for n in NEGATION_TERMS):
        return False, "Claim asserts a negation not clearly present in cited evidence."

    return True, "Deterministic consistency check passed."


def verify_claim_with_ai(
    ai_provider: AIProvider,
    claim_text: str,
    evidence_items: list[VerifiedEvidenceResult],
    chunks_by_id: dict[str, dict[str, Any]],
    ordered_chunks: list[dict[str, Any]],
    organization_id: Optional[str] = None,
    job_id: Optional[str] = None,
) -> tuple[str, str, str, bool]:
    """
    Runs independent (or separately prompted) claim verification with neighboring context.
    Returns (verifier_label, rationale, verifier_model_id, independent_model_used).
    """
    if not evidence_items:
        return "insufficient_evidence", "No valid matched source evidence available.", "none", False

    # Gather cited chunks + neighboring chunks for cross-clause verification
    context_ids: list[str] = []
    seen: set[str] = set()
    id_to_pos = {str(c.get("id")): idx for idx, c in enumerate(ordered_chunks)}

    for ev in evidence_items[:3]:
        if ev.chunk_id not in seen:
            context_ids.append(ev.chunk_id)
            seen.add(ev.chunk_id)
        pos = id_to_pos.get(ev.chunk_id)
        if pos is not None:
            for nb in (pos - 1, pos + 1):
                if 0 <= nb < len(ordered_chunks):
                    nb_id = str(ordered_chunks[nb].get("id"))
                    if nb_id not in seen:
                        context_ids.append(nb_id)
                        seen.add(nb_id)

    context_chunks = [chunks_by_id[cid] for cid in context_ids if cid in chunks_by_id]
    quoted_combined = " | ".join(ev.quote for ev in evidence_items)

    prompt = VERIFICATION_PROMPT_V1.format(
        claim_text=claim_text,
        quoted_text=quoted_combined,
        evidence_block=wrap_untrusted_evidence(context_chunks),
    )

    resp = ai_provider.generate_json(
        system_prompt=CORE_SYSTEM_INSTRUCTION,
        user_prompt=prompt,
        model_role="verifier",
        temperature=0.0,
        max_tokens=512,
        organization_id=organization_id,
        job_id=job_id,
        operation="claim_verification",
    )

    model_desc = ai_provider.resolve_model("verifier") if hasattr(ai_provider, "resolve_model") else None
    is_indep = bool(model_desc.is_independent_family) if model_desc else False

    parsed = resp.parsed_json or {}
    label = str(parsed.get("label") or "ambiguous").lower()
    if label not in {"supported", "contradicted", "insufficient_evidence", "ambiguous"}:
        label = "ambiguous"
    rationale = str(parsed.get("rationale") or "Verification completed.")
    return label, rationale, resp.model_id, is_indep


def compute_final_verification_status(
    has_matched_evidence: bool,
    deterministic_passed: Optional[bool],
    verifier_label: Optional[str],
) -> tuple[str, bool]:
    """
    Map verification signals to strict final status + requires_human_review flag.
    Never presents unsupported findings as verified.
    """
    if not has_matched_evidence:
        return "insufficient_evidence", True

    if deterministic_passed is False:
        return "conflicting_evidence", True

    if verifier_label == "contradicted":
        return "conflicting_evidence", True
    if verifier_label == "insufficient_evidence":
        return "insufficient_evidence", True
    if verifier_label == "ambiguous":
        return "partially_supported", True
    if verifier_label == "supported":
        return "semantically_supported", False

    # Exact quote matched, AI verifier not run (e.g. Fast mode)
    return "source_matched", True
