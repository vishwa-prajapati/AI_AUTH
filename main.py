#!/usr/bin/env python3
"""
AIuthor CLI — assessment runner and operations entrypoint.

Usage:
  python main.py                     # Run all test cases
  python main.py --test A            # Test A
  python main.py --test B            # Test B
  python main.py --test C            # Test C (chapter regeneration)
  python main.py --test D            # Test D (chapter insertion)
  python main.py --test A --resume RUN_ID
  python main.py --custom            # Interactive brief
  python main.py --api               # FastAPI server
  python main.py --ui                # Streamlit UI
  python rebuild_outputs.py --run-id ID
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from utils.win_encoding import configure_utf8_stdio

configure_utf8_stdio()

from core.config import get_settings
from core.logging import setup_logging, get_logger
from core.exceptions import RateLimitBudgetExceeded
from models import Tonality, FullBook
from orchestrator import Orchestrator
from services.test_cases import TestCaseLoader
from utils.observability import obs_store

log = get_logger("cli")


# ──────────────────────────────────────────
# UTILITY FUNCTIONS
# ──────────────────────────────────────────

def load_most_recent_book() -> FullBook | None:
    """Load the most recently generated book from output/books/."""
    settings = get_settings()
    books_dir = settings.output_dir / "books"
    if not books_dir.exists():
        return None
    
    # Find all _book.json files sorted by modification time (newest first)
    book_files = sorted(
        books_dir.glob("*/*_book.json"),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    
    if not book_files:
        return None
    
    try:
        book_json = book_files[0].read_text(encoding="utf-8")
        book = FullBook.model_validate_json(book_json)
        log.info("Loaded existing book: {} | run_id={}", book.outline.title, book.run_id)
        return book
    except Exception as e:
        log.warning("Failed to load book {}: {}", book_files[0], e)
        return None


def run_test_a(resume_run_id: str | None = None):
    """Test A: 10-chapter personal finance guide."""
    print_banner("TEST A", TestCaseLoader.get_raw("test_a").get("label", "Test A"))
    brief = TestCaseLoader.to_brief("test_a")
    if resume_run_id:
        brief.run_id = resume_run_id
    book = Orchestrator().generate_book(brief, resume=bool(resume_run_id))
    print_summary("Test A", book, brief.run_id)
    return book


def run_test_b():
    """Test B: 5-chapter novella."""
    print_banner("TEST B", TestCaseLoader.get_raw("test_b").get("label", "Test B"))
    brief = TestCaseLoader.to_brief("test_b")
    book = Orchestrator().generate_book(brief)
    print_summary("Test B", book, brief.run_id)
    return book


def run_test_c(book_a=None):
    """Test C: Regenerate Chapter 3 in three tonalities."""
    print_banner("TEST C", "Chapter 3 Regeneration — Academic / Motivational / Witty")
    if book_a is None:
        # Try to load an existing Test A book first
        book_a = load_most_recent_book()
        if book_a is None:
            log.info("No existing book found. Generating Test A first...")
            book_a = run_test_a()
        else:
            log.info("Using existing book: {}", book_a.outline.title)

    orch = Orchestrator()
    results = {}
    out_dir = get_settings().output_dir / "books" / book_a.run_id
    out_dir.mkdir(parents=True, exist_ok=True)

    for new_tonality in TestCaseLoader.test_c_tonalities():
        log.info("Regenerating Chapter 3 | tonality={}", new_tonality.value)
        new_ch = orch.regenerate_chapter(book_a, chapter_number=3, new_tonality=new_tonality)
        results[new_tonality.value] = new_ch
        path = out_dir / f"ch3_{new_tonality.value}.txt"
        try:
            path.write_text(
                f"CHAPTER 3 — {new_ch.title}\nTONALITY: {new_tonality.value}\n"
                + "=" * 60 + "\n\n" + new_ch.content,
                encoding="utf-8",
            )
            log.success("Saved {}", path)
        finally:
            pass

    print(f"\n✅ Test C Complete — outputs in {out_dir}")
    return results


def run_test_d(book_a=None):
    """Test D: Insert chapter after Ch4 with self-healing memory."""
    print_banner("TEST D", "Chapter Insertion After Ch4")
    if book_a is None:
        log.info("Test D: generating Test A first")
        book_a = run_test_a()

    insert_cfg = TestCaseLoader.test_d_insert_config()
    updated = Orchestrator().insert_chapter(
        original_book=book_a,
        insert_after=int(insert_cfg.get("insert_after_chapter", 4)),
        new_chapter_brief=str(insert_cfg.get("new_chapter_brief", "")),
    )
    print_summary("Test D", updated, updated.run_id)
    return updated


def run_all():
    """Run assessment tests A → B → C → D."""
    print_banner("AIuthor", "Running All Test Cases A, B, C, D")
    book_a = run_test_a()
    run_test_b()
    run_test_c(book_a)
    run_test_d(book_a)
    settings = get_settings()
    print("\n" + "=" * 70)
    print("ALL TESTS COMPLETE")
    print(f"Output: {settings.output_dir / 'books'}")
    print(f"Traces: {settings.output_dir / 'traces'}")


def run_custom():
    """Interactive custom book generation."""
    from services.test_cases import load_user_brief

    print_banner("AIuthor", "Custom Book Generation")
    brief = load_user_brief({
        "topic": input("📚 Book topic: ").strip(),
        "reader_profile": input("👤 Reader profile: ").strip(),
        "genre": input("📖 Genre: ").strip() or "non_fiction",
        "tonality": input("🎭 Tonality: ").strip() or "conversational",
        "num_chapters": int(input("📑 Chapters: ").strip() or "5"),
        "words_per_chapter": int(input("📝 Words/chapter: ").strip() or "2500"),
        "author_name": input("✍️  Author: ").strip() or "AIuthor",
    })
    book = Orchestrator().generate_book(brief)
    print_summary("Custom", book, brief.run_id)


def start_api():
  import uvicorn
  s = get_settings()
  log.info("Starting API on {}:{}", s.api_host, s.api_port)
  uvicorn.run("api.main:app", host=s.api_host, port=s.api_port, reload=False)


def start_ui():
  import subprocess
  s = get_settings()
  app = Path(__file__).parent / "ui" / "streamlit_app.py"
  log.info("Starting Streamlit UI on port {}", s.ui_port)
  env = os.environ.copy()
  env["PYTHONUTF8"] = "1"
  env["PYTHONIOENCODING"] = "utf-8"
  subprocess.run(
      [sys.executable, "-m", "streamlit", "run", str(app), "--server.port", str(s.ui_port)],
      check=False,
      env=env,
  )


def print_banner(test: str, description: str) -> None:
    print("\n" + "=" * 70)
    print(f"  AIuthor | {test}")
    print(f"  {description}")
    print("=" * 70 + "\n")


def print_summary(label: str, book, run_id: str) -> None:
    summary = obs_store.summary(run_id)
    settings = get_settings()
    print(f"\n{'─' * 50}")
    print(f"  ✅ {label} COMPLETE")
    print(f"  Title:    {book.outline.title}")
    print(f"  Chapters: {len(book.chapters)}")
    print(f"  Tokens:   {summary.get('total_tokens', 0):,}")
    print(f"  Cost:     ${summary.get('total_cost_usd', 0):.4f}")
    print(f"  Output:   {settings.output_dir / 'books' / run_id}")
    print(f"{'─' * 50}\n")


def main() -> int:
    parser = argparse.ArgumentParser(description="AIuthor — Agentic Book Generator")
    parser.add_argument("--test", choices=["A", "B", "C", "D", "all"], default="all")
    parser.add_argument("--resume", metavar="RUN_ID", default=None)
    parser.add_argument("--custom", action="store_true")
    parser.add_argument("--api", action="store_true")
    parser.add_argument("--ui", action="store_true")
    args = parser.parse_args()

    settings = get_settings()
    setup_logging(log_level=settings.log_level, log_dir=settings.logs_dir)

    if not settings.groq_api_key and not args.ui:
        print("❌ GROQ_API_KEY not set. Copy .env.example to .env")
        return 1

    try:
        if args.api:
            start_api()
        elif args.ui:
            start_ui()
        elif args.custom:
            run_custom()
        elif args.test == "A":
            run_test_a(resume_run_id=args.resume)
        elif args.test == "B":
            run_test_b()
        elif args.test == "C":
            run_test_c()
        elif args.test == "D":
            run_test_d()
        else:
            run_all()
        return 0
    except RateLimitBudgetExceeded:
        return 2
    except KeyboardInterrupt:
        log.warning("Interrupted by user")
        return 130


if __name__ == "__main__":
    sys.exit(main())
