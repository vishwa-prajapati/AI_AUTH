"""Unit tests for YAML prompt loader."""

from __future__ import annotations

import pytest

from core.exceptions import PromptLoadError
from prompts.loader import (
    get_system_prompt,
    format_system_prompt,
    get_ai_tell_blacklist,
    get_tonality_spec,
    list_agent_names,
)
from models import Tonality


@pytest.mark.parametrize("agent", ["planner", "writer", "editor", "evaluator"])
def test_all_core_agents_have_instructions(agent: str) -> None:
    prompt = get_system_prompt(agent)
    assert len(prompt) > 50
    assert "AIuthor" in prompt or "agent" in prompt.lower()


def test_editor_prompt_formats_word_target() -> None:
    formatted = format_system_prompt("editor", word_target=2500)
    assert "2500" in formatted
    assert "{{" not in formatted or "edited_chapter" in formatted


def test_editor_format_missing_placeholder_raises() -> None:
    with pytest.raises(PromptLoadError):
        format_system_prompt("editor")  # missing word_target


def test_ai_tell_blacklist_non_empty() -> None:
    assert len(get_ai_tell_blacklist()) >= 10


def test_tonality_spec_includes_voice() -> None:
    spec = get_tonality_spec(Tonality.CONVERSATIONAL)
    assert "CONVERSATIONAL" in spec
    assert "Voice" in spec or "voice" in spec.lower()


def test_list_agents_matches_instructions() -> None:
    names = list_agent_names()
    assert "planner" in names
    assert "humanizer" in names
