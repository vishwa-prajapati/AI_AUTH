"""Load config/rag.yaml."""

from __future__ import annotations

from functools import lru_cache
from typing import Any, Dict

import yaml

from core.config import CONFIG_DIR


@lru_cache(maxsize=1)
def get_rag_config() -> Dict[str, Any]:
    path = CONFIG_DIR / "rag.yaml"
    if not path.exists():
        return {"enabled": True, "retrieval": {"top_k": 6}}
    with open(path, encoding="utf-8") as fh:
        data = yaml.safe_load(fh)
    return data if isinstance(data, dict) else {}
