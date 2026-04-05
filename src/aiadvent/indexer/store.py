"""Vector store: FAISS index + JSON metadata."""

import json
import os
from dataclasses import asdict
from typing import List, Tuple

import numpy as np

from .chunker import Chunk


class VectorStore:
    def __init__(self):
        self._index = None
        self._chunks_meta: List[dict] = []  # chunk_id -> {text, metadata}
        self._embedder_name: str = ""
        self._dimension: int = 0

    def build(self, chunks: List[Chunk], embeddings: List[List[float]], embedder_name: str):
        import faiss

        self._embedder_name = embedder_name
        self._dimension = len(embeddings[0])
        self._index = faiss.IndexFlatL2(self._dimension)

        vectors = np.array(embeddings, dtype="float32")
        self._index.add(vectors)

        self._chunks_meta = [
            {"chunk_id": c.chunk_id, "text": c.text, "metadata": c.metadata}
            for c in chunks
        ]

    def search(self, query_embedding: List[float], top_k: int = 5) -> List[Tuple[dict, float]]:
        """Returns list of (chunk_dict, distance) sorted by relevance."""
        query_vec = np.array([query_embedding], dtype="float32")
        distances, indices = self._index.search(query_vec, top_k)

        results = []
        for dist, idx in zip(distances[0], indices[0]):
            if idx < 0:
                continue
            results.append((self._chunks_meta[idx], float(dist)))
        return results

    def save(self, directory: str):
        import faiss

        os.makedirs(directory, exist_ok=True)
        faiss.write_index(self._index, os.path.join(directory, "index.faiss"))

        meta = {
            "embedder": self._embedder_name,
            "dimension": self._dimension,
            "num_chunks": len(self._chunks_meta),
            "chunks": self._chunks_meta,
        }
        with open(os.path.join(directory, "metadata.json"), "w", encoding="utf-8") as f:
            json.dump(meta, f, ensure_ascii=False, indent=2)

    def load(self, directory: str):
        import faiss

        self._index = faiss.read_index(os.path.join(directory, "index.faiss"))

        with open(os.path.join(directory, "metadata.json"), "r", encoding="utf-8") as f:
            meta = json.load(f)

        self._embedder_name = meta["embedder"]
        self._dimension = meta["dimension"]
        self._chunks_meta = meta["chunks"]

    @property
    def size(self) -> int:
        return len(self._chunks_meta)

    @property
    def embedder_name(self) -> str:
        return self._embedder_name
