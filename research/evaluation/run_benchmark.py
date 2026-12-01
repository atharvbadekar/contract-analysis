"""
AEGIS AI Research Evaluation Runner
Supports contract-level leakage-free splitting, pilot subsets (10, 25, 50, 100),
token/request estimation prior to remote runs, and comparative / ablation configs.
"""

import argparse
from dataclasses import dataclass
import json
from pathlib import Path
import random
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "research"))
sys.path.insert(0, str(ROOT / "backend"))

from metrics.evaluator import evaluate_predictions  # noqa: E402


EXPERIMENT_CONFIGURATIONS = {
    "baseline_a_standalone_llm": {
        "description": "Baseline A: Standalone remote LLM without retrieval or verification",
        "components": {"retrieval": False, "grouped_prompts": False, "deterministic_checks": False, "evidence_verification": False, "abstention": False},
    },
    "baseline_b_llm_lexical": {
        "description": "Baseline B: Remote LLM with BM25 lexical retrieval",
        "components": {"retrieval": "bm25", "grouped_prompts": False, "deterministic_checks": False, "evidence_verification": False, "abstention": False},
    },
    "baseline_c_grouped_structured": {
        "description": "Baseline C: Remote LLM with grouped clause retrieval and structured JSON extraction",
        "components": {"retrieval": "bm25_expanded", "grouped_prompts": True, "deterministic_checks": False, "evidence_verification": False, "abstention": False},
    },
    "proposed_aegis_system": {
        "description": "Proposed System: Adaptive model routing, expanded BM25+RRF retrieval, deterministic validation, evidence verification, and selective abstention",
        "components": {"retrieval": "bm25_expanded_rrf", "grouped_prompts": True, "adaptive_routing": True, "deterministic_checks": True, "evidence_verification": True, "abstention": True},
    },
    "future_remote_legal_encoders": {
        "description": "Future Configuration: Remote Legal-BERT / BGE-M3 semantic embeddings + BGE reranker + verification",
        "components": {"retrieval": "hybrid_bm25_bge_m3_rerank", "grouped_prompts": True, "adaptive_routing": True, "deterministic_checks": True, "evidence_verification": True, "abstention": True},
    },
}

ABLATIONS = [
    "without_evidence_verification",
    "without_cross_clause_retrieval",
    "without_adaptive_model_routing",
    "without_deterministic_checks",
    "without_abstention",
    "without_query_expansion",
]


@dataclass
class UsageEstimate:
    contracts: int
    estimated_requests: int
    estimated_tokens: int


def estimate_experiment_usage(num_contracts: int, config_name: str) -> UsageEstimate:
    req_per_contract = 14 if "proposed" in config_name else (10 if "baseline_c" in config_name else 6)
    tok_per_req = 1800
    return UsageEstimate(
        contracts=num_contracts,
        estimated_requests=num_contracts * req_per_contract,
        estimated_tokens=num_contracts * req_per_contract * tok_per_req,
    )


def create_contract_level_split_manifest(
    contract_ids: list[str],
    seed: int = 42,
    pilot_size: int = 25,
    train_ratio: float = 0.7,
    val_ratio: float = 0.15,
) -> dict:
    """Leakage-free contract-level split manifest."""
    rng = random.Random(seed)
    shuffled = list(dict.fromkeys(contract_ids))
    rng.shuffle(shuffled)
    subset = shuffled[:pilot_size] if pilot_size else shuffled
    n = len(subset)
    n_train = int(n * train_ratio)
    n_val = int(n * val_ratio)
    return {
        "seed": seed,
        "pilot_size": pilot_size,
        "total_contracts": n,
        "train_contracts": subset[:n_train],
        "val_contracts": subset[n_train : n_train + n_val],
        "test_contracts": subset[n_train + n_val :],
    }


def inspect_synthetic_samples() -> dict:
    sample_dir = ROOT / "sample_contracts"
    ann_path = sample_dir / "expected_annotations.json"
    if not ann_path.exists():
        return {"error": "expected_annotations.json not found"}
    annotations = json.loads(ann_path.read_text(encoding="utf-8"))
    return {
        "dataset": "AEGIS Synthetic Benchmark",
        "contracts": list(annotations.get("contracts", {}).keys()),
        "count": len(annotations.get("contracts", {})),
    }


def main():
    parser = argparse.ArgumentParser(description="AEGIS AI Research Evaluation Runner")
    parser.add_argument("--inspect-samples", action="store_true", help="Inspect synthetic sample dataset")
    parser.add_argument("--estimate-only", action="store_true", help="Estimate API requests and tokens without calling API")
    parser.add_argument("--pilot-size", type=int, choices=[10, 25, 50, 100], default=10)
    parser.add_argument("--config", choices=list(EXPERIMENT_CONFIGURATIONS.keys()), default="proposed_aegis_system")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--eval-file", type=str, help="Evaluate an exported predictions JSONL/JSON file against ground truth")
    args = parser.parse_args()

    if args.inspect_samples:
        print(json.dumps(inspect_synthetic_samples(), indent=2))
        return

    est = estimate_experiment_usage(args.pilot_size, args.config)
    if args.estimate_only or not args.eval_file:
        print(
            json.dumps(
                {
                    "configuration": args.config,
                    "components": EXPERIMENT_CONFIGURATIONS[args.config]["components"],
                    "pilot_size": args.pilot_size,
                    "estimated_api_requests": est.estimated_requests,
                    "estimated_total_tokens": est.estimated_tokens,
                    "note": "No remote API calls were executed. Supply --eval-file with real predictions to compute metrics.",
                },
                indent=2,
            )
        )
        return

    records = json.loads(Path(args.eval_file).read_text(encoding="utf-8"))
    summary = evaluate_predictions(records)
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
