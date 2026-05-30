"""
Pipeline checkpointing — resume long book runs after rate limits or crashes.
"""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Optional

from loguru import logger
from pydantic import BaseModel, Field

from core.config import get_settings
from models import (
    UserBrief, BookOutline, ResearchResult, ChapterDraft,
)


class PipelineCheckpoint(BaseModel):
    run_id: str
    brief: UserBrief
    outline: BookOutline
    all_research: dict[str, list[ResearchResult]] = Field(default_factory=dict)
    chapters: list[ChapterDraft] = Field(default_factory=list)
    next_chapter_index: int = 0
    research_complete: bool = False
    saved_at: datetime = Field(default_factory=datetime.utcnow)


def checkpoint_dir(run_id: str) -> Path:
    path = get_settings().output_dir / "checkpoints" / run_id
    path.mkdir(parents=True, exist_ok=True)
    return path


def checkpoint_path(run_id: str) -> Path:
    return checkpoint_dir(run_id) / "checkpoint.json"


def save_checkpoint(cp: PipelineCheckpoint) -> None:
    if not get_settings().checkpoint_enabled:
        return
    cp.saved_at = datetime.utcnow()
    path = checkpoint_path(cp.run_id)
    path.write_text(cp.model_dump_json(indent=2), encoding="utf-8")
    logger.debug(f"Checkpoint saved → {path}")


def load_checkpoint(run_id: str) -> Optional[PipelineCheckpoint]:
    path = checkpoint_path(run_id)
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return PipelineCheckpoint.model_validate(data)
    except Exception as e:
        logger.warning(f"Could not load checkpoint {path}: {e}")
        return None


def clear_checkpoint(run_id: str) -> None:
    path = checkpoint_path(run_id)
    if path.exists():
        path.unlink()
