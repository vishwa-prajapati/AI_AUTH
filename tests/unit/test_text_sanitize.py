"""Tests for prose sanitization and rich text."""

from utils.text_sanitize import (
    coerce_to_prose,
    sanitize_chapter_content,
    sanitize_prose,
)
from utils.editor_output import parse_editor_response


def test_strip_chapter_text_label():
    raw = "CHAPTER TEXT:\n\n**Chapter 1: Foo**\n\nHello world."
    out = sanitize_prose(raw)
    assert "CHAPTER TEXT" not in out
    assert "Hello world" in out


def test_coerce_glossary_dict():
    d = {"401(k)": "Retirement plan", "ROI": "Return on investment"}
    text = coerce_to_prose(d)
    assert "401(k)" in text
    assert "Retirement plan" in text


def test_editor_parse_none_json():
    raw = '{"edited_chapter": null, "edit_notes": []}'
    edited, notes, wc = parse_editor_response(raw, "fallback prose here")
    assert edited == "fallback prose here"
    assert wc == 3


def test_editor_expansion_guard():
    humanized = " ".join(["word"] * 100)
    inflated = " ".join(["word"] * 200)
    out = sanitize_chapter_content(inflated, reference_text=humanized, max_expand_ratio=1.15)
    assert len(out.split()) <= 115
