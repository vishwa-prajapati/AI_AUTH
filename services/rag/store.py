"""ChromaDB + BM25 hybrid vector store per run/chapter namespace."""

from __future__ import annotations

import shutil
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

import numpy as np
from loguru import logger

from core.config import get_settings
from services.rag.chunker import chunk_text
from services.rag.config import get_rag_config
from services.rag.embedder import (
    FIXED_DIM,
    chroma_embedding_mode,
    embed_for_chroma,
    embed_query_tfidf,
    embed_texts,
    transform_texts,
)

try:
    import chromadb
    from chromadb.config import Settings as ChromaSettings
    _HAS_CHROMA = True
except ImportError:
    chromadb = None  # type: ignore
    _HAS_CHROMA = False

try:
    from rank_bm25 import BM25Okapi
    _HAS_BM25 = True
except ImportError:
    _HAS_BM25 = False


@dataclass
class RetrievedChunk:
    chunk_id: str
    text: str
    score: float
    dense_score: float
    bm25_score: float
    metadata: Dict[str, Any] = field(default_factory=dict)


class HybridVectorStore:
    """ChromaDB persistent collection with optional BM25 reranking."""

    COLLECTION = "chunks"
    # Bump when Chroma embedding strategy changes (wipes old vectorstore folders)
    RAG_SCHEMA_VERSION = "2"

    def __init__(self, run_id: str, namespace: str) -> None:
        self.run_id = run_id
        self.namespace = namespace
        self._records: List[Dict[str, Any]] = []
        self._bm25: Optional[Any] = None
        self._tfidf_vectorizer = None
        self._corpus_embeddings: Optional[np.ndarray] = None
        self._use_hash = False
        self._chroma_mode = chroma_embedding_mode()
        self._client = None
        self._collection = None
        self._base = Path(get_settings().vector_store_path) / "chroma" / run_id / namespace
        self._meta_path = self._base / "chunks_meta.json"
        self._base.mkdir(parents=True, exist_ok=True)
        self._init_chroma()
        if not self._records and self._meta_path.exists():
            self._load_meta()

    def _wipe_chroma_disk(self) -> None:
        """Full delete of persisted Chroma state for this namespace."""
        from services.rag.pipeline import clear_store_cache

        clear_store_cache(self.run_id)
        self._client = None
        self._collection = None
        if self._base.exists():
            shutil.rmtree(self._base, ignore_errors=True)
        self._base.mkdir(parents=True, exist_ok=True)
        self._init_chroma()

    def _init_chroma(self) -> None:
        # Check if chromadb backend is explicitly disabled in rag.yaml
        backend = get_rag_config().get("vector_store", {}).get("backend", "chromadb")
        if backend != "chromadb":
            logger.debug("RAG backend='{}'; skipping chromadb init, using BM25-only.", backend)
            return
        if not _HAS_CHROMA:
            logger.warning("chromadb not installed; RAG using in-memory BM25 only")
            return
        self._client = chromadb.PersistentClient(
            path=str(self._base),
            settings=ChromaSettings(anonymized_telemetry=False),
        )
        self._collection = self._client.get_or_create_collection(
            name=self.COLLECTION,
            metadata={
                "hnsw:space": "cosine",
                "embedding_dim": str(FIXED_DIM),
                "chroma_mode": "hash",
                "rag_schema": self.RAG_SCHEMA_VERSION,
            },
        )
        if self._collection.count() > 0:
            try:
                probe = embed_for_chroma(["schema dimension probe"])[0]
                self._collection.query(
                    query_embeddings=[probe.tolist()],
                    n_results=min(1, self._collection.count()),
                )
            except Exception as exc:
                logger.warning(
                    "Chroma probe failed ({}); wiping ns={}", exc, self.namespace
                )
                self._wipe_chroma_disk()
                return
            data = self._collection.get(include=["documents", "metadatas"])
            for i, doc_id in enumerate(data["ids"]):
                self._records.append({
                    "chunk_id": doc_id,
                    "text": data["documents"][i],
                    "source": (data["metadatas"][i] or {}).get("source", ""),
                    "title": (data["metadatas"][i] or {}).get("title", ""),
                    "url": (data["metadatas"][i] or {}).get("url", ""),
                })
            self._rebuild_bm25()

    def ingest_documents(self, documents: List[Dict[str, str]]) -> int:
        cfg = get_rag_config().get("chunking", {})
        size = int(cfg.get("chunk_size", 512))
        overlap = int(cfg.get("chunk_overlap", 64))
        new_chunks: List[Dict[str, Any]] = []

        for doc in documents:
            content = (doc.get("content") or "").strip()
            if not content:
                continue
            for piece in chunk_text(content, chunk_size=size, overlap=overlap):
                new_chunks.append({
                    "chunk_id": str(uuid.uuid4())[:12],
                    "text": piece,
                    "source": doc.get("source", "unknown"),
                    "title": doc.get("title", ""),
                    "url": doc.get("url", ""),
                })

        if not new_chunks:
            return 0

        texts = [c["text"] for c in new_chunks]
        holder: Dict[str, Any] = {}
        embeddings = embed_for_chroma(texts, holder)
        if holder.get("chroma_mode"):
            self._chroma_mode = holder["chroma_mode"]

        if self._collection is not None:
            if embeddings.shape[1] != FIXED_DIM:
                embeddings = embed_for_chroma(texts)
            pending = (
                [c["chunk_id"] for c in new_chunks],
                texts,
                embeddings,
                [
                    {"source": c["source"], "title": c["title"], "url": c["url"]}
                    for c in new_chunks
                ],
            )
            self._records.extend(new_chunks)
            self._chroma_add(*pending)
        else:
            self._rebuild_bm25()
        self._rebuild_embeddings()
        logger.debug("Chroma ingest | ns={} | +{} chunks | total={}", self.namespace, len(new_chunks), len(self._records))
        return len(new_chunks)

    def _chroma_add(
        self,
        ids: List[str],
        texts: List[str],
        embeddings: np.ndarray,
        metadatas: List[Dict[str, Any]],
        *,
        _allow_retry: bool = True,
    ) -> None:
        if self._collection is None:
            return
        embeddings = np.asarray(embeddings, dtype=np.float32)
        if embeddings.ndim == 1:
            embeddings = embeddings.reshape(1, -1)
        if embeddings.shape[1] != FIXED_DIM:
            embeddings = embed_for_chroma(texts)

        def _do_add() -> None:
            self._collection.add(
                ids=ids,
                documents=texts,
                embeddings=embeddings.tolist(),
                metadatas=metadatas,
            )

        try:
            _do_add()
        except Exception as exc:
            err = str(exc).lower()
            if not _allow_retry or (
                "dimension" not in err and "embedding" not in err
            ):
                raise
            logger.warning(
                "Chroma dimension mismatch ({}); wiping disk for ns={}",
                exc,
                self.namespace,
            )
            saved = list(self._records)
            self._wipe_chroma_disk()
            self._records = saved
            if self._records:
                all_texts = [r["text"] for r in self._records]
                all_emb = embed_for_chroma(all_texts)
                self._collection.add(
                    ids=[r["chunk_id"] for r in self._records],
                    documents=all_texts,
                    embeddings=all_emb.tolist(),
                    metadatas=[
                        {
                            "source": r.get("source", ""),
                            "title": r.get("title", ""),
                            "url": r.get("url", ""),
                        }
                        for r in self._records
                    ],
                )
            else:
                _do_add()

    def _reindex_chroma(self) -> None:
        """Re-embed all records into Chroma after dimension/mode change."""
        if self._collection is None or not self._records:
            return
        texts = [r["text"] for r in self._records]
        embeddings = embed_for_chroma(texts)
        self._chroma_add(
            ids=[r["chunk_id"] for r in self._records],
            texts=texts,
            embeddings=embeddings,
            metadatas=[
                {
                    "source": r.get("source", ""),
                    "title": r.get("title", ""),
                    "url": r.get("url", ""),
                }
                for r in self._records
            ],
            _allow_retry=False,
        )

    def _rebuild_embeddings(self) -> None:
        """Rebuild dense vectors for all records (after load from JSON)."""
        if not self._records:
            self._corpus_embeddings = None
            return
        texts = [r["text"] for r in self._records]
        holder: Dict[str, Any] = {}
        embed_texts(texts, holder)
        if "vectorizer" in holder:
            self._tfidf_vectorizer = holder["vectorizer"]
            self._use_hash = False
            self._corpus_embeddings = transform_texts(texts, self._tfidf_vectorizer)
        else:
            self._use_hash = True
            self._corpus_embeddings = embed_texts(texts)

    def _rebuild_bm25(self) -> None:
        if not _HAS_BM25 or not self._records:
            self._bm25 = None
            return
        tokenized = [r["text"].lower().split() for r in self._records]
        self._bm25 = BM25Okapi(tokenized)

    def retrieve(self, query: str, top_k: Optional[int] = None) -> List[RetrievedChunk]:
        if not self._records:
            return []

        cfg = get_rag_config().get("retrieval", {})
        k = top_k or int(cfg.get("top_k", 6))
        alpha = float(cfg.get("hybrid_alpha", 0.65))
        min_score = float(cfg.get("min_score", 0.05))
        k = min(k, len(self._records))

        dense_scores = np.zeros(len(self._records), dtype=np.float32)
        id_to_idx = {r["chunk_id"]: i for i, r in enumerate(self._records)}

        if self._collection is not None and self._collection.count() > 0:
            q_emb = self._query_embedding(query)
            if q_emb is not None:
                try:
                    results = self._collection.query(
                        query_embeddings=[q_emb.tolist()],
                        n_results=min(k * 2, len(self._records)),
                        include=["documents", "distances"],
                    )
                    for rank, doc_id in enumerate(results["ids"][0]):
                        idx = id_to_idx.get(doc_id)
                        if idx is not None:
                            dist = results["distances"][0][rank]
                            dense_scores[idx] = max(0.0, 1.0 - float(dist))
                except Exception as exc:
                    logger.warning("Chroma query failed: {}", exc)

        if np.max(dense_scores) == 0 and self._corpus_embeddings is not None:
            q_vec = self._query_embedding(query)
            if q_vec is not None and self._corpus_embeddings.shape[0] == len(self._records):
                sims = self._corpus_embeddings @ q_vec
                dense_scores = sims.astype(np.float32)

        bm25_scores = np.zeros(len(self._records), dtype=np.float32)
        if self._bm25 is not None:
            raw = self._bm25.get_scores(query.lower().split())
            mx = float(np.max(raw)) if len(raw) else 1.0
            if mx > 0:
                bm25_scores = raw / mx
        else:
            q_terms = set(query.lower().split())
            for i, rec in enumerate(self._records):
                terms = set(rec["text"].lower().split())
                overlap = len(q_terms & terms)
                if overlap:
                    bm25_scores[i] = overlap / max(len(q_terms), 1)

        if np.max(dense_scores) > 0:
            dense_scores = dense_scores / np.max(dense_scores)
        if np.max(bm25_scores) > 0:
            bm25_scores = bm25_scores / np.max(bm25_scores)

        combined = alpha * dense_scores + (1.0 - alpha) * bm25_scores
        top_indices = np.argsort(combined)[::-1][:k]

        results: List[RetrievedChunk] = []
        for idx in top_indices:
            score = float(combined[idx])
            if score < min_score:
                continue
            c = self._records[int(idx)]
            results.append(RetrievedChunk(
                chunk_id=c["chunk_id"],
                text=c["text"],
                score=score,
                dense_score=float(dense_scores[int(idx)]),
                bm25_score=float(bm25_scores[int(idx)]),
                metadata={
                    "source": c.get("source", ""),
                    "title": c.get("title", ""),
                    "url": c.get("url", ""),
                },
            ))

        if not results and len(top_indices) > 0:
            idx = int(top_indices[0])
            c = self._records[idx]
            results.append(RetrievedChunk(
                chunk_id=c["chunk_id"],
                text=c["text"],
                score=float(combined[idx]),
                dense_score=float(dense_scores[idx]),
                bm25_score=float(bm25_scores[idx]),
                metadata={
                    "source": c.get("source", ""),
                    "title": c.get("title", ""),
                    "url": c.get("url", ""),
                },
            ))
        return results

    def _query_embedding(self, query: str) -> Optional[np.ndarray]:
        if self._collection is not None:
            vecs = embed_for_chroma([query])
            return vecs[0] if len(vecs) else None
        if self._tfidf_vectorizer is not None:
            return embed_query_tfidf(query, self._tfidf_vectorizer)
        if self._use_hash:
            return embed_for_chroma([query])[0]
        vecs = embed_texts([query])
        return vecs[0] if len(vecs) else None

    def persist(self) -> None:
        """Persist chunk metadata for reload without Chroma."""
        import json
        self._meta_path.write_text(
            json.dumps(self._records, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )

    def _load_meta(self) -> None:
        import json
        self._records = json.loads(self._meta_path.read_text(encoding="utf-8"))
        self._rebuild_bm25()
        self._rebuild_embeddings()

    @classmethod
    def load(cls, run_id: str, namespace: str) -> "HybridVectorStore":
        return cls(run_id, namespace)

    @property
    def chunk_count(self) -> int:
        return len(self._records)
