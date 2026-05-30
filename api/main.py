"""
AIuthor REST API — production entry for integrations and UI backend.

Run: uvicorn api.main:app --host 0.0.0.0 --port 8000
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import BackgroundTasks, FastAPI, File, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from core.config import get_settings
from core.exceptions import AIuthorError, RateLimitBudgetExceeded
from core.logging import setup_logging, get_logger
from models import Genre, Tonality, UserBrief
from orchestrator import Orchestrator, get_run_status
from services.book_config import get_book_config
from services.rag.sources import bootstrap_run_sources, sources_dir_for_run
from services.rag.tools import get_rag_tools
from services.test_cases import TestCaseLoader, load_user_brief

log = get_logger("api")

settings = get_settings()
setup_logging(log_level=settings.log_level, log_dir=settings.logs_dir)

app = FastAPI(
    title="AIuthor API",
    description="Agentic book generation pipeline with observability",
    version="1.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


_bc = get_book_config()


class BookRequest(BaseModel):
    """Request body for live book generation (overrides book_generation.yaml defaults)."""

    topic: str
    reader_profile: str
    genre: str = "non_fiction"
    tonality: str = "conversational"
    num_chapters: int = Field(
        default=_bc.default_chapters,
        ge=_bc.min_chapters,
        le=_bc.max_chapters,
    )
    words_per_chapter: int = Field(
        default=_bc.default_words_per_chapter,
        ge=_bc.min_words_per_chapter,
        le=_bc.max_words_per_chapter,
    )
    author_name: str = "AIuthor"
    book_title: Optional[str] = None
    subtitle: Optional[str] = None
    special_instructions: Optional[str] = None
    characters: List[str] = Field(
        default_factory=list,
        description="Named characters (fiction/novella); max from book_generation.yaml",
    )


class RunResponse(BaseModel):
    run_id: str
    status: str
    message: str


def _brief_from_request(req: BookRequest) -> UserBrief:
    return load_user_brief(req.model_dump())


@app.get("/health")
def health() -> Dict[str, str]:
    """Liveness probe."""
    return {"status": "ok", "service": "aiuthor"}


@app.get("/config/book-generation")
def book_generation_config() -> Dict[str, Any]:
    """
    User-editable limits and defaults (config/book_generation.yaml).
    Use for live demos; assessment PDF samples are under /test-cases.
    """
    return get_book_config().to_api_schema()


@app.get("/test-cases")
def list_test_cases() -> Dict[str, Any]:
    """List predefined assessment test cases (PDF rubric samples)."""
    return {
        "cases": TestCaseLoader.list_cases(),
        "test_c_tonalities": [t.value for t in TestCaseLoader.test_c_tonalities()],
        "assessment_note": get_book_config().assessment_note,
    }


@app.get("/runs/{run_id}")
def run_status(run_id: str) -> Dict[str, Any]:
    """Poll pipeline status for a run."""
    status = get_run_status(run_id)
    if status is None:
        raise HTTPException(404, f"Run not found: {run_id}")
    return status.model_dump()


@app.post("/books/generate", response_model=RunResponse)
async def generate_book(req: BookRequest, background_tasks: BackgroundTasks) -> RunResponse:
    """
    Start asynchronous book generation.
    Poll GET /runs/{run_id} until status is completed or failed.
    """
    brief = _brief_from_request(req)
    orch = Orchestrator()

    def _run() -> None:
        try:
            log.info("API book generation started | run_id={}", brief.run_id)
            orch.generate_book(brief)
            log.info("API book generation finished | run_id={}", brief.run_id)
        except RateLimitBudgetExceeded as exc:
            log.error("Rate limited | run_id={} | {}", brief.run_id, exc)
        except AIuthorError as exc:
            log.error("Pipeline error | run_id={} | {}", brief.run_id, exc)
        except Exception as exc:
            log.exception("Unexpected failure | run_id={} | {}", brief.run_id, exc)

    background_tasks.add_task(_run)
    return RunResponse(
        run_id=brief.run_id,
        status="running",
        message="Generation started. Poll /runs/{run_id} for progress.",
    )


@app.post("/books/test/{case_id}", response_model=RunResponse)
async def generate_test_case(case_id: str, background_tasks: BackgroundTasks) -> RunResponse:
    """Run assessment test A or B by id (test_a, test_b)."""
    key = case_id if case_id.startswith("test_") else f"test_{case_id.lower()}"
    try:
        brief = TestCaseLoader.to_brief(key)
    except Exception as exc:
        raise HTTPException(400, str(exc)) from exc
    req = BookRequest(**brief.model_dump(exclude={"run_id", "created_at", "characters"}, mode="json"))
    return await generate_book(req, background_tasks)


@app.post("/rag/{run_id}/sources/upload")
async def upload_rag_sources(
    run_id: str,
    files: list[UploadFile] = File(...),
) -> Dict[str, Any]:
    """
    Upload reference PDFs/TXT for RAG corpus (assessment: grounded non-fiction).
    Ingest with POST /rag/{run_id}/sources/ingest or at book generation start.
    """
    dest = sources_dir_for_run(run_id)
    dest.mkdir(parents=True, exist_ok=True)
    saved = []
    for uf in files:
        name = uf.filename or "source.txt"
        if not name.lower().endswith((".pdf", ".txt", ".md")):
            continue
        path = dest / name
        path.write_bytes(await uf.read())
        saved.append(name)
    return {"run_id": run_id, "saved": saved, "directory": str(dest)}


@app.post("/rag/{run_id}/sources/ingest")
def ingest_rag_sources(run_id: str) -> Dict[str, Any]:
    """Chunk, embed, and index uploaded reference files into Chroma corpus namespace."""
    n = bootstrap_run_sources(run_id)
    return {"run_id": run_id, "chunks_ingested": n}


@app.get("/rag/{run_id}/sources/status")
def rag_sources_status(run_id: str) -> Dict[str, Any]:
    dest = sources_dir_for_run(run_id)
    files = [f.name for f in dest.glob("*") if f.is_file()] if dest.exists() else []
    rag = get_rag_tools(run_id)
    return {
        "run_id": run_id,
        "source_files": files,
        "corpus_chunks": rag.corpus_chunk_count(),
        "rag_enabled": rag.enabled,
    }


@app.get("/books/{run_id}/download/{fmt}")
def download_artifact(run_id: str, fmt: str) -> FileResponse:
    """Download pdf, docx, or txt for a completed run."""
    run_dir = settings.output_dir / "books" / run_id
    if not run_dir.exists():
        raise HTTPException(404, "Run output not found")
    ext = fmt.lower().lstrip(".")
    files = list(run_dir.glob(f"*.{ext}"))
    if not files:
        raise HTTPException(404, f"No .{ext} file for run {run_id}")
    path = max(files, key=lambda p: p.stat().st_mtime)
    media = {
        "pdf": "application/pdf",
        "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        "txt": "text/plain",
    }
    return FileResponse(path, media_type=media.get(ext, "application/octet-stream"), filename=path.name)
