"""Embedding providers: abstract interface + OpenAI and Ollama implementations."""

import os
from abc import ABC, abstractmethod
from typing import List

from openai import OpenAI


class Embedder(ABC):
    @abstractmethod
    def embed(self, texts: List[str]) -> List[List[float]]:
        ...

    @abstractmethod
    def dimension(self) -> int:
        ...

    @abstractmethod
    def name(self) -> str:
        ...


class OpenAIEmbedder(Embedder):
    def __init__(self, model: str = "text-embedding-3-small", api_key: str = None):
        self._model = model
        self._client = OpenAI(api_key=api_key or os.getenv("OPENAI_API_KEY"))
        self._dim = None

    def embed(self, texts: List[str]) -> List[List[float]]:
        # batch in groups of 100 (API limit ~2048, but 100 is safe)
        all_embeddings = []
        for i in range(0, len(texts), 100):
            batch = texts[i:i + 100]
            resp = self._client.embeddings.create(model=self._model, input=batch)
            vecs = [item.embedding for item in resp.data]
            if self._dim is None:
                self._dim = len(vecs[0])
            all_embeddings.extend(vecs)
        return all_embeddings

    def dimension(self) -> int:
        if self._dim is None:
            # probe with a tiny request
            resp = self._client.embeddings.create(model=self._model, input=["test"])
            self._dim = len(resp.data[0].embedding)
        return self._dim

    def name(self) -> str:
        return f"openai/{self._model}"


class OllamaEmbedder(Embedder):
    """Ollama local embedder — placeholder for future local RAG."""

    def __init__(self, model: str = "nomic-embed-text", base_url: str = "http://localhost:11434"):
        self._model = model
        self._base_url = base_url
        self._dim = None

    def embed(self, texts: List[str]) -> List[List[float]]:
        import requests
        all_embeddings = []
        for text in texts:
            resp = requests.post(
                f"{self._base_url}/api/embed",
                json={"model": self._model, "input": text},
            )
            resp.raise_for_status()
            vec = resp.json()["embeddings"][0]
            if self._dim is None:
                self._dim = len(vec)
            all_embeddings.append(vec)
        return all_embeddings

    def dimension(self) -> int:
        if self._dim is None:
            vecs = self.embed(["test"])
            self._dim = len(vecs[0])
        return self._dim

    def name(self) -> str:
        return f"ollama/{self._model}"


def get_embedder(provider: str = "openai", **kwargs) -> Embedder:
    if provider == "openai":
        return OpenAIEmbedder(**kwargs)
    elif provider == "ollama":
        return OllamaEmbedder(**kwargs)
    else:
        raise ValueError(f"Unknown embedder provider: {provider}")
