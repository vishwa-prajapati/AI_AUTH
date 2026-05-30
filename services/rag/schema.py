"""One-time per-run RAG vector store schema migration."""

from __future__ import annotations

import shutil
from pathlib import Path

from loguru import logger

from core.config import get_settings

RAG_SCHEMA_VERSION = "2"
_migrated_runs: set[str] = set()


def ensure_run_rag_schema(run_id: str) -> None:
    """
    Migrate/wipe chroma data for a run once per process.
    Avoids per-namespace 'legacy -> 2' wipe spam on every chapter.
    """
    if run_id in _migrated_runs:
        return

    root = Path(get_settings().vector_store_path) / "chroma" / run_id
    marker = root / ".rag_schema_v"
    current = ""
    if marker.exists():
        try:
            current = marker.read_text(encoding="utf-8").strip()
        except Exception:
            current = ""

    if current != RAG_SCHEMA_VERSION:
        if root.exists():
            logger.info(
                "RAG vector store schema {} -> {} for run {} (one-time wipe)",
                current or "legacy",
                RAG_SCHEMA_VERSION,
                run_id[:8],
            )
            shutil.rmtree(root, ignore_errors=True)
        root.mkdir(parents=True, exist_ok=True)
        marker.write_text(RAG_SCHEMA_VERSION, encoding="utf-8")

    _migrated_runs.add(run_id)
