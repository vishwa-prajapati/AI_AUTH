"""
Load assessment test cases from config/test_cases.yaml.

Keeps CLI and UI free of hardcoded UserBrief definitions.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional

import yaml

from core.config import CONFIG_DIR
from core.exceptions import ConfigurationError
from models import Genre, Tonality, UserBrief


@lru_cache(maxsize=1)
def _load_test_config() -> Dict[str, Any]:
    path = CONFIG_DIR / "test_cases.yaml"
    if not path.exists():
        raise ConfigurationError(f"Missing test cases file: {path}")
    with open(path, encoding="utf-8") as fh:
        data = yaml.safe_load(fh)
    return data if isinstance(data, dict) else {}


class TestCaseLoader:
    """Factory for predefined assessment briefs."""

    @staticmethod
    def get_raw(key: str) -> Dict[str, Any]:
        data = _load_test_config()
        if key not in data:
            raise ConfigurationError(f"Unknown test case key: {key}")
        return dict(data[key])

    @staticmethod
    def to_brief(key: str) -> UserBrief:
        raw = TestCaseLoader.get_raw(key)
        return load_user_brief(raw, apply_user_defaults=False, validate_limits=True)

    @staticmethod
    def list_cases() -> List[str]:
        return [k for k in _load_test_config() if k in ("test_a", "test_b")]

    @staticmethod
    def test_c_tonalities() -> List[Tonality]:
        names = _load_test_config().get("test_c_tonalities", [])
        return [Tonality(n) for n in names]

    @staticmethod
    def test_d_insert_config() -> Dict[str, Any]:
        return dict(_load_test_config().get("test_d_insert", {}))


def load_user_brief(
    raw: Dict[str, Any],
    *,
    apply_user_defaults: bool = True,
    validate_limits: bool = True,
) -> UserBrief:
    """
    Map dict to UserBrief.

    For live generation, merges config/book_generation.yaml defaults and clamps
    chapter/word limits. Assessment test cases pass apply_user_defaults=False.
    """
    from services.book_config import get_book_config

    data = dict(raw)
    if validate_limits and apply_user_defaults:
        data = get_book_config().merge_brief_dict(data)
    elif validate_limits:
        cfg = get_book_config()
        data["num_chapters"] = cfg.clamp_chapters(data.get("num_chapters", cfg.default_chapters))
        data["words_per_chapter"] = cfg.clamp_words(
            data.get("words_per_chapter", cfg.default_words_per_chapter)
        )
        data["characters"] = cfg.normalize_characters(data.get("characters", []))

    try:
        genre = Genre(str(data.get("genre", "non_fiction")).lower())
    except ValueError:
        genre = Genre.NON_FICTION
    try:
        tonality = Tonality(str(data.get("tonality", "conversational")).lower())
    except ValueError:
        tonality = Tonality.CONVERSATIONAL

    return UserBrief(
        topic=data["topic"],
        reader_profile=data.get("reader_profile", ""),
        genre=genre,
        tonality=tonality,
        num_chapters=int(data.get("num_chapters", 5)),
        words_per_chapter=int(data.get("words_per_chapter", 2500)),
        author_name=data.get("author_name", "AIuthor"),
        book_title=data.get("book_title"),
        subtitle=data.get("subtitle"),
        special_instructions=data.get("special_instructions"),
        characters=list(data.get("characters", [])),
    )
