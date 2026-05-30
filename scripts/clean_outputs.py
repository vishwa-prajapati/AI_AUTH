#!/usr/bin/env python3
"""Remove old run artifacts; keep prompts_dossier.pdf unless --all."""
from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core.config import get_settings


def main() -> int:
    parser = argparse.ArgumentParser(description="Clean AIuthor output folders")
    parser.add_argument("--all", action="store_true", help="Also remove prompts_dossier.pdf")
    parser.add_argument("--vectorstore", action="store_true", help="Clear Chroma RAG data")
    args = parser.parse_args()

    settings = get_settings()
    out = settings.output_dir

    def _rm_tree(path: Path) -> None:
        if not path.exists():
            return
        try:
            shutil.rmtree(path, ignore_errors=False)
            print(f"Removed: {path}")
        except OSError as exc:
            print(f"Warning: could not fully remove {path} ({exc}). Close Streamlit/API and retry.")

    for sub in ("books", "traces", "logs"):
        _rm_tree(out / sub)
        (out / sub).mkdir(parents=True, exist_ok=True)

    if args.all:
        dossier = out / "prompts_dossier.pdf"
        if dossier.exists():
            dossier.unlink()
            print(f"Removed: {dossier}")

    if args.vectorstore:
        chroma = Path(settings.vector_store_path) / "chroma"
        if chroma.exists():
            shutil.rmtree(chroma, ignore_errors=True)
            print(f"Removed: {chroma}")

    ckpt = ROOT / "memory" / "checkpoints"
    if ckpt.exists():
        shutil.rmtree(ckpt, ignore_errors=True)
        print(f"Removed: {ckpt}")

    print("Output folders reset. Run: python generate_prompts_dossier.py")
    print("Then: python main.py --test all")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
