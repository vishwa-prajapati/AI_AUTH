#!/usr/bin/env python3
"""
Rebuild PDF and DOCX from a completed run without re-running the LLM pipeline.

Usage:
  python rebuild_outputs.py --run-id f50d130c-9ec5-4872-9911-728a192473d3
  python rebuild_outputs.py --txt output/books/<run_id>/wealth_from_zero.txt
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from core.config import get_settings
from models import (
    FullBook, UserBrief, BookOutline, ChapterOutline, ChapterDraft,
    FrontMatter, BackMatter, Tonality, Genre, EvalReport,
)
from output.book_builder import BookBuilder


SECTION_KEYS = {
    "COPYRIGHT": "copyright_page",
    "DEDICATION": "dedication",
    "EPIGRAPH": "epigraph",
    "TABLE OF CONTENTS": "toc",
    "FOREWORD": "foreword",
    "PREFACE": "preface",
    "ACKNOWLEDGMENTS": "acknowledgments",
    "INTRODUCTION": "introduction",
    "AFTERWORD": "afterword",
    "APPENDIX": "appendix",
    "GLOSSARY": "glossary",
    "REFERENCES": "references",
    "ABOUT THE AUTHOR": "about_author",
    "BACK COVER": "back_cover_copy",
}


def _read_text(path: Path) -> str:
    for enc in ("utf-8", "utf-8-sig", "cp1252", "latin-1"):
        try:
            return path.read_text(encoding=enc)
        except UnicodeDecodeError:
            continue
    return path.read_text(encoding="utf-8", errors="replace")


def _parse_txt_to_book(txt_path: Path, run_id: str) -> FullBook:
    text = _read_text(txt_path)
    lines = text.splitlines()

    title = lines[1].strip() if len(lines) > 1 else "Untitled"
    subtitle = lines[2].strip() if len(lines) > 2 else ""
    author = "AIuthor"
    if len(lines) > 3 and lines[3].lower().startswith("by "):
        author = lines[3][3:].strip()

    front = FrontMatter()
    back = BackMatter()
    chapters: list[ChapterDraft] = []

    section_re = re.compile(r"^-{10,}$")
    chapter_re = re.compile(r"^={10,}$")

    i = 0
    while i < len(lines):
        if section_re.match(lines[i]) and i + 2 < len(lines) and section_re.match(lines[i + 2]):
            name = lines[i + 1].strip().upper()
            i += 3
            body_lines = []
            while i < len(lines) and not section_re.match(lines[i]) and not chapter_re.match(lines[i]):
                body_lines.append(lines[i])
                i += 1
            content = "\n".join(body_lines).strip()
            key = SECTION_KEYS.get(name)
            if key:
                if key in ("copyright_page", "dedication", "epigraph", "toc",
                           "foreword", "preface", "acknowledgments", "introduction"):
                    setattr(front, key, content)
                else:
                    setattr(back, key, content)
            continue

        if chapter_re.match(lines[i]) and i + 2 < len(lines) and chapter_re.match(lines[i + 2]):
            header = lines[i + 1].strip()
            i += 3
            m = re.match(r"CHAPTER\s+(\d+):\s*(.+)", header, re.I)
            num = int(m.group(1)) if m else len(chapters) + 1
            ch_title = m.group(2).strip() if m else header
            body_lines = []
            while i < len(lines) and not chapter_re.match(lines[i]) and not section_re.match(lines[i]):
                body_lines.append(lines[i])
                i += 1
            content = "\n".join(body_lines).strip()
            chapters.append(ChapterDraft(
                chapter_id=f"ch_{num:02d}",
                run_id=run_id,
                number=num,
                title=ch_title,
                content=content,
                word_count=len(content.split()),
                tonality=Tonality.CONVERSATIONAL,
            ))
            continue
        i += 1

    brief = UserBrief(
        run_id=run_id,
        topic=title,
        reader_profile="",
        author_name=author,
        book_title=title,
        subtitle=subtitle,
    )
    outline = BookOutline(
        run_id=run_id,
        title=title,
        subtitle=subtitle,
        tagline="",
        chapters=[
            ChapterOutline(
                chapter_id=c.chapter_id,
                number=c.number,
                title=c.title,
                summary="",
            )
            for c in chapters
        ],
    )
    return FullBook(
        run_id=run_id,
        brief=brief,
        outline=outline,
        front_matter=front,
        chapters=chapters,
        back_matter=back,
    )


def rebuild(run_id=None, txt_path=None):
    if txt_path is None:
        if not run_id:
            raise ValueError("Provide --run-id or --txt")
        run_dir = get_settings().output_dir / "books" / run_id
        json_files = list(run_dir.glob("*_book.json"))
        if json_files:
            book = FullBook.model_validate_json(json_files[0].read_text(encoding="utf-8"))
        else:
            candidates = [
                p for p in run_dir.glob("*.txt")
                if "_eval" not in p.name and not p.name.startswith("ch3_")
            ]
            preferred = [p for p in candidates if "with_insertion" in p.name]
            txt_files = preferred or sorted(candidates, key=lambda p: p.stat().st_size, reverse=True)
            if not txt_files:
                raise FileNotFoundError(f"No .txt or _book.json in {run_dir}")
            book = _parse_txt_to_book(txt_files[0], run_id)
    else:
        run_id = run_id or txt_path.parent.name
        book = _parse_txt_to_book(txt_path, run_id)

    builder = BookBuilder()
    stub_eval = EvalReport(run_id=book.run_id, overall_score=0.0)
    return builder.build(book, stub_eval)


def main():
    parser = argparse.ArgumentParser(description="Rebuild PDF/DOCX from saved book output")
    parser.add_argument("--run-id", help="Run UUID under output/books/")
    parser.add_argument("--txt", type=Path, help="Path to exported .txt book file")
    args = parser.parse_args()

    paths = rebuild(run_id=args.run_id, txt_path=args.txt)
    print("Rebuilt:")
    for k, v in paths.items():
        print(f"  {k}: {v}")


if __name__ == "__main__":
    main()
