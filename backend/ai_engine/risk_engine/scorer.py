from typing import Any, Optional


DEFAULT_SEVERITY_WEIGHTS = {
    "Critical": 25,
    "High": 15,
    "Medium": 7,
    "Low": 3,
    "Informational": 0,
}


def deduplicate_risks(risks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    seen: dict[str, dict[str, Any]] = {}
    severity_rank = {"Critical": 5, "High": 4, "Medium": 3, "Low": 2, "Informational": 1}

    for r in risks:
        cat = (r.get("risk_category") or "").strip().lower()
        title = (r.get("risk_title") or "").strip().lower()
        key = r.get("dedup_key") or f"{cat}::{title[:40]}"
        if key not in seen:
            r["dedup_key"] = key
            seen[key] = r
        else:
            existing = seen[key]
            if severity_rank.get(r.get("severity", "Low"), 0) > severity_rank.get(existing.get("severity", "Low"), 0):
                r["dedup_key"] = key
                seen[key] = r
    return list(seen.values())


def compute_transparent_risk_score(
    risks: list[dict[str, Any]],
    clause_findings: list[dict[str, Any]],
    extraction_quality: str,
    playbook: Optional[dict[str, Any]] = None,
    completed_stages: int = 0,
    total_stages: int = 10,
) -> dict[str, Any]:
    """
    Deterministic, non-LLM business review heuristic.
    Never invents random numbers and never assigns a reassuring score to incomplete or unreadable contracts.
    """
    weights = (playbook or {}).get("severity_weights") or DEFAULT_SEVERITY_WEIGHTS
    deduped = deduplicate_risks(risks)

    severity_counts = {"Critical": 0, "High": 0, "Medium": 0, "Low": 0, "Informational": 0}
    raw_points = 0.0
    for r in deduped:
        sev = r.get("severity", "Medium")
        if sev not in severity_counts:
            sev = "Medium"
        severity_counts[sev] += 1
        raw_points += float(weights.get(sev, DEFAULT_SEVERITY_WEIGHTS.get(sev, 5)))

    # Coverage calculation
    total_clauses = max(1, len(clause_findings))
    processed_clauses = sum(1 for c in clause_findings if c.get("presence_status") != "unprocessed")
    clause_coverage = (processed_clauses / total_clauses) * 100.0 if clause_findings else 0.0
    stage_coverage = (completed_stages / max(1, total_stages)) * 100.0
    coverage_percent = round((clause_coverage * 0.6 + stage_coverage * 0.4) if clause_findings else stage_coverage, 2)

    verified_count = sum(
        1
        for f in (clause_findings + deduped)
        if f.get("verification_status") in ("source_matched", "semantically_supported")
    )
    uncertain_count = sum(
        1
        for f in (clause_findings + deduped)
        if f.get("verification_status") in ("partially_supported", "conflicting_evidence", "insufficient_evidence")
    )
    pending_review_count = sum(1 for f in (clause_findings + deduped) if f.get("requires_human_review", True))

    if extraction_quality in ("ocr_required", "failed") or coverage_percent < 30.0:
        return {
            "score": None,
            "indicator_label": "Incomplete / Unscored",
            "coverage_percent": coverage_percent,
            "severity_counts": severity_counts,
            "verified_findings": verified_count,
            "uncertain_findings": uncertain_count,
            "pending_review_findings": pending_review_count,
            "weights_used": weights,
            "disclaimer": (
                "No reassuring risk score is assigned because document extraction or analysis coverage is incomplete. "
                "This indicator is a configurable business review heuristic, not a legal safety guarantee."
            ),
        }

    # Bounded deterministic score 0..100 (higher = higher commercial review concern)
    bounded_score = round(min(100.0, raw_points), 2)
    if bounded_score >= 70:
        label = "Elevated Commercial Concern"
    elif bounded_score >= 40:
        label = "Moderate Review Priority"
    elif bounded_score >= 15:
        label = "Low-to-Moderate Review Items"
    else:
        label = "Minimal Flagged Risks (Verify Coverage)"

    return {
        "score": bounded_score,
        "indicator_label": label,
        "coverage_percent": coverage_percent,
        "severity_counts": severity_counts,
        "verified_findings": verified_count,
        "uncertain_findings": uncertain_count,
        "pending_review_findings": pending_review_count,
        "weights_used": weights,
        "disclaimer": (
            "Score is computed deterministically from severity and playbook weights after deduplication. "
            "It is a configurable business review heuristic and does not guarantee legal safety or enforceability."
        ),
    }
