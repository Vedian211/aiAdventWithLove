"""Reranking and filtering strategies for RAG search results."""

from abc import ABC, abstractmethod
from typing import List, Tuple


class Reranker(ABC):
    @abstractmethod
    def rerank(self, query: str, results: List[Tuple[dict, float]]) -> List[Tuple[dict, float]]:
        ...

    @abstractmethod
    def name(self) -> str:
        ...


class ThresholdFilter(Reranker):
    """Filter results by L2 distance threshold."""

    def __init__(self, threshold: float = 1.0, top_k: int = 5):
        self._threshold = threshold
        self._top_k = top_k

    def rerank(self, query: str, results: List[Tuple[dict, float]]) -> List[Tuple[dict, float]]:
        filtered = [(chunk, dist) for chunk, dist in results if dist <= self._threshold]
        return filtered[:self._top_k]

    def name(self) -> str:
        return f"threshold(t={self._threshold})"


class HeuristicReranker(Reranker):
    """Rerank by combining FAISS distance with keyword overlap score."""

    def __init__(self, top_k: int = 5, keyword_weight: float = 0.4, distance_weight: float = 0.6):
        self._top_k = top_k
        self._kw = keyword_weight
        self._dw = distance_weight

    def _keyword_score(self, query: str, text: str) -> float:
        query_words = set(query.lower().split())
        text_lower = text.lower()
        if not query_words:
            return 0.0
        hits = sum(1 for w in query_words if w in text_lower)
        return hits / len(query_words)

    def rerank(self, query: str, results: List[Tuple[dict, float]]) -> List[Tuple[dict, float]]:
        if not results:
            return []
        max_dist = max(d for _, d in results) or 1.0
        scored = []
        for chunk, dist in results:
            dist_score = 1.0 - (dist / max_dist)
            kw_score = self._keyword_score(query, chunk["text"])
            combined = self._dw * dist_score + self._kw * kw_score
            scored.append((chunk, dist, combined))
        scored.sort(key=lambda x: x[2], reverse=True)
        return [(chunk, dist) for chunk, dist, _ in scored[:self._top_k]]

    def name(self) -> str:
        return "heuristic"


class CrossEncoderReranker(Reranker):
    """Rerank using LLM to score query-chunk relevance (0-10)."""

    def __init__(self, llm, top_k: int = 5):
        self._llm = llm
        self._top_k = top_k

    def _score_chunk(self, query: str, text: str) -> float:
        prompt = (
            f"Rate relevance of the document to the query on scale 0-10. "
            f"Reply with ONLY a number.\n\n"
            f"Query: {query}\n\nDocument: {text[:500]}"
        )
        try:
            resp = self._llm.generate("You are a relevance scorer. Reply with only a number 0-10.", prompt)
            return float(resp.strip().split()[0])
        except (ValueError, IndexError):
            return 0.0

    def rerank(self, query: str, results: List[Tuple[dict, float]]) -> List[Tuple[dict, float]]:
        scored = []
        for chunk, dist in results:
            score = self._score_chunk(query, chunk["text"])
            scored.append((chunk, dist, score))
        scored.sort(key=lambda x: x[2], reverse=True)
        return [(chunk, dist) for chunk, dist, _ in scored[:self._top_k]]

    def name(self) -> str:
        return "cross_encoder"


def get_reranker(strategy: str, top_k: int = 5, threshold: float = 1.0, llm=None) -> Reranker:
    if strategy == "threshold":
        return ThresholdFilter(threshold=threshold, top_k=top_k)
    elif strategy == "heuristic":
        return HeuristicReranker(top_k=top_k)
    elif strategy == "cross_encoder":
        if llm is None:
            raise ValueError("cross_encoder reranker requires an LLM instance")
        return CrossEncoderReranker(llm=llm, top_k=top_k)
    else:
        raise ValueError(f"Unknown reranker strategy: {strategy}")
