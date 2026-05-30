"""
Typed accessors for config/pipeline.yaml — avoid magic numbers in agents.
"""

from __future__ import annotations

from core.config import get_settings


def generation_int(key: str, default: int) -> int:
    return get_settings().pipeline_int("generation", key, default=default)


def generation_float(key: str, default: float) -> float:
    node = get_settings().pipeline.get("generation", {})
    val = node.get(key, default) if isinstance(node, dict) else default
    return float(val)


def book_output_str(key: str, default: str) -> str:
    return get_settings().pipeline_str("book_output", key, default=default)
