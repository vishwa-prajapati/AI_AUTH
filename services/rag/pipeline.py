"""RAG orchestration: search → ingest → retrieve → log."""

from __future__ import annotations

from functools import lru_cache
from typing import Dict, List, Optional

from loguru import logger

from models import MemoryIOLog
from services.rag.config import get_rag_config
from services.rag.schema import ensure_run_rag_schema
from services.rag.store import HybridVectorStore, RetrievedChunk
from services.rag.web_search import search_web
from utils.observability import obs_store

_store_cache: Dict[str, HybridVectorStore] = {}


def clear_store_cache(run_id: Optional[str] = None) -> None:
    """Drop cached HybridVectorStore instances (e.g. after chroma wipe)."""
    global _store_cache
    if run_id is None:
        _store_cache.clear()
        return
    prefix = f"{run_id}::"
    for key in list(_store_cache.keys()):
        if key.startswith(prefix):
            del _store_cache[key]


def _cache_key(run_id: str, namespace: str) -> str:
    return f"{run_id}::{namespace}"


class RAGPipeline:
    """Per-run RAG with hybrid retrieval and observability logging."""

    def __init__(self, run_id: str) -> None:
        self.run_id = run_id
        self._cfg = get_rag_config()
        ensure_run_rag_schema(run_id)

    @property
    def enabled(self) -> bool:
        return bool(self._cfg.get("enabled", True))

    def _store(self, namespace: str) -> HybridVectorStore:
        key = _cache_key(self.run_id, namespace)
        if key not in _store_cache:
            _store_cache[key] = HybridVectorStore(self.run_id, namespace)
        return _store_cache[key]

    def ingest_documents(
        self,
        namespace: str,
        documents: List[Dict[str, str]],
    ) -> int:
        """Ingest pre-loaded documents (reference PDFs, etc.) into a namespace."""
        if not self.enabled or not documents:
            return 0
        store = self._store(namespace)
        n = store.ingest_documents(documents)
        store.persist()
        self._log_io("write", f"rag_ingest/{namespace}", f"{n} chunks from {len(documents)} docs")
        return n

    def ingest_for_query(
        self,
        namespace: str,
        query: str,
        *,
        topic: str = "",
        extra_documents: Optional[List[Dict[str, str]]] = None,
    ) -> int:
        """Web search + optional docs → chunk → index."""
        if not self.enabled:
            return 0

        documents: List[Dict[str, str]] = list(extra_documents or [])
        for hit in search_web(f"{topic} {query}".strip()):
            documents.append({
                "content": hit["content"],
                "source": hit.get("url") or hit.get("title", "web"),
                "title": hit.get("title", ""),
                "url": hit.get("url", ""),
            })

        if not documents:
            return 0

        store = self._store(namespace)
        n = store.ingest_documents(documents)
        store.persist()
        self._log_io("write", f"rag_ingest/{namespace}", f"{n} chunks for query: {query[:80]}")
        logger.debug("RAG ingested {} chunks | ns={} | query={}", n, namespace, query[:50])
        return n

    def retrieve(
        self,
        namespace: str,
        query: str,
        *,
        agent_name: str = "rag",
        top_k: Optional[int] = None,
    ) -> List[RetrievedChunk]:
        if not self.enabled:
            return []

        store = self._store(namespace)
        hits = store.retrieve(query, top_k=top_k)
        summary = "; ".join(
            f"{h.chunk_id[:6]}:{h.score:.2f}" for h in hits[:5]
        ) or "no hits"
        self._log_io("read", f"rag_retrieve/{namespace}", f"q={query[:60]} | {summary}")
        obs_store.add_memory_io(
            self.run_id,
            MemoryIOLog(
                run_id=self.run_id,
                agent_name=agent_name,
                operation="read",
                key=f"rag/{namespace}",
                value_summary=f"query={query[:80]} | top_k={len(hits)} | {summary}",
            ),
        )
        return hits

    def format_context(self, hits: List[RetrievedChunk]) -> str:
        if not hits:
            return ""
        lines = ["RETRIEVED GROUNDING CONTEXT (cite source labels):"]
        for i, h in enumerate(hits, 1):
            src = h.metadata.get("title") or h.metadata.get("source") or "source"
            lines.append(f"[{i}] ({src}, score={h.score:.2f})\n{h.text}")
        return "\n\n".join(lines)

    def _log_io(self, operation: str, key: str, summary: str) -> None:
        obs_store.add_memory_io(
            self.run_id,
            MemoryIOLog(
                run_id=self.run_id,
                agent_name="rag_pipeline",
                operation=operation,
                key=key,
                value_summary=summary,
            ),
        )


def get_rag_pipeline(run_id: str) -> RAGPipeline:
    return RAGPipeline(run_id)
