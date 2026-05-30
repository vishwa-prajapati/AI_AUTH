"""Unit tests for settings and pipeline config."""

from __future__ import annotations

from core.config import get_settings


def test_settings_singleton() -> None:
    a = get_settings()
    b = get_settings()
    assert a is b


def test_agent_model_routing() -> None:
    s = get_settings()
    assert s.get_model_for_agent("researcher") == s.groq_small_model
    assert s.get_model_for_agent("writer") == s.groq_large_model


def test_pipeline_yaml_loaded() -> None:
    s = get_settings()
    assert s.pipeline_int("generation", "max_research_queries_per_chapter", default=0) >= 1
    assert s.pipeline_str("book_output", "isbn_placeholder", default="")
