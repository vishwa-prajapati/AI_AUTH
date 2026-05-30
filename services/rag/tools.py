"""
RAG tool contracts (PDF: tool use / function calling).

Agents call these tools instead of ad-hoc RAG logic — each call is logged to observability.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional

from loguru import logger

from models import MemoryIOLog
from services.rag.config import get_rag_config
from services.rag.document_loader import load_directory
from services.rag.pipeline import RAGPipeline
from services.rag.reranker import rerank_chunks
from services.rag.store import RetrievedChunk
from utils.observability import obs_store

CORPUS_NS = "corpus"


class RAGTools:
    """Explicit retrieval tools for Researcher / Writer agents."""

    def __init__(self, run_id: str) -> None:
        self.run_id = run_id
        self._pipeline = RAGPipeline(run_id)
        self._cfg = get_rag_config()

    @property
    def enabled(self) -> bool:
        return self._pipeline.enabled

    def tool_ingest_reference_sources(self, source_dir: Path) -> int:
        """Ingest user-uploaded PDFs/docs into global run corpus."""
        docs = load_directory(source_dir)
        if not docs:
            return 0
        n = self._pipeline.ingest_documents(CORPUS_NS, docs)
        self._log_tool(
            "ingest_reference_sources",
            f"{n} chunks from {len(docs)} files in {source_dir.name}",
        )
        return n

    def tool_web_search_and_ingest(
        self,
        namespace: str,
        query: str,
        *,
        topic: str = "",
    ) -> int:
        """Web search (Tavily) → chunk → vector store."""
        n = self._pipeline.ingest_for_query(namespace, query, topic=topic)
        self._log_tool("web_search_and_ingest", f"ns={namespace} q={query[:60]} → {n} chunks")
        return n

    def tool_retrieve(
        self,
        namespace: str,
        query: str,
        *,
        agent_name: str = "rag",
        include_corpus: bool = True,
    ) -> List[RetrievedChunk]:
        """
        Hybrid dense + BM25 retrieve, then rerank (PDF requirement).
        Optionally merges hits from run-level reference corpus.
        """
        cfg = self._cfg.get("retrieval", {})
        top_k = int(cfg.get("top_k", 6))
        fetch_k = int(cfg.get("rerank", {}).get("fetch_k", top_k * 3))

        all_hits: List[RetrievedChunk] = []

        if include_corpus:
            all_hits.extend(
                self._pipeline.retrieve(CORPUS_NS, query, agent_name=agent_name, top_k=fetch_k)
            )

        all_hits.extend(
            self._pipeline.retrieve(namespace, query, agent_name=agent_name, top_k=fetch_k)
        )

        # Deduplicate by chunk text prefix
        seen = set()
        unique: List[RetrievedChunk] = []
        for h in sorted(all_hits, key=lambda x: x.score, reverse=True):
            key = h.text[:120]
            if key in seen:
                continue
            seen.add(key)
            unique.append(h)

        if bool(self._cfg.get("rerank", {}).get("enabled", True)):
            unique = rerank_chunks(query, unique, top_k=top_k)
        else:
            unique = unique[:top_k]

        self._log_tool(
            "retrieve",
            f"ns={namespace} q={query[:50]} → {len(unique)} chunks after rerank",
        )
        return unique

    def tool_format_context(self, hits: List[RetrievedChunk]) -> str:
        return self._pipeline.format_context(hits)

    def corpus_chunk_count(self) -> int:
        if not self.enabled:
            return 0
        store = self._pipeline._store(CORPUS_NS)
        return store.chunk_count

    def tool_research_grounding(
        self,
        chapter_ns: str,
        query: str,
        *,
        topic: str,
        genre: str,
        agent_name: str = "researcher",
    ) -> tuple[str, List[RetrievedChunk]]:
        """
        Full PDF RAG flow for one research query:
        1. Ingest web results for query
        2. Retrieve from chapter namespace + reference corpus
        3. Rerank
        4. Return formatted context
        """
        if not self.enabled:
            return "", []

        self.tool_web_search_and_ingest(chapter_ns, query, topic=topic)
        hits = self.tool_retrieve(chapter_ns, query, agent_name=agent_name, include_corpus=True)
        context = self.tool_format_context(hits)

        if _nonfiction_strict(genre) and not hits:
            context = (
                "NO GROUNDED SOURCES RETRIEVED. You MUST NOT invent facts. "
                "Return ABSTAIN for all factual claims."
            )

        return context, hits

    def _log_tool(self, tool_name: str, summary: str) -> None:
        logger.debug("RAG tool [{}] {}", tool_name, summary)
        obs_store.add_memory_io(
            self.run_id,
            MemoryIOLog(
                run_id=self.run_id,
                agent_name="rag_tools",
                operation="tool_call",
                key=tool_name,
                value_summary=summary,
            ),
        )


def _nonfiction_strict(genre: str) -> bool:
    g = (genre or "").lower().replace("-", "_")
    return g in ("non_fiction", "nonfiction", "guide", "technical")


def get_rag_tools(run_id: str) -> RAGTools:
    return RAGTools(run_id)
