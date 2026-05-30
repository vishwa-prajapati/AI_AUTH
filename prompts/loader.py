"""
Prompt store loader — instructions and reference data live in YAML only.

Python code must not embed agent system prompts; use get_system_prompt() instead.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List

import yaml

from core.exceptions import PromptLoadError
from models import Tonality

PROMPTS_DIR = Path(__file__).resolve().parent


@lru_cache(maxsize=1)
def _load_yaml(filename: str) -> Dict[str, Any]:
    path = PROMPTS_DIR / filename
    if not path.exists():
        raise PromptLoadError(f"Missing prompt file: {path}")
    try:
        with open(path, encoding="utf-8") as fh:
            data = yaml.safe_load(fh)
        return data if isinstance(data, dict) else {}
    except PromptLoadError:
        raise
    except Exception as exc:
        raise PromptLoadError(f"Failed to parse {path}: {exc}") from exc


def get_system_prompt(agent_name: str) -> str:
    """
    Return raw system instructions for an agent (may contain format placeholders).

    Placeholders use str.format — JSON examples must use doubled braces {{ }}.
    """
    data = _load_yaml("instructions.yaml")
    agents = data.get("agents", {})
    prompt = agents.get(agent_name)
    if not prompt:
        raise PromptLoadError(f"No instructions for agent '{agent_name}'")
    return str(prompt).strip()


def format_system_prompt(agent_name: str, **kwargs: Any) -> str:
    """Format agent instructions with runtime context (tonality, word target, etc.)."""
    template = get_system_prompt(agent_name)
    try:
        return template.format(**kwargs)
    except KeyError as exc:
        raise PromptLoadError(
            f"Missing placeholder {exc} when formatting '{agent_name}' prompt"
        ) from exc


@lru_cache(maxsize=1)
def get_ai_tell_blacklist() -> tuple[str, ...]:
    data = _load_yaml("ai_tells.yaml")
    phrases = data.get("phrases", [])
    return tuple(str(p) for p in phrases)


def get_ai_tells_formatted() -> str:
    return "\n".join(f'  - "{t}"' for t in get_ai_tell_blacklist())


@lru_cache(maxsize=1)
def get_tonality_specs() -> Dict[str, Dict[str, str]]:
    data = _load_yaml("tonality.yaml")
    return dict(data.get("tonalities", {}))


def get_tonality_spec(tonality: Tonality) -> str:
    spec = get_tonality_specs().get(tonality.value, {})
    lines = [f"TONALITY: {tonality.value.upper()}"]
    for key, value in spec.items():
        lines.append(f"  {key.replace('_', ' ').title()}: {value}")
    return "\n".join(lines)


def get_agent_metadata(agent_name: str) -> Dict[str, Any]:
    data = _load_yaml("agent_metadata.yaml")
    return dict(data.get("agents", {}).get(agent_name, {}))


def get_all_agent_metadata() -> Dict[str, Dict[str, Any]]:
    data = _load_yaml("agent_metadata.yaml")
    return dict(data.get("agents", {}))


def list_agent_names() -> List[str]:
    """All agents with system instructions defined."""
    return list(_load_yaml("instructions.yaml").get("agents", {}).keys())
