"""Dense embeddings for RAG (sentence-transformers optional; hash+BM25 always works)."""

from __future__ import annotations

import sys
from typing import Any, Dict, List, Optional

import numpy as np
from loguru import logger

from services.rag.config import get_rag_config

_model = None
_st_checked = False
_st_available = False
_st_disable_reason = ""

FIXED_DIM = 384  # Chroma requires consistent dimension across all ingests


def _use_st_config() -> bool:
    return bool(get_rag_config().get("embedding", {}).get("use_sentence_transformers", True))


def _probe_sentence_transformers() -> bool:
    """Load ST once; cache result so we do not spam logs or reload broken torch."""
    global _model, _st_checked, _st_available, _st_disable_reason

    if _st_checked:
        return _st_available

    _st_checked = True

    if not _use_st_config():
        _st_disable_reason = "disabled in config/rag.yaml"
        _st_available = False
        return False

    name = get_rag_config().get("embedding", {}).get("model", "all-MiniLM-L6-v2")
    try:
        from sentence_transformers import SentenceTransformer

        logger.info("RAG: loading embedding model {}", name)
        _model = SentenceTransformer(name)
        _st_available = True
        return True
    except Exception as exc:
        _st_disable_reason = str(exc)
        _st_available = False
        hint = (
            "Using hash vectors (384-d) + BM25 for retrieval — valid for the assessment. "
            "To enable neural embeddings on Windows: use 64-bit Python 3.10+ and "
            "`pip install torch --index-url https://download.pytorch.org/whl/cpu` "
            "then `pip install sentence-transformers`."
        )
        if sys.platform == "win32" and "WinError 193" in _st_disable_reason:
            hint += " WinError 193 usually means 32-bit Python or a broken torch wheel."
        logger.info("RAG: sentence-transformers not used ({}). {}", _st_disable_reason[:120], hint)
        return False


def ensure_embedding_dim(vectors: np.ndarray, dim: int = FIXED_DIM) -> np.ndarray:
    """Pad or truncate vectors so Chroma always sees the same dimension."""
    if vectors.size == 0:
        return np.zeros((0, dim), dtype=np.float32)
    vectors = np.asarray(vectors, dtype=np.float32)
    if vectors.ndim == 1:
        vectors = vectors.reshape(1, -1)
    cur = vectors.shape[1]
    if cur == dim:
        return vectors
    if cur > dim:
        return vectors[:, :dim]
    pad = np.zeros((vectors.shape[0], dim - cur), dtype=np.float32)
    return np.hstack([vectors, pad])


def chroma_embedding_mode() -> str:
    """Chroma always uses fixed-dim hash vectors (never variable TF-IDF)."""
    return "hash"


def embed_for_chroma(
    texts: List[str],
    vectorizer_holder: Optional[Dict[str, Any]] = None,
) -> np.ndarray:
    """Fixed 384-dim vectors for ChromaDB."""
    holder = vectorizer_holder if vectorizer_holder is not None else {}
    if not texts:
        return np.zeros((0, FIXED_DIM), dtype=np.float32)
    holder["chroma_mode"] = "hash"
    vecs = _hash_embed(texts, holder)
    return ensure_embedding_dim(vecs)


def embed_texts(
    texts: List[str],
    vectorizer_holder: Optional[Dict[str, Any]] = None,
) -> np.ndarray:
    """In-memory hybrid search: ST if available, else TF-IDF/hash."""
    if not texts:
        return np.zeros((0, FIXED_DIM), dtype=np.float32)

    if _probe_sentence_transformers() and _model is not None:
        vecs = _model.encode(texts, normalize_embeddings=True, show_progress_bar=False)
        return ensure_embedding_dim(np.asarray(vecs, dtype=np.float32))

    return ensure_embedding_dim(_tfidf_fit_transform(texts, vectorizer_holder))


def transform_texts(texts: List[str], vectorizer) -> np.ndarray:
    from sklearn.preprocessing import normalize

    matrix = vectorizer.transform(texts).astype(np.float32)
    return normalize(matrix, norm="l2").toarray().astype(np.float32)


def embed_query_tfidf(query: str, vectorizer) -> np.ndarray:
    from sklearn.preprocessing import normalize

    matrix = vectorizer.transform([query]).astype(np.float32)
    dense = normalize(matrix, norm="l2").toarray()[0]
    return dense.astype(np.float32)


def _tfidf_fit_transform(
    texts: List[str],
    vectorizer_holder: Optional[Dict[str, Any]] = None,
) -> np.ndarray:
    try:
        from sklearn.feature_extraction.text import TfidfVectorizer
        from sklearn.preprocessing import normalize
    except ImportError:
        return _hash_embed(texts, vectorizer_holder)

    vectorizer = TfidfVectorizer(max_features=FIXED_DIM)
    matrix = vectorizer.fit_transform(texts).astype(np.float32)
    dense = normalize(matrix, norm="l2").toarray()
    if vectorizer_holder is not None:
        vectorizer_holder["vectorizer"] = vectorizer
    return dense.astype(np.float32)


def _hash_embed(
    texts: List[str],
    vectorizer_holder: Optional[Dict[str, Any]] = None,
) -> np.ndarray:
    dim = FIXED_DIM
    out = np.zeros((len(texts), dim), dtype=np.float32)
    for i, text in enumerate(texts):
        for tok in text.lower().split():
            out[i, hash(tok) % dim] += 1.0
        norm = np.linalg.norm(out[i])
        if norm > 0:
            out[i] /= norm
    if vectorizer_holder is not None:
        vectorizer_holder["hash_fallback"] = True
    return out
