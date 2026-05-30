"""Clean LLM prose before publication (strip artifacts, fix markdown)."""

from __future__ import annotations

import re
from typing import Optional

# Prompt labels the model sometimes echoes into output
_PROMPT_ECHO_RE = re.compile(
    r"^(?:CHAPTER TEXT:|EDITED CHAPTER:|HUMANIZED CHAPTER:|OUTPUT:|"
    r"---EDITED_CHAPTER---|---EDIT_NOTES_JSON---)\s*",
    re.IGNORECASE | re.MULTILINE,
)
_CODE_FENCE_RE = re.compile(r"```[\w]*\n.*?```", re.DOTALL)
_JSON_KEY_RE = re.compile(
    r'^\s*"(?:edited_chapter|edit_notes|word_count|quality_score)"\s*:',
    re.MULTILINE,
)
_CHAPTER_HEADING_RE = re.compile(
    r"^\*\*Chapter\s+\d+[^*]*\*\*\s*$",
    re.IGNORECASE | re.MULTILINE,
)


def sanitize_prose(text: Optional[str], *, strip_duplicate_chapter_heading: bool = True) -> str:
    """Remove prompt echoes, code fences, and stray JSON keys from prose."""
    if not text:
        return ""

    out = str(text).strip()
    out = _CODE_FENCE_RE.sub("", out)
    out = _PROMPT_ECHO_RE.sub("", out)
    out = _JSON_KEY_RE.sub("", out)

    if strip_duplicate_chapter_heading:
        out = _CHAPTER_HEADING_RE.sub("", out)

    # Collapse excessive blank lines
    out = re.sub(r"\n{3,}", "\n\n", out)
    return out.strip()


def sanitize_chapter_content(
    text: Optional[str],
    *,
    chapter_title: str = "",
    chapter_number: int = 0,
    max_expand_ratio: float = 1.15,
    reference_text: str = "",
) -> str:
    """
    Sanitize chapter body; optionally reject runaway editor expansion.
    """
    cleaned = sanitize_prose(text)
    ref = sanitize_prose(reference_text) if reference_text else ""

    if ref and cleaned and len(ref.split()) >= 100:
        ref_words = max(1, len(ref.split()))
        new_words = len(cleaned.split())
        if new_words > ref_words * max_expand_ratio:
            return ref

    # Strip embedded glossary/epigraph blocks wrongly placed in chapter body
    cleaned = _strip_trailing_meta_sections(cleaned)
    return cleaned


def _strip_trailing_meta_sections(text: str) -> str:
    """Remove **Glossary** / **Epigraph** sections accidentally appended to chapters."""
    for marker in ("**Glossary**", "**Epigraph**", "**References**", "**Appendix**"):
        idx = text.find(marker)
        if idx > len(text) * 0.6:  # only if in latter part of chapter
            text = text[:idx].rstrip()
    return text


def coerce_to_prose(value, fallback: str = "") -> str:
    """Convert assembler LLM fields (dict/list) to printable prose."""
    if value is None:
        return fallback
    if isinstance(value, str):
        return value.strip() or fallback
    if isinstance(value, dict):
        lines = [f"{k}: {v}" for k, v in value.items()]
        return "\n".join(lines) if lines else fallback
    if isinstance(value, list):
        return "\n".join(str(x) for x in value) if value else fallback
    return str(value) or fallback


def split_prose_blocks(text: str) -> list[str]:
    """Split prose into paragraph/list blocks for rich formatting."""
    text = sanitize_prose(text)
    if not text:
        return []
    return [b.strip() for b in re.split(r"\n\n+", text) if b.strip()]


def is_markdown_heading(block: str) -> bool:
    m = re.match(r"^\*\*(.+?)\*\*$", block.strip())
    return bool(m)


def heading_text(block: str) -> str:
    m = re.match(r"^\*\*(.+?)\*\*$", block.strip())
    return m.group(1).strip() if m else block.strip()


def strip_inline_markdown(text: str) -> str:
    """Remove **bold** and *italic* markers for plain text."""
    text = re.sub(r"\*\*(.+?)\*\*", r"\1", text)
    text = re.sub(r"\*(.+?)\*", r"\1", text)
    return text
