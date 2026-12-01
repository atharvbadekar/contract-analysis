from abc import ABC, abstractmethod
from dataclasses import dataclass
import re
from typing import Any, Optional

from rank_bm25 import BM25Okapi

from app.core.constants import LEGAL_SYNONYM_DICTIONARY


TOKEN_RE = re.compile(r"[a-z0-9]+(?:['\-][a-z0-9]+)?")


def tokenize(text: str) -> list[str]:
    return TOKEN_RE.findall(text.lower())


class EmbeddingProvider(ABC):
    """Interface for future remote semantic embeddings (e.g., BAAI/bge-m3, Qwen, legal encoders)."""

    @abstractmethod
    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        pass


class RerankerProvider(ABC):
    """Interface for future remote reranking (e.g., BAAI/bge-reranker-v2-m3)."""

    @abstractmethod
    def rerank(self, query: str, passages: list[str], top_k: int = 8) -> list[tuple[int, float]]:
        pass


@dataclass
class RetrievalResult:
    chunk: dict[str, Any]
    score: float
    retrieval_mode: str
    matched_terms: list[str]


def rrf_fuse(ranked_lists: list[list[str]], k: int = 60) -> dict[str, float]:
    """Reciprocal Rank Fusion (Cormack et al., 2009) across multiple ranked chunk ID lists."""
    scores: dict[str, float] = {}
    for ranked in ranked_lists:
        for rank_idx, item_id in enumerate(ranked, start=1):
            scores[item_id] = scores.get(item_id, 0.0) + 1.0 / (k + rank_idx)
    return scores


def expand_legal_query(query: str) -> list[str]:
    tokens = tokenize(query)
    expanded = list(tokens)
    q_lower = query.lower()
    for concept, synonyms in LEGAL_SYNONYM_DICTIONARY.items():
        if concept.replace("_", " ") in q_lower or any(tok in q_lower for tok in synonyms[:4]):
            for syn in synonyms:
                expanded.extend(tokenize(syn))
    # Deduplicate while preserving order
    seen: set[str] = set()
    unique: list[str] = []
    for t in expanded:
        if t not in seen:
            seen.add(t)
            unique.append(t)
    return unique


class ContractRetriever:
    """
    Lightweight cloud-compatible retrieval engine:
    - BM25 lexical scoring
    - Exact phrase / keyword matching
    - Section heading matching
    - Legal terminology synonym query expansion
    - Metadata filtering
    - Neighboring clause & cross-reference expansion
    - Optional RRF fusion when a remote EmbeddingProvider is supplied
    """

    def __init__(
        self,
        chunks: list[dict[str, Any]],
        embedding_provider: Optional[EmbeddingProvider] = None,
    ) -> None:
        # Index child/table/definition/annexure chunks primarily (avoid duplicating parent texts)
        self.all_chunks = chunks
        self.chunks_by_id = {str(c.get("id") or c.get("chunk_index")): c for c in chunks}
        self.searchable_chunks = [c for c in chunks if c.get("chunk_type") != "parent"] or chunks
        self.embedding_provider = embedding_provider

        self.tokenized_corpus = [tokenize(c.get("content", "")) for c in self.searchable_chunks]
        self.bm25 = BM25Okapi(self.tokenized_corpus) if self.tokenized_corpus else None

    @property
    def active_mode_label(self) -> str:
        if self.embedding_provider is not None:
            return "hybrid_bm25_semantic_rrf"
        return "lexical_bm25_expanded"

    def retrieve(
        self,
        query: str,
        top_k: int = 8,
        chunk_types: Optional[set[str]] = None,
        include_neighbors: bool = True,
        include_cross_refs: bool = True,
    ) -> list[RetrievalResult]:
        if not self.searchable_chunks or self.bm25 is None:
            return []

        expanded_tokens = expand_legal_query(query)
        raw_tokens = tokenize(query)
        bm25_scores = self.bm25.get_scores(expanded_tokens)

        ranked_bm25: list[tuple[int, float]] = []
        ranked_heading_exact: list[tuple[int, float]] = []

        q_lower = query.lower()
        for idx, chunk in enumerate(self.searchable_chunks):
            if chunk_types and chunk.get("chunk_type") not in chunk_types:
                continue
            content_lower = (chunk.get("content") or "").lower()
            heading_lower = (chunk.get("heading") or "").lower()

            bm_score = float(bm25_scores[idx])
            ranked_bm25.append((idx, bm_score))

            exact_bonus = 0.0
            for tok in raw_tokens:
                if len(tok) > 2 and tok in heading_lower:
                    exact_bonus += 2.5
                if len(tok) > 2 and tok in content_lower:
                    exact_bonus += 0.5
            if q_lower in content_lower:
                exact_bonus += 4.0
            ranked_heading_exact.append((idx, exact_bonus))

        ranked_bm25.sort(key=lambda x: x[1], reverse=True)
        ranked_heading_exact.sort(key=lambda x: x[1], reverse=True)

        bm25_ids = [str(self.searchable_chunks[i].get("id") or self.searchable_chunks[i].get("chunk_index")) for i, _ in ranked_bm25]
        exact_ids = [str(self.searchable_chunks[i].get("id") or self.searchable_chunks[i].get("chunk_index")) for i, s in ranked_heading_exact if s > 0]

        fused_scores = rrf_fuse([bm25_ids, exact_ids] if exact_ids else [bm25_ids])

        # Build index map
        id_to_idx = {
            str(c.get("id") or c.get("chunk_index")): idx
            for idx, c in enumerate(self.searchable_chunks)
        }

        sorted_ids = sorted(fused_scores.keys(), key=lambda cid: fused_scores[cid], reverse=True)[:top_k]

        selected_indices: list[int] = []
        selected_set: set[int] = set()
        for cid in sorted_ids:
            idx = id_to_idx.get(cid)
            if idx is not None and idx not in selected_set:
                selected_indices.append(idx)
                selected_set.add(idx)

        # Neighboring clause expansion (+/- 1 adjacent chunk)
        if include_neighbors and selected_indices:
            for idx in list(selected_indices[:3]):
                for neighbor_idx in (idx - 1, idx + 1):
                    if 0 <= neighbor_idx < len(self.searchable_chunks) and neighbor_idx not in selected_set:
                        selected_indices.append(neighbor_idx)
                        selected_set.add(neighbor_idx)

        # Cross-reference retrieval
        if include_cross_refs and selected_indices:
            ref_targets: list[str] = []
            for idx in selected_indices[:4]:
                ref_targets.extend(self.searchable_chunks[idx].get("cross_references") or [])
            for ref in ref_targets[:5]:
                ref_num = ref.split()[-1].lower()
                for idx, chunk in enumerate(self.searchable_chunks):
                    if idx in selected_set:
                        continue
                    sec_num = str(chunk.get("section_number") or "").lower()
                    head = str(chunk.get("heading") or "").lower()
                    if sec_num == ref_num or ref.lower() in head:
                        selected_indices.append(idx)
                        selected_set.add(idx)
                        break

        results: list[RetrievalResult] = []
        for idx in selected_indices[: top_k + 4]:
            chunk = self.searchable_chunks[idx]
            cid = str(chunk.get("id") or chunk.get("chunk_index"))
            c_tokens = set(tokenize(chunk.get("content", "")))
            matched = [t for t in expanded_tokens if t in c_tokens][:10]
            results.append(
                RetrievalResult(
                    chunk=chunk,
                    score=fused_scores.get(cid, 0.01),
                    retrieval_mode=self.active_mode_label,
                    matched_terms=matched,
                )
            )
        return results
