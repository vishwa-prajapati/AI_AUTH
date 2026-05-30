"""Rerank retrieved chunks (PDF: hybrid retrieval + reranking)."""

from __future__ import annotations

import re
from typing import List

from services.rag.store import RetrievedChunk


def rerank_chunks(
    query: str,
    hits: List[RetrievedChunk],
    *,
    top_k: int,
) -> List[RetrievedChunk]:
    """
    Second-stage rerank using lexical overlap + prior hybrid score.
    Cross-encoder optional; default is lightweight (no extra model download).
    """
    if not hits or len(hits) <= top_k:
        return hits[:top_k]

    q_terms = set(_tokenize(query))
    scored: List[tuple[float, RetrievedChunk]] = []

    for h in hits:
        doc_terms = set(_tokenize(h.text))
        overlap = len(q_terms & doc_terms) / max(len(q_terms), 1)
        # Blend hybrid score (70%) with lexical rerank (30%)
        rerank_score = 0.7 * h.score + 0.3 * overlap
        scored.append((rerank_score, h))

    scored.sort(key=lambda x: x[0], reverse=True)
    out: List[RetrievedChunk] = []
    for rs, h in scored[:top_k]:
        out.append(RetrievedChunk(
            chunk_id=h.chunk_id,
            text=h.text,
            score=rs,
            dense_score=h.dense_score,
            bm25_score=h.bm25_score,
            metadata=h.metadata,
        ))
    return out


def _tokenize(text: str) -> List[str]:
    return re.findall(r"[a-z0-9]+", text.lower())
