import sys
from pathlib import Path

RESEARCH_DIR = Path(__file__).resolve().parents[2] / "research"
sys.path.insert(0, str(RESEARCH_DIR))

from metrics.evaluator import (  # noqa: E402
    evaluate_predictions,
    mean_reciprocal_rank,
    retrieval_recall_at_k,
    span_iou,
)


def test_research_evaluation_metrics():
    assert span_iou((10, 30), (20, 40)) == 10 / 30
    assert retrieval_recall_at_k(["c2", "c1", "c3"], {"c1", "c4"}, k=2) == 0.5
    assert mean_reciprocal_rank([["c2", "c1"], ["c1", "c3"]], [{"c1"}, {"c1"}]) == 0.75

    records = [
        {
            "category": "Cap on Liability",
            "gold_answer": "liability shall not exceed USD 100,000",
            "pred_answer": "liability shall not exceed USD 100,000",
            "gold_span": (0, 40),
            "pred_span": (0, 40),
            "quote_valid": True,
            "citation_accurate": True,
            "claim_supported": True,
            "latency_ms": 120.0,
            "tokens_used": 300,
        },
        {
            "category": "Exclusivity",
            "gold_answer": "",
            "pred_answer": "",
            "quote_valid": True,
            "citation_accurate": True,
            "claim_supported": True,
            "latency_ms": 80.0,
            "tokens_used": 200,
        },
    ]
    res = evaluate_predictions(records)
    assert res["exact_match"] == 1.0
    assert res["token_f1"] == 1.0
    assert res["unanswerable_accuracy"] == 1.0
    assert res["unsupported_claim_rate"] == 0.0
    assert res["all_no_answer_baseline_em"] == 0.5
