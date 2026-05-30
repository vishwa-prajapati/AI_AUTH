"""Unit tests for YAML test case loader."""

from __future__ import annotations

from services.test_cases import TestCaseLoader
from models import Tonality


def test_load_test_a() -> None:
    brief = TestCaseLoader.to_brief("test_a")
    assert brief.num_chapters == 10
    assert brief.tonality == Tonality.CONVERSATIONAL


def test_load_test_b() -> None:
    brief = TestCaseLoader.to_brief("test_b")
    assert brief.num_chapters == 5
    assert "Elena" in str(brief.characters)
