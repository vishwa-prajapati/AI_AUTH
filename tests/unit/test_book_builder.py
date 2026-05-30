"""Unit tests for book builder helpers."""

from __future__ import annotations

from output.book_builder import BookBuilder
from models import FullBook, UserBrief, BookOutline, FrontMatter, BackMatter, ChapterDraft, Tonality, Genre


def _minimal_book() -> FullBook:
    brief = UserBrief(topic="T", reader_profile="R", author_name="Author")
    outline = BookOutline(run_id=brief.run_id, title="Test Book", subtitle="", tagline="")
    ch = ChapterDraft(
        chapter_id="ch_01", run_id=brief.run_id, number=1, title="One",
        content="Paragraph one.\n\nParagraph two.", word_count=10, tonality=Tonality.CONVERSATIONAL,
    )
    return FullBook(
        run_id=brief.run_id,
        brief=brief,
        outline=outline,
        front_matter=FrontMatter(),
        chapters=[ch],
        back_matter=BackMatter(),
    )


def test_slugify() -> None:
    b = BookBuilder()
    assert b._slugify("Hello: World!") == "hello_world"


def test_build_txt(tmp_path) -> None:
    book = _minimal_book()
    builder = BookBuilder()
    path = builder._build_txt(book, tmp_path, "test_book")
    assert path.exists()
    text = path.read_text(encoding="utf-8")
    assert "TEST BOOK" in text.upper()
    assert "Paragraph one" in text


def test_sanitize_removes_chapter_text_marker(tmp_path) -> None:
    book = _minimal_book()
    book.chapters[0].content = "CHAPTER TEXT:\n\n**Chapter 1: One**\n\nBody here."
    builder = BookBuilder()
    clean = builder._sanitize_book(book)
    assert "CHAPTER TEXT" not in clean.chapters[0].content
    assert "Body here" in clean.chapters[0].content
