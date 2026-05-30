"""Tests for RAG chunking, store, and pipeline."""

from services.rag.chunker import chunk_text
from services.rag.store import HybridVectorStore


def test_chunk_text_overlap():
    text = " ".join(f"word{i}" for i in range(200))
    chunks = chunk_text(text, chunk_size=50, overlap=10)
    assert len(chunks) >= 2
    assert all(len(c.split()) <= 50 for c in chunks)


def test_hybrid_store_ingest_and_retrieve(tmp_path, monkeypatch):
    monkeypatch.setenv("VECTOR_STORE_PATH", str(tmp_path / "vs"))
    from core.config import get_settings
    from services.rag import config as rag_config_mod

    get_settings.cache_clear()
    rag_config_mod.get_rag_config.cache_clear()

    original = rag_config_mod.get_rag_config()

    def _cfg():
        c = dict(original)
        emb = dict(c.get("embedding", {}))
        emb["use_sentence_transformers"] = False
        c["embedding"] = emb
        return c

    monkeypatch.setattr(rag_config_mod, "get_rag_config", _cfg)

    store = HybridVectorStore("test-run", "ch_01")
    n = store.ingest_documents([
        {
            "content": "Quantum computing uses qubits for parallel computation. "
            "IBM and Google lead research in superconducting qubits.",
            "source": "test",
            "title": "QC intro",
        },
        {
            "content": "Elena met Marcus at a café. Their troubled past resurfaced "
            "when old memories returned during conversation.",
            "source": "fiction",
            "title": "Scene",
        },
    ])
    assert n >= 2

    hits = store.retrieve("qubits superconducting research", top_k=3)
    assert hits
    assert hits[0].score > 0
    assert "qubit" in hits[0].text.lower() or "quantum" in hits[0].text.lower()

    store.persist()
    loaded = HybridVectorStore.load("test-run", "ch_01")
    assert len(loaded.retrieve("café Elena Marcus", top_k=2)) >= 1
