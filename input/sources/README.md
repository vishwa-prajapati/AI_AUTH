# Reference sources for RAG (assessment PDF)

Place PDF, TXT, or MD files here **per run**:

```
input/sources/{run_id}/your_reference.pdf
```

Or upload via:

- UI → **RAG** tab → upload files
- API → `POST /rag/{run_id}/sources/upload` then `POST /rag/{run_id}/sources/ingest`

At book generation start, the orchestrator ingests these into the **corpus** vector namespace.
Researcher and Writer retrieve from **corpus + chapter namespace** with hybrid BM25 + dense + rerank.
