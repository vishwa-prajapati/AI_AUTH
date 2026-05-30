#!/usr/bin/env python3
"""One-off utility: export embedded prompts from prompts_dossier.py to YAML files."""

from __future__ import annotations

import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

# Import legacy dossier before refactor overwrites loaders
from prompts import prompts_dossier as dossier  # noqa: E402


def main() -> None:
    prompts_dir = ROOT / "prompts"
    prompts_dir.mkdir(exist_ok=True)

    instructions = {
        agent: data.get("system", "")
        for agent, data in dossier.AGENT_PROMPTS.items()
    }
    (prompts_dir / "instructions.yaml").write_text(
        yaml.dump(
            {"version": "1.0", "agents": instructions},
            default_flow_style=False,
            allow_unicode=True,
            sort_keys=False,
        ),
        encoding="utf-8",
    )

    tonality = {
        t.value: spec for t, spec in dossier.TONALITY_SPECS.items()
    }
    (prompts_dir / "tonality.yaml").write_text(
        yaml.dump({"tonalities": tonality}, allow_unicode=True, sort_keys=False),
        encoding="utf-8",
    )

    (prompts_dir / "ai_tells.yaml").write_text(
        yaml.dump({"phrases": dossier.AI_TELL_BLACKLIST}, allow_unicode=True),
        encoding="utf-8",
    )

    metadata = {
        agent: {
            k: v
            for k, v in data.items()
            if k != "system"
        }
        for agent, data in dossier.AGENT_PROMPTS.items()
    }
    (prompts_dir / "agent_metadata.yaml").write_text(
        yaml.dump({"agents": metadata}, allow_unicode=True, sort_keys=False),
        encoding="utf-8",
    )

    print("Exported prompts to prompts/*.yaml")


if __name__ == "__main__":
    main()
