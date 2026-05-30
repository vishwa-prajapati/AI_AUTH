#!/usr/bin/env python3
"""Delete all Chroma RAG vector data (fixes embedding dimension mismatches)."""
from __future__ import annotations

import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core.config import get_settings
from services.rag.pipeline import clear_store_cache


def main() -> int:
    base = Path(get_settings().vector_store_path) / "chroma"
    if base.exists():
        shutil.rmtree(base)
        print(f"Removed: {base}")
    else:
        print(f"Nothing to remove at: {base}")
    clear_store_cache()
    print("RAG vector store cleared. Restart Streamlit and run again.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
