"""Tests for user book_generation.yaml loader."""

from __future__ import annotations

import pytest

from core.exceptions import ConfigurationError
from services.book_config import get_book_config
from services.test_cases import load_user_brief
from models import Genre


def test_limits_loaded() -> None:
    cfg = get_book_config()
    assert cfg.max_chapters >= cfg.min_chapters
    assert cfg.default_chapters >= cfg.min_chapters


def test_clamp_chapters() -> None:
    cfg = get_book_config()
    assert cfg.clamp_chapters(999) == cfg.max_chapters


def test_fiction_requires_characters() -> None:
    cfg = get_book_config()
    with pytest.raises(ConfigurationError):
        load_user_brief({
            "topic": "A novella",
            "reader_profile": "Readers",
            "genre": "novella",
            "tonality": "storyteller",
            "num_chapters": 3,
            "words_per_chapter": 2000,
            "characters": [],
        })


def test_characters_normalized() -> None:
    brief = load_user_brief({
        "topic": "Story",
        "reader_profile": "All",
        "genre": "novella",
        "tonality": "storyteller",
        "num_chapters": 3,
        "words_per_chapter": 2000,
        "characters": "Alice\nBob\n",
    })
    assert brief.characters == ["Alice", "Bob"]
