"""Local semantic embedding and cosine similarity scoring via FastEmbed."""

from __future__ import annotations

import os
from functools import lru_cache
from typing import Iterable, Protocol

import numpy as np

from find_engine.models import SearchCandidate

DEFAULT_EMBEDDING_MODEL = "BAAI/bge-small-en-v1.5"


class TextEmbedder(Protocol):
    """Protocol for embedding batches of strings into vector arrays."""

    def embed(self, texts: list[str]) -> Iterable[np.ndarray]:
        ...


@lru_cache(maxsize=2)
def get_fastembed_model(model_name: str = DEFAULT_EMBEDDING_MODEL) -> TextEmbedder:
    """Lazy-load and cache the FastEmbed ONNX model in memory."""
    from fastembed import TextEmbedding

    return TextEmbedding(model_name=model_name)


def score_semantic(
    query: str,
    candidates: list[SearchCandidate],
    embedder: TextEmbedder | None = None,
) -> list[float]:
    """Compute [0, 1] cosine similarity between the query and each candidate."""
    if not candidates:
        return []

    model_name = os.getenv("FIND_EMBEDDING_MODEL", DEFAULT_EMBEDDING_MODEL).strip() or DEFAULT_EMBEDDING_MODEL
    model = embedder or get_fastembed_model(model_name)

    doc_texts = [
        f"{c.title}. {c.snippet}".strip() if c.snippet else c.title
        for c in candidates
    ]
    vectors = [np.asarray(v, dtype=np.float32) for v in model.embed([query, *doc_texts])]
    query_vec = vectors[0]
    doc_vecs = vectors[1:]

    q_norm = float(np.linalg.norm(query_vec))
    if q_norm <= 1e-12:
        return [0.0] * len(candidates)

    scores: list[float] = []
    for d_vec in doc_vecs:
        d_norm = float(np.linalg.norm(d_vec))
        if d_norm <= 1e-12:
            scores.append(0.0)
            continue
        cosine = float(np.dot(query_vec, d_vec) / (q_norm * d_norm))
        scores.append(round(max(0.0, min(1.0, cosine)), 4))
    return scores
