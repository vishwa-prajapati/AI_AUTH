"""Unit tests for Groq client helpers."""

from __future__ import annotations

from llm_client import (
    _cap_completion_tokens,
    _fallback_model,
    _parse_retry_after_seconds,
)
from core.config import get_settings


def test_parse_retry_after_minutes() -> None:
    msg = "Rate limit. Please try again in 59m25.728s."
    assert abs(_parse_retry_after_seconds(msg) - 3565.728) < 0.01


def test_parse_retry_after_seconds_only() -> None:
    assert _parse_retry_after_seconds("try again in 12.5s") == 12.5


def test_fallback_chain() -> None:
    s = get_settings()
    fb = _fallback_model(s.groq_large_model)
    assert fb == s.groq_small_model


def test_completion_tokens_are_capped_to_budget() -> None:
    capped = _cap_completion_tokens(
        agent_name="writer",
        system_prompt="system " * 1000,
        user_prompt="user " * 4000,
        requested_max_tokens=12000,
    )
    assert capped < 12000
    assert capped >= 512
