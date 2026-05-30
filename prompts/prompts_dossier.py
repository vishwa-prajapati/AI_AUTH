"""
AIuthor Prompts Dossier — metadata and compatibility layer.

System instructions live in prompts/instructions.yaml (no embedded prompts here).
This module exposes dossier metadata for PDF export and assessment documentation.
"""

from __future__ import annotations

from models import Tonality
from prompts.loader import (
    get_system_prompt,
    get_tonality_spec,
    get_ai_tells_formatted,
    get_ai_tell_blacklist,
    get_all_agent_metadata,
    get_tonality_specs,
)

# Re-export for legacy imports
AI_TELL_BLACKLIST: list[str] = list(get_ai_tell_blacklist())

TONALITY_SPECS: dict = {
    Tonality(key): value for key, value in get_tonality_specs().items()
}

from prompts.loader import list_agent_names  # noqa: E402

AGENT_PROMPTS: dict = {}
for name in list_agent_names():
    AGENT_PROMPTS[name] = {
        **get_all_agent_metadata().get(name, {}),
        "system": get_system_prompt(name),
    }
