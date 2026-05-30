"""
Load and validate user book generation settings from config/book_generation.yaml.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Any, Dict, List, Optional

import yaml

from core.config import CONFIG_DIR
from core.exceptions import ConfigurationError
from models import Genre, Tonality


@lru_cache(maxsize=1)
def load_book_generation_yaml() -> Dict[str, Any]:
    path = CONFIG_DIR / "book_generation.yaml"
    if not path.exists():
        raise ConfigurationError(
            f"Missing {path}. Copy from book_generation.yaml in repo."
        )
    with open(path, encoding="utf-8") as fh:
        data = yaml.safe_load(fh)
    return data if isinstance(data, dict) else {}


class BookGenerationConfig:
    """User-editable generation limits and defaults."""

    def __init__(self, data: Optional[Dict[str, Any]] = None) -> None:
        self._data = data if data is not None else load_book_generation_yaml()
        self.limits = self._data.get("limits", {})
        self.defaults = dict(self._data.get("defaults", {}))
        self.fiction = self._data.get("fiction", {})
        self.presets = dict(self._data.get("presets", {}))
        self.assessment_note = str(self._data.get("assessment_note", "")).strip()

    def _limit(self, group: str, key: str, fallback: int) -> int:
        node = self.limits.get(group, {})
        if isinstance(node, dict) and key in node:
            return int(node[key])
        return fallback

    @property
    def min_chapters(self) -> int:
        return self._limit("num_chapters", "min", 1)

    @property
    def max_chapters(self) -> int:
        return self._limit("num_chapters", "max", 30)

    @property
    def default_chapters(self) -> int:
        return self._limit("num_chapters", "default", 5)

    @property
    def min_words_per_chapter(self) -> int:
        return self._limit("words_per_chapter", "min", 500)

    @property
    def max_words_per_chapter(self) -> int:
        return self._limit("words_per_chapter", "max", 10000)

    @property
    def default_words_per_chapter(self) -> int:
        return self._limit("words_per_chapter", "default", 2500)

    @property
    def max_named_characters(self) -> int:
        return self._limit("named_characters", "max", 12)

    @property
    def min_research_queries(self) -> int:
        return self._limit("research_queries_per_chapter", "min", 3)

    @property
    def max_research_queries(self) -> int:
        return self._limit("research_queries_per_chapter", "max", 5)

    def clamp_chapters(self, value: int) -> int:
        return max(self.min_chapters, min(self.max_chapters, int(value)))

    def clamp_words(self, value: int) -> int:
        return max(self.min_words_per_chapter, min(self.max_words_per_chapter, int(value)))

    def normalize_characters(self, names: Any) -> List[str]:
        if names is None:
            return []
        if isinstance(names, str):
            names = [line.strip() for line in names.splitlines() if line.strip()]
        out = [str(n).strip() for n in names if str(n).strip()]
        return out[: self.max_named_characters]

    def genres_requiring_characters(self) -> List[str]:
        return list(self.fiction.get("genres_requiring_characters", ["fiction", "novella"]))

    def fiction_requires_characters(self, genre: Genre) -> bool:
        return genre.value in self.genres_requiring_characters()

    def merge_brief_dict(self, overrides: Dict[str, Any]) -> Dict[str, Any]:
        """Apply YAML defaults, then user overrides; clamp numeric limits."""
        merged = {**self.defaults, **{k: v for k, v in overrides.items() if v is not None}}

        if not merged.get("topic"):
            raise ConfigurationError("topic is required")

        merged["num_chapters"] = self.clamp_chapters(
            merged.get("num_chapters", self.default_chapters)
        )
        merged["words_per_chapter"] = self.clamp_words(
            merged.get("words_per_chapter", self.default_words_per_chapter)
        )
        merged["characters"] = self.normalize_characters(merged.get("characters", []))

        try:
            genre = Genre(str(merged.get("genre", "non_fiction")).lower())
        except ValueError:
            genre = Genre.NON_FICTION
        merged["genre"] = genre.value

        min_chars = int(self.fiction.get("min_characters_when_required", 1))
        if self.fiction_requires_characters(genre) and len(merged["characters"]) < min_chars:
            raise ConfigurationError(
                f"Genre '{genre.value}' requires at least {min_chars} character name(s). "
                "Add them in book_generation.yaml or the UI."
            )

        return merged

    def to_api_schema(self) -> Dict[str, Any]:
        """Expose limits + defaults for UI/API clients."""
        return {
            "limits": {
                "num_chapters": {
                    "min": self.min_chapters,
                    "max": self.max_chapters,
                    "default": self.default_chapters,
                },
                "words_per_chapter": {
                    "min": self.min_words_per_chapter,
                    "max": self.max_words_per_chapter,
                    "default": self.default_words_per_chapter,
                },
                "named_characters": {"max": self.max_named_characters},
                "research_queries_per_chapter": {
                    "min": self.min_research_queries,
                    "max": self.max_research_queries,
                },
            },
            "defaults": self.defaults,
            "presets": self.presets,
            "fiction": self.fiction,
            "assessment_note": self.assessment_note,
        }


@lru_cache(maxsize=1)
def get_book_config() -> BookGenerationConfig:
    return BookGenerationConfig()
