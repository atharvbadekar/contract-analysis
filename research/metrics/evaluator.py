"""Scientific evaluation metrics for legal NLP, retrieval, evidence verification, and selective prediction."""

from collections import Counter
import math
import re
from typing import Any, Optional


TOKEN_RE = re.compile(r"[a-z0-9]+")


def normalize_tokens(text: str) -> list[str]:
    return TOKEN_RE.findall((text or "").lower())


def exact_match(pred: str, gold: str) -> float:
    return 1.0 if " ".join(normalize_tokens(pred)) == " ".join(normalize_tokens(gold)) else 0.0


def token_prf1(pred: str, gold: str) -> tuple[float, float, float]:
    p_toks = normalize_tokens(pred)
    g_toks = normalize_tokens(gold)
    if not p_toks and not g_toks:
        return 1.0, 1.0, 1.0
    if not p_toks or not g_toks:
        return 0.0, 0.0, 0.0

    common = Counter(p_toks) & Counter(g_toks)
    num_same = sum(common.values())
    if num_same == 0:
        return 0.0, 0.0, 0.0
    precision = num_same / len(p_toks)
    recall = num_same / len(g_toks)
    f1 = (2 * precision * recall) / (precision + recall)
    return precision, recall, f1


def span_iou(pred_span: Optional[tuple[int, int]], gold_span: Optional[tuple[int, int]]) -> float:
    if not pred_span and not gold_span:
        return 1.0
    if not pred_span or not gold_span:
        return 0.0
    p_start, p_end = pred_span
    g_start, g_end = gold_span
    inter = max(0, min(p_end, g_end) - max(p_start, g_start))
    union = max(p_end, g_end) - min(p_start, g_start)
    return inter / union if union > 0 else 0.0


def retrieval_recall_at_k(retrieved_ids: list[str], relevant_ids: set[str], k: int = 5) -> float:
    if not relevant_ids:
        return 1.0
    top = set(retrieved_ids[:k])
    return len(top & relevant_ids) / len(relevant_ids)


def mean_reciprocal_rank(ranked_lists: list[list[str]], relevant_sets: list[set[str]]) -> float:
    if not ranked_lists:
        return 0.0
    total = 0.0
    for ranked, rel in zip(ranked_lists, relevant_sets):
        rr = 0.0
        for idx, cid in enumerate(ranked, start=1):
            if cid in rel:
                rr = 1.0 / idx
                break
        total += rr
    return total / len(ranked_lists)


def compute_selective_prediction_curve(
    records: list[dict[str, Any]],
) -> list[dict[str, float]]:
    """
    Compute risk-coverage points by sorting predictions by abstention/verification rank.
    Each record: {"correct": bool, "abstained": bool, "priority_score": float (0..1)}
    """
    if not records:
        return []
    ordered = sorted(records, key=lambda r: float(r.get("priority_score", 0.0)), reverse=True)
    points: list[dict[str, float]] = []
    n = len(ordered)
    correct_so_far = 0
    for i, rec in enumerate(ordered, start=1):
        if rec.get("correct"):
            correct_so_far += 1
        if i in {max(1, int(n * frac)) for frac in (0.25, 0.5, 0.75, 1.0)}:
            cov = i / n
            acc = correct_so_far / i
            points.append({"coverage": round(cov, 4), "selective_risk": round(1.0 - acc, 4), "selective_accuracy": round(acc, 4)})
    return points


def evaluate_predictions(records: list[dict[str, Any]]) -> dict[str, Any]:
    """
    Evaluate contract clause extraction / QA predictions against actual ground truth.
    Each record expects:
      - category: str
      - gold_answer: str (empty string if unanswerable/absent)
      - pred_answer: str (empty string if abstained/not_found)
      - gold_span: Optional[tuple[int, int]]
      - pred_span: Optional[tuple[int, int]]
      - quote_valid: bool (True if matched in source document)
      - citation_accurate: bool (True if points to relevant gold chunk/span)
      - claim_supported: bool
      - latency_ms: float
      - tokens_used: int
    """
    if not records:
        return {"error": "No evaluation records provided."}

    n = len(records)
    em_sum = p_sum = r_sum = f1_sum = iou_sum = 0.0
    ans_f1_list: list[float] = []
    ans_correct = ans_total = unans_correct = unans_total = 0
    valid_quotes = accurate_citations = unsupported_claims = answered_count = 0
    latencies: list[float] = []
    tokens_total = 0

    per_cat: dict[str, dict[str, Any]] = {}
    selective_records: list[dict[str, Any]] = []

    for rec in records:
        cat = rec.get("category", "General")
        gold = (rec.get("gold_answer") or "").strip()
        pred = (rec.get("pred_answer") or "").strip()
        gold_has = bool(gold)
        pred_has = bool(pred)

        em = exact_match(pred, gold)
        prec, rec_v, f1 = token_prf1(pred, gold)
        iou = span_iou(rec.get("pred_span"), rec.get("gold_span"))

        em_sum += em
        p_sum += prec
        r_sum += rec_v
        f1_sum += f1
        iou_sum += iou

        if gold_has:
            ans_total += 1
            ans_f1_list.append(f1)
            if pred_has:
                ans_correct += 1
        else:
            unans_total += 1
            if not pred_has:
                unans_correct += 1

        if pred_has:
            answered_count += 1
            if rec.get("quote_valid"):
                valid_quotes += 1
            if rec.get("citation_accurate"):
                accurate_citations += 1
            if not rec.get("claim_supported", True):
                unsupported_claims += 1

        latencies.append(float(rec.get("latency_ms", 0.0)))
        tokens_total += int(rec.get("tokens_used", 0))

        cat_bucket = per_cat.setdefault(cat, {"count": 0, "f1_sum": 0.0, "em_sum": 0.0, "tp": 0, "fp": 0, "fn": 0})
        cat_bucket["count"] += 1
        cat_bucket["f1_sum"] += f1
        cat_bucket["em_sum"] += em
        if gold_has and pred_has and f1 >= 0.5:
            cat_bucket["tp"] += 1
        elif not gold_has and pred_has:
            cat_bucket["fp"] += 1
        elif gold_has and (not pred_has or f1 < 0.5):
            cat_bucket["fn"] += 1

        selective_records.append({
            "correct": (f1 >= 0.5) if gold_has else (not pred_has),
            "abstained": not pred_has,
            "priority_score": 1.0 if (rec.get("quote_valid") and rec.get("claim_supported", True)) else 0.3,
        })

    # Per-category & Macro/Micro F1
    per_category_summary = {}
    macro_f1_vals = []
    tp_all = fp_all = fn_all = 0
    for cat, b in per_cat.items():
        tp, fp, fn = b["tp"], b["fp"], b["fn"]
        tp_all += tp
        fp_all += fp
        fn_all += fn
        cat_p = tp / (tp + fp) if (tp + fp) > 0 else 0.0
        cat_r = tp / (tp + fn) if (tp + fn) > 0 else 0.0
        cat_f1 = (2 * cat_p * cat_r / (cat_p + cat_r)) if (cat_p + cat_r) > 0 else 0.0
        macro_f1_vals.append(cat_f1)
        per_category_summary[cat] = {
            "count": b["count"],
            "avg_token_f1": round(b["f1_sum"] / b["count"], 4),
            "avg_em": round(b["em_sum"] / b["count"], 4),
            "classification_f1": round(cat_f1, 4),
        }

    micro_p = tp_all / (tp_all + fp_all) if (tp_all + fp_all) > 0 else 0.0
    micro_r = tp_all / (tp_all + fn_all) if (tp_all + fn_all) > 0 else 0.0
    micro_f1 = (2 * micro_p * micro_r / (micro_p + micro_r)) if (micro_p + micro_r) > 0 else 0.0
    macro_f1 = sum(macro_f1_vals) / len(macro_f1_vals) if macro_f1_vals else 0.0

    # All-no-answer baseline comparison (predicts "" for everything)
    no_ans_em = unans_total / n

    return {
        "sample_count": n,
        "exact_match": round(em_sum / n, 4),
        "token_precision": round(p_sum / n, 4),
        "token_recall": round(r_sum / n, 4),
        "token_f1": round(f1_sum / n, 4),
        "span_iou": round(iou_sum / n, 4),
        "answerable_only_f1": round(sum(ans_f1_list) / len(ans_f1_list), 4) if ans_f1_list else 0.0,
        "answerability_accuracy": round(ans_correct / ans_total, 4) if ans_total else 1.0,
        "unanswerable_accuracy": round(unans_correct / unans_total, 4) if unans_total else 1.0,
        "macro_f1": round(macro_f1, 4),
        "micro_f1": round(micro_f1, 4),
        "evidence_validity_rate": round(valid_quotes / answered_count, 4) if answered_count else 1.0,
        "citation_accuracy": round(accurate_citations / answered_count, 4) if answered_count else 1.0,
        "unsupported_claim_rate": round(unsupported_claims / answered_count, 4) if answered_count else 0.0,
        "analysis_coverage": round(answered_count / n, 4),
        "avg_latency_ms": round(sum(latencies) / n, 2),
        "total_tokens": tokens_total,
        "all_no_answer_baseline_em": round(no_ans_em, 4),
        "selective_prediction_curve": compute_selective_prediction_curve(selective_records),
        "per_category": per_category_summary,
    }
