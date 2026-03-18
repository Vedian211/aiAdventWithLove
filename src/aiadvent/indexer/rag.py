"""RAG pipeline: question → (rewrite) → search → (rerank/filter) → augment → LLM → answer."""

import os
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import List, Optional

from openai import OpenAI

from .embedder import Embedder, get_embedder
from .store import VectorStore
from .reranker import Reranker


RAG_SYSTEM_PROMPT = """Ты помощник, который отвечает ТОЛЬКО на основе предоставленного контекста.
Правила:
- Используй только информацию из контекста ниже
- Если ответа нет в контексте, скажи "В предоставленных документах нет информации по этому вопросу"
- Указывай источник (имя файла) для ключевых утверждений
- Отвечай на языке вопроса"""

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
    mode: str = "rag"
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

    context_parts = []
    sources = []
    for chunk, dist in results:
        meta = chunk["metadata"]
        source_label = f"{meta.get('title', '?')} | {meta.get('section', '')}"
        context_parts.append(f"[Источник: {source_label}]\n{chunk['text']}")
        sources.append({"source": source_label, "distance": dist})

    context = "\n\n---\n\n".join(context_parts)
    user_prompt = f"Контекст:\n{context}\n\nВопрос: {question}"

    answer = llm.generate(RAG_SYSTEM_PROMPT, user_prompt)
    return RAGResult(answer=answer, sources=sources, mode="rag", rewritten_query=rewritten)


def ask_no_rag(question: str, llm: LLM) -> RAGResult:
    answer = llm.generate(NO_RAG_SYSTEM_PROMPT, question)
    return RAGResult(answer=answer, sources=[], mode="no_rag")
