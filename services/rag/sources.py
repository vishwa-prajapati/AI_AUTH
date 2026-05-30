"""Resolve and load reference source directories per run (PDF assessment)."""

from __future__ import annotations

from pathlib import Path

from loguru import logger

from core.config import get_settings
from services.rag.config import get_rag_config
from services.rag.tools import RAGTools


def sources_dir_for_run(run_id: str) -> Path:
    """Primary upload location for reference PDFs/docs."""
    return get_settings().project_root / "input" / "sources" / run_id


def alternate_sources_dir(run_id: str) -> Path:
    return get_settings().output_dir / "books" / run_id / "sources"


def bootstrap_run_sources(run_id: str) -> int:
    """
    Ingest reference documents at pipeline start (PDF: grounded facts via retrieval).
    Checks input/sources/{run_id}/ and output/books/{run_id}/sources/.
    """
    rag = RAGTools(run_id)
    if not rag.enabled:
        return 0

    total = 0
    for directory in (sources_dir_for_run(run_id), alternate_sources_dir(run_id)):
        if directory.exists():
            n = rag.tool_ingest_reference_sources(directory)
            total += n
            if n:
                logger.info(
                    "RAG reference corpus | run={} | dir={} | {} chunks",
                    run_id, directory, n,
                )
    return total
