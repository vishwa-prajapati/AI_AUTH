"""
Domain exceptions for AIuthor.

All application errors inherit from AIuthorError for consistent handling
at API, CLI, and orchestrator boundaries.
"""

from __future__ import annotations

from typing import Optional


class AIuthorError(Exception):
    """Base exception for recoverable and fatal pipeline errors."""

    def __init__(self, message: str, *, run_id: Optional[str] = None) -> None:
        super().__init__(message)
        self.run_id = run_id


class ConfigurationError(AIuthorError):
    """Missing or invalid environment / YAML configuration."""


class PromptLoadError(AIuthorError):
    """Failed to load or format agent instructions from prompts store."""


class RateLimitBudgetExceeded(AIuthorError):
    """LLM provider rate limit requires wait beyond configured maximum."""


class PipelineError(AIuthorError):
    """Orchestrator pipeline step failed after retries."""
