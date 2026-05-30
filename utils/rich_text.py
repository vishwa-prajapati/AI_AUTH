"""Rich text rendering for DOCX and ReportLab PDF."""

from __future__ import annotations

import re
from typing import List, Tuple

from utils.text_sanitize import (
    heading_text,
    is_markdown_heading,
    split_prose_blocks,
    strip_inline_markdown,
)

_LIST_ITEM_RE = re.compile(r"^(\d+\.|[-*•])\s+")


def parse_inline_runs(text: str) -> List[Tuple[str, bool, bool]]:
    """
    Parse inline **bold** and *italic* into (text, bold, italic) runs.
    """
    runs: List[Tuple[str, bool, bool]] = []
    pattern = re.compile(r"(\*\*.+?\*\*|\*.+?\*)")
    pos = 0
    for m in pattern.finditer(text):
        if m.start() > pos:
            runs.append((text[pos : m.start()], False, False))
        token = m.group(0)
        if token.startswith("**"):
            runs.append((token[2:-2], True, False))
        else:
            runs.append((token[1:-1], False, True))
        pos = m.end()
    if pos < len(text):
        runs.append((text[pos:], False, False))
    if not runs:
        runs.append((text, False, False))
    return runs


def escape_reportlab(text: str) -> str:
    return (
        text.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )


def block_to_reportlab_html(block: str) -> str:
    """Convert a prose block with inline markdown to ReportLab-safe HTML."""
    parts = []
    for seg, bold, italic in parse_inline_runs(block):
        seg = escape_reportlab(seg)
        if bold:
            seg = f"<b>{seg}</b>"
        if italic:
            seg = f"<i>{seg}</i>"
        parts.append(seg)
    return "".join(parts)


def is_list_block(block: str) -> bool:
    lines = [ln.strip() for ln in block.split("\n") if ln.strip()]
    if len(lines) < 1:
        return False
    return all(_LIST_ITEM_RE.match(ln) for ln in lines)


def list_items(block: str) -> List[str]:
    items = []
    for ln in block.split("\n"):
        ln = ln.strip()
        if not ln:
            continue
        items.append(_LIST_ITEM_RE.sub("", ln))
    return items
