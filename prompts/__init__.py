"""Prompt store — YAML-backed instructions and tonality reference data."""

from prompts.loader import (
    get_system_prompt,
    format_system_prompt,
    get_tonality_spec,
    get_ai_tells_formatted,
    get_ai_tell_blacklist,
    get_agent_metadata,
)
from prompts.prompts_dossier import AGENT_PROMPTS, TONALITY_SPECS, AI_TELL_BLACKLIST

__all__ = [
    "get_system_prompt",
    "format_system_prompt",
    "get_tonality_spec",
    "get_ai_tells_formatted",
    "get_ai_tell_blacklist",
    "get_agent_metadata",
    "AGENT_PROMPTS",
    "TONALITY_SPECS",
    "AI_TELL_BLACKLIST",
]
