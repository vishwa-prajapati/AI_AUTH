"""Parse editor agent delimiter output (avoids JSON-in-prose failures)."""

from __future__ import annotations

import json
import re
from typing import List, Tuple

from loguru import logger

from utils.text_sanitize import sanitize_chapter_content

MARKER_CHAPTER = "---EDITED_CHAPTER---"
MARKER_NOTES = "---EDIT_NOTES_JSON---"


def parse_editor_response(
    text: str,
    fallback: str,
    *,
    chapter_title: str = "",
    chapter_number: int = 0,
) -> Tuple[str, List[str], int]:
    """
    Parse editor output with delimiter format.
    Falls back to humanized text if parsing fails.
    """
    raw = (text or "").strip()
    if raw.startswith("```"):
        raw = re.sub(r"^```(?:json|text)?\s*", "", raw)
        raw = re.sub(r"\s*```$", "", raw).strip()

    edited: str | None = None
    notes: List[str] = []

    if MARKER_CHAPTER in raw:
        after_ch = raw.split(MARKER_CHAPTER, 1)[1]
        if MARKER_NOTES in after_ch:
            prose_part, notes_part = after_ch.split(MARKER_NOTES, 1)
        else:
            prose_part, notes_part = after_ch, "[]"
        edited = prose_part.strip()
        notes = _parse_notes(notes_part.strip())
    else:
        # Legacy: try JSON without json_mode validation
        try:
            data = json.loads(raw)
            if isinstance(data, dict):
                edited = data.get("edited_chapter") or None
                notes_raw = data.get("edit_notes", [])
                if isinstance(notes_raw, list):
                    notes = [str(x) for x in notes_raw]
        except json.JSONDecodeError:
            pass

        if not edited:
            salvaged = _salvage_edited_chapter_from_partial_json(raw)
            if salvaged:
                logger.warning("Editor: salvaged prose from partial JSON response")
                edited = salvaged

    if not edited or not edited.strip():
        logger.warning("Editor: parse failed; using humanized fallback")
        fb = sanitize_chapter_content(
            fallback,
            chapter_title=chapter_title,
            chapter_number=chapter_number,
        )
        return fb, ["Editor parse fallback — original text retained"], len(fb.split())

    cleaned = sanitize_chapter_content(
        edited,
        chapter_title=chapter_title,
        chapter_number=chapter_number,
        reference_text=fallback,
    )
    return cleaned, notes, len(cleaned.split())


def _parse_notes(notes_text: str) -> List[str]:
    try:
        parsed = json.loads(notes_text)
        if isinstance(parsed, list):
            return [str(x) for x in parsed]
    except json.JSONDecodeError:
        pass
    return []


def _salvage_edited_chapter_from_partial_json(raw: str) -> str:
    """Extract edited_chapter value from malformed JSON (unescaped dialogue quotes)."""
    m = re.search(r'"edited_chapter"\s*:\s*"', raw)
    if not m:
        return ""
    start = m.end()
    end_m = re.search(r'",\s*\n\s*"edit_notes"', raw[start:])
    if not end_m:
        return ""
    body = raw[start : start + end_m.start()]
    return body.replace("\\n", "\n").replace("\\'", "'").replace('\\"', '"')
