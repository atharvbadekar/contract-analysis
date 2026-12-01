import difflib
from typing import Any, Optional

from ai_engine.extraction.deterministic import extract_deterministic_signals
from ai_engine.prompts.templates import COMPARISON_PROMPT_V1, CORE_SYSTEM_INSTRUCTION
from ai_engine.providers.base import AIProvider


def compute_contract_diff(
    sections_a: list[dict[str, Any]],
    sections_b: list[dict[str, Any]],
    text_a: str,
    text_b: str,
    ai_provider: Optional[AIProvider] = None,
    explain_with_ai: bool = False,
    organization_id: Optional[str] = None,
) -> dict[str, Any]:
    """
    Deterministic section alignment and textual diff with green/red/amber classification.
    Optionally calls AI selectively to explain material differences while clearly separating
    observed text changes from inferred implications.
    """
    by_heading_a = {(s.get("heading") or f"Section {i+1}").strip(): s for i, s in enumerate(sections_a)}
    by_heading_b = {(s.get("heading") or f"Section {i+1}").strip(): s for i, s in enumerate(sections_b)}

    ordered_headings: list[str] = list(by_heading_a.keys())
    for h in by_heading_b:
        if h not in by_heading_a:
            ordered_headings.append(h)

    section_diffs: list[dict[str, Any]] = []
    counts = {"added": 0, "removed": 0, "modified": 0, "unchanged": 0}

    for heading in ordered_headings:
        sa = by_heading_a.get(heading)
        sb = by_heading_b.get(heading)

        if sa and not sb:
            counts["removed"] += 1
            section_diffs.append(
                {
                    "heading": heading,
                    "change_type": "removed",
                    "text_a": sa.get("text") or "",
                    "text_b": "",
                    "unified_diff": [f"- {line}" for line in (sa.get("text") or "").splitlines()[:40]],
                }
            )
        elif sb and not sa:
            counts["added"] += 1
            section_diffs.append(
                {
                    "heading": heading,
                    "change_type": "added",
                    "text_a": "",
                    "text_b": sb.get("text") or "",
                    "unified_diff": [f"+ {line}" for line in (sb.get("text") or "").splitlines()[:40]],
                }
            )
        else:
            ta = (sa or {}).get("text") or ""
            tb = (sb or {}).get("text") or ""
            if ta.strip() == tb.strip():
                counts["unchanged"] += 1
                section_diffs.append(
                    {
                        "heading": heading,
                        "change_type": "unchanged",
                        "text_a": ta,
                        "text_b": tb,
                        "unified_diff": [],
                    }
                )
            else:
                counts["modified"] += 1
                diff_lines = list(
                    difflib.unified_diff(
                        ta.splitlines(),
                        tb.splitlines(),
                        fromfile="Version A",
                        tofile="Version B",
                        lineterm="",
                    )
                )
                section_diffs.append(
                    {
                        "heading": heading,
                        "change_type": "modified",
                        "text_a": ta,
                        "text_b": tb,
                        "unified_diff": diff_lines[:60],
                    }
                )

    sig_a = extract_deterministic_signals(text_a)
    sig_b = extract_deterministic_signals(text_b)

    signal_changes = {
        "dates_added": [d for d in sig_b["dates"] if d not in sig_a["dates"]],
        "dates_removed": [d for d in sig_a["dates"] if d not in sig_b["dates"]],
        "amounts_added": [m for m in sig_b["monetary_amounts"] if m not in sig_a["monetary_amounts"]],
        "amounts_removed": [m for m in sig_a["monetary_amounts"] if m not in sig_b["monetary_amounts"]],
        "percentages_added": [p for p in sig_b["percentages"] if p not in sig_a["percentages"]],
        "percentages_removed": [p for p in sig_a["percentages"] if p not in sig_b["percentages"]],
    }

    ai_explanation = None
    if explain_with_ai and ai_provider is not None:
        changed_only = [
            {
                "heading": d["heading"],
                "change_type": d["change_type"],
                "diff_preview": "\n".join(d["unified_diff"][:20]),
            }
            for d in section_diffs
            if d["change_type"] != "unchanged"
        ][:12]
        if changed_only:
            import json
            resp = ai_provider.generate_json(
                system_prompt=CORE_SYSTEM_INSTRUCTION,
                user_prompt=COMPARISON_PROMPT_V1.format(diffs_json=json.dumps(changed_only, ensure_ascii=False)),
                model_role="primary",
                max_tokens=1500,
                organization_id=organization_id,
                operation="contract_comparison",
            )
            ai_explanation = resp.parsed_json

    return {
        "summary_counts": counts,
        "signal_changes": signal_changes,
        "sections": section_diffs,
        "ai_explanation": ai_explanation,
    }
