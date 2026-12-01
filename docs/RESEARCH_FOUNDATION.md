# AEGIS AI — Scientific Research Foundation

> **Understand Every Clause. Verify Every Insight.**

This document records the scientific literature and engineering concepts informing **AEGIS AI — Cloud Contract Intelligence**, distinguishing what is **implemented in the current cloud runtime** from **offline research / Colab evaluation modules** and **proposed future components**. No synthetic benchmark scores or unverified claims are reported here.

---

## 1. Domain Adaptation & Legal Language Representation (Context & Future Adapters)

| Concept | Standard Reference | Software Relevance | Implementation Status & Limitations |
|---|---|---|---|
| **BERT** | Devlin et al. (2019), *BERT: Pre-training of Deep Bidirectional Transformers for Language Understanding*, NAACL-HLT. | Conceptual basis for contextual token representations and span/classification tasks. | **Not loaded in Render runtime** due to free-tier 512 MB RAM and CPU-only constraints. |
| **Legal-BERT** | Chalkidis et al. (2020), *LEGAL-BERT: The Muppets straight out of Law School*, Findings of EMNLP. | Domain-adapted legal encoder benchmarked for provision classification and legal text understanding. | **Colab/Kaggle Research Scope**; omitted from the lightweight Render backend. |
| **Contracts-BERT** | Chalkidis et al. (2020) / legal-domain contract pretraining variants (`nlpaueb/legal-bert-base-uncased` and contract-adapted encoders). | Contract-specific encoder representation for clause classification and semantic matching. | **Proposed Future Remote Adapter** (`EmbeddingProvider` interface in `backend/ai_engine/retrieval/retriever.py`). |

---

## 2. Contract Taxonomies & Reasoning Benchmarks

| Concept | Standard Reference | Software Relevance | Implementation Status & Limitations |
|---|---|---|---|
| **CUAD (Contract Understanding Atticus Dataset)** | Hendrycks et al. (2021), *CUAD: An Expert-Annotated NLP Dataset for Legal Contract Review*, NeurIPS Datasets and Benchmarks. | Defines the 41 commercial contract clause categories (`CUAD_41_CATEGORIES` in `backend/app/core/constants.py`), cleanly separated from `EXTENDED_CONTRACT_CATEGORIES`. | **Implemented** as the core structured clause taxonomy and prompt schema (`GROUPED_CLAUSE_PROMPT_V1`). |
| **ContractNLI** | Koreeda & Manning (2021), *ContractNLI: A Dataset for Document-level Natural Language Inference for Contracts*, Findings of EMNLP. | Motivates evidence-span identification and explicit NLI-style entailment / contradiction / not-mentioned verification (`supported`, `partially_supported`, `conflicting_evidence`, `insufficient_evidence`). | **Implemented conceptually** in `backend/ai_engine/verification/trustworthiness.py` via verification passes and deterministic negation/number checks; not trained as a local NLI classifier. |
| **LEDGAR** | Tuggener et al. (2020), *LEDGAR: A Large-Scale Multi-label Corpus for Text Classification of Legal Provisions in Contracts*, LREC. | Informs multi-label legal provision classification and section-level categorization. | **Conceptual reference** informing provision grouping; standalone LEDGAR fine-tuned models run only in external research notebooks. |
| **LegalBench** | Guha et al. (2023), *LegalBench: A Collaboratively Built Benchmark for Measuring Legal Reasoning in Large Language Models*, NeurIPS. | Informs structured legal reasoning prompts, rule application, and exception analysis. | **Conceptual reference** for reasoning prompts (`backend/ai_engine/prompts/templates.py`); full LegalBench evaluation is external. |
| **LegalBench-RAG** | Pipitone & Alami (2024), *LegalBench-RAG: A Benchmark for Retrieval-Augmented Generation in the Legal Domain*. | Motivates precision-focused chunking, span-exact citation evaluation, and avoiding bloated context windows. | **Implemented** in hierarchical parent/child chunking (`backend/app/services/document_processor.py`) and retrieval/evidence metrics (`research/metrics/evaluator.py`). |

---

## 3. Retrieval-Augmented Generation & Hybrid Retrieval

| Concept | Standard Reference | Software Relevance | Implementation Status & Limitations |
|---|---|---|---|
| **RAG (Retrieval-Augmented Generation)** | Lewis et al. (2020), *Retrieval-Augmented Generation for Knowledge-Intensive NLP Tasks*, NeurIPS. | Grounds clause extraction, risk detection, contradiction checks, and Q&A strictly in retrieved contract chunks wrapped as untrusted evidence (`wrap_untrusted_evidence`). | **Implemented** across `backend/ai_engine/orchestration/pipeline.py`. |
| **BM25 Lexical Retrieval** | Robertson & Zaragoza (2009), *The Probabilistic Relevance Framework: BM25 and Beyond*, Foundations and Trends in Information Retrieval. | Powers fast, CPU-friendly lexical retrieval (`rank_bm25.BM25Okapi`) enhanced with legal synonym expansion, exact phrase/heading matching, and neighbor/cross-reference expansion. | **Implemented** in `ContractRetriever` (`backend/ai_engine/retrieval/retriever.py`). |
| **Sentence-BERT** | Reimers & Gurevych (2019), *Sentence-BERT: Sentence Embeddings using Siamese BERT-Networks*, EMNLP. | Dense bi-encoder semantic similarity for paraphrased legal obligations that differ lexically from query terms. | **Interface Ready / Future Remote Adapter** (`EmbeddingProvider` in `retriever.py`, disabled by default via `ENABLE_REMOTE_EMBEDDINGS=false`). |
| **Reciprocal Rank Fusion (RRF)** | Cormack, Clarke & Buettcher (2009), *Reciprocal Rank Fusion outperforms Condorcet and individual Rank Learning Methods*, SIGIR. | Combines ranked lists (`rrf_fuse(..., k=60)`) across BM25, heading/exact matches, and optional semantic embeddings without score-scale calibration issues. | **Implemented** in `rrf_fuse` (`backend/ai_engine/retrieval/retriever.py`). |

---

## 4. Verification, Uncertainty & Evaluation

| Concept | Standard Reference | Software Relevance | Implementation Status & Limitations |
|---|---|---|---|
| **Selective Prediction / Abstention** | El-Yaniv & Wiener (2010), *On the Foundations of Noise-free Selective Classification*, JMLR; Geifman & El-Yaniv (2017), *Selective Classification for Deep Neural Networks*, NeurIPS. | Enables the system to abstain (`insufficient_evidence`, `"Incomplete / Unscored"` risk indicator when extraction fails or coverage < 30%) instead of hallucinating or issuing misleadingly low risk scores. | **Implemented** in `compute_transparent_risk_score` (`scorer.py`) and `research/metrics/evaluator.py` (accuracy-coverage curves). |
| **Quote & Claim Verification** | Grounded verification pattern combining string matching and independent/separate verification passes. | Rejects fabricated quotes and non-existent `chunk_id`s (`verify_and_resolve_evidence`), checks numerical/negation consistency (`deterministic_claim_consistency_check`), and runs a secondary verification pass (`verify_claim_with_ai`). | **Implemented** in `backend/ai_engine/verification/trustworthiness.py`. Note: if `VERIFIER_MODEL` is empty or unavailable on Groq free tier, verification uses a separately prompted pass on the primary model and explicitly discloses non-independent verification. |
| **Evaluation Toolkit** | Standard QA/IR/classification metrics (Exact Match, Token F1, Span IoU, Recall@k, MRR, Macro/Micro F1, Selective Prediction curve). | Evaluates extraction, retrieval, and abstention quality against `sample_contracts/expected_annotations.json` or Colab datasets. | **Implemented** in `research/metrics/evaluator.py`, `research/evaluation/run_benchmark.py`, and `research/notebooks/aegis_colab_research_experiments.ipynb`. |

---

## 5. Limitations & Scientific Honesty

1. **Decision Support, Not Legal Advice**: AEGIS AI produces structured review indicators and grounded excerpts for qualified human reviewers (`requires_human_review` workflow); outputs are not legal opinions.
2. **Lexical-First Free Deployment**: Without `ENABLE_REMOTE_EMBEDDINGS=true`, retrieval relies on BM25 + legal synonym expansion + structural expansion rather than dense embeddings.
3. **No Heavy Local OCR**: Scanned PDFs with insufficient extractable text are detected and flagged as `ocr_required` rather than silently producing bad extractions.
4. **No Unverified Benchmark Claims**: Model performance on external datasets (e.g., full CUAD or ContractNLI) must be empirically measured via the research notebook and evaluation pipeline before making comparative claims.
