"""Tests for PDF-aligned RAG tools and reranking."""

from services.rag.reranker import rerank_chunks
from services.rag.store import RetrievedChunk


def test_rerank_orders_by_lexical_overlap():
    hits = [
        RetrievedChunk("a", "unrelated text about cooking recipes", 0.9, 0.9, 0.1, {}),
        RetrievedChunk("b", "emergency fund savings for young adults", 0.5, 0.5, 0.5, {}),
    ]
    out = rerank_chunks("emergency fund savings", hits, top_k=1)
    assert len(out) == 1
    assert "emergency fund" in out[0].text
