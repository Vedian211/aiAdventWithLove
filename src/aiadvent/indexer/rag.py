"""RAG pipeline: question → (rewrite) → search → (rerank/filter) → augment → LLM → answer."""

import json
import os
import re
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import List, Optional

from openai import OpenAI

from .embedder import Embedder, get_embedder
from .store import VectorStore
from .reranker import Reranker


DEFAULT_RELEVANCE_THRESHOLD = 1.5

RAG_SYSTEM_PROMPT = """Ты помощник, который отвечает ТОЛЬКО на основе предоставленного контекста.

Правила:
- Используй только информацию из контекста ниже
- Если ответа нет в контексте, скажи "НЕ ЗНАЮ" и попроси уточнить вопрос
- Отвечай на языке вопроса

Формат ответа — строго JSON:
{
  "answer": "твой ответ здесь",
  "quotes": [
    {"text": "точная цитата из контекста", "source": "имя файла | секция"},
    ...
  ]
}

Требования к цитатам:
- Каждое утверждение подкрепляй цитатой — точным фрагментом из контекста
- Минимум 1 цитата на ответ
- Цитата должна быть дословной копией текста из контекста"""

NO_RAG_SYSTEM_PROMPT = """Ты помощник, который отвечает на вопросы. Отвечай на языке вопроса."""

REWRITE_SYSTEM_PROMPT = """You are a search query optimizer. Rewrite the user's question to improve vector search retrieval.
Rules:
- Keep the same language as the original question
- Add relevant synonyms and technical terms
- Make the query more specific
- Reply with ONLY the rewritten query, nothing else"""


@dataclass
class RAGResult:
    answer: str
    sources: List[dict] = field(default_factory=list)
    quotes: List[dict] = field(default_factory=list)
    mode: str = "rag"
    confident: bool = True
    rewritten_query: Optional[str] = None


# --------------- LLM abstraction ---------------

class LLM(ABC):
    @abstractmethod
    def generate(self, system_prompt: str, user_prompt: str) -> str:
        ...

    @abstractmethod
    def name(self) -> str:
        ...


class OpenAILLM(LLM):
    def __init__(self, model: str = "gpt-4o-mini", api_key: str = None):
        self._model = model
        self._client = OpenAI(api_key=api_key or os.getenv("OPENAI_API_KEY"))

    def generate(self, system_prompt: str, user_prompt: str) -> str:
        resp = self._client.chat.completions.create(
            model=self._model,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            temperature=0,
        )
        return resp.choices[0].message.content

    def name(self) -> str:
        return f"openai/{self._model}"


class OllamaLLM(LLM):
    def __init__(self, model: str = "mistral", base_url: str = "http://localhost:11434"):
        self._model = model
        self._base_url = base_url

    def generate(self, system_prompt: str, user_prompt: str) -> str:
        import requests
        resp = requests.post(
            f"{self._base_url}/api/chat",
            json={
                "model": self._model,
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                "stream": False,
            },
        )
        resp.raise_for_status()
        return resp.json()["message"]["content"]

    def name(self) -> str:
        return f"ollama/{self._model}"


def get_llm(provider: str = "openai", **kwargs) -> LLM:
    if provider == "openai":
        return OpenAILLM(**kwargs)
    elif provider == "ollama":
        return OllamaLLM(**kwargs)
    else:
        raise ValueError(f"Unknown LLM provider: {provider}")


# --------------- Query rewrite ---------------

def rewrite_query(question: str, llm: LLM) -> str:
    return llm.generate(REWRITE_SYSTEM_PROMPT, question).strip()


# --------------- Response parsing ---------------

def _parse_rag_response(raw: str) -> dict:
    """Parse structured JSON response from LLM. Fallback to raw text."""
    # Try to extract JSON from response (model may wrap it in markdown)
    json_match = re.search(r'\{[\s\S]*\}', raw)
    if json_match:
        try:
            data = json.loads(json_match.group())
            return {
                "answer": data.get("answer", raw),
                "quotes": data.get("quotes", []),
            }
        except json.JSONDecodeError:
            pass
    return {"answer": raw, "quotes": []}


# --------------- RAG query ---------------

def ask_rag(
    question: str,
    store: VectorStore,
    embedder: Embedder,
    llm: LLM,
    top_k: int = 5,
    reranker: Optional[Reranker] = None,
    top_k_initial: Optional[int] = None,
    use_rewrite: bool = False,
    relevance_threshold: float = DEFAULT_RELEVANCE_THRESHOLD,
) -> RAGResult:
    rewritten = None
    search_query = question

    if use_rewrite:
        rewritten = rewrite_query(question, llm)
        search_query = rewritten

    fetch_k = top_k_initial or (top_k * 3 if reranker else top_k)
    query_vec = embedder.embed([search_query])[0]
    results = store.search(query_vec, top_k=fetch_k)

    if reranker:
        results = reranker.rerank(question, results)
        results = results[:top_k]
    else:
        results = results[:top_k]

    # Filter by relevance threshold
    relevant = [(chunk, dist) for chunk, dist in results if dist <= relevance_threshold]

    sources = []
    for chunk, dist in results:
        meta = chunk["metadata"]
        sources.append({
            "source": f"{meta.get('title', '?')} | {meta.get('section', '')}",
            "distance": dist,
        })

    # If no relevant chunks — return "don't know"
    if not relevant:
        return RAGResult(
            answer="Не удалось найти достаточно релевантную информацию. Пожалуйста, уточните вопрос.",
            sources=sources,
            quotes=[],
            mode="rag",
            confident=False,
            rewritten_query=rewritten,
        )

    context_parts = []
    for chunk, dist in relevant:
        meta = chunk["metadata"]
        source_label = f"{meta.get('title', '?')} | {meta.get('section', '')}"
        context_parts.append(f"[Источник: {source_label}]\n{chunk['text']}")

    context = "\n\n---\n\n".join(context_parts)
    user_prompt = f"Контекст:\n{context}\n\nВопрос: {question}"

    raw_answer = llm.generate(RAG_SYSTEM_PROMPT, user_prompt)
    parsed = _parse_rag_response(raw_answer)

    return RAGResult(
        answer=parsed["answer"],
        sources=sources,
        quotes=parsed["quotes"],
        mode="rag",
        confident=True,
        rewritten_query=rewritten,
    )


def ask_no_rag(question: str, llm: LLM) -> RAGResult:
    answer = llm.generate(NO_RAG_SYSTEM_PROMPT, question)
    return RAGResult(answer=answer, sources=[], quotes=[], mode="no_rag", confident=True)
