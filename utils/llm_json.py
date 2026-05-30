"""Coerce messy LLM JSON into types Pydantic expects."""

from __future__ import annotations

from typing import Any, List, Optional, Union


def as_str(value: Any, default: str = "") -> str:
    if value is None:
        return default
    if isinstance(value, str):
        return value.strip() or default
    if isinstance(value, (dict, list)):
        return coerce_to_prose(value, default)
    return str(value).strip() or default


def as_list(value: Any) -> List[Any]:
    if isinstance(value, list):
        return value
    if value is None:
        return []
    if isinstance(value, str) and value.strip():
        return [value.strip()]
    return [value]


def as_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def coerce_to_prose(value: Any, fallback: str = "") -> str:
    """Dict/list → readable prose for string fields."""
    if value is None:
        return fallback
    if isinstance(value, str):
        return value.strip() or fallback
    if isinstance(value, dict):
        lines = []
        for k, v in value.items():
            if isinstance(v, list):
                lines.append(f"{k}: {', '.join(str(x) for x in v)}")
            else:
                lines.append(f"{k}: {v}")
        return "\n".join(lines) if lines else fallback
    if isinstance(value, list):
        return "\n".join(str(x) for x in value) if value else fallback
    return str(value) or fallback


def pick(data: dict, key: str, default: Any = None) -> Any:
    if not isinstance(data, dict):
        return default
    return data.get(key, default)
