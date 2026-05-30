"""Load reference documents (PDF, TXT, MD) into RAG corpus — assessment tool-use."""

from __future__ import annotations

from pathlib import Path
from typing import Dict, List

from loguru import logger


def load_document(path: Path) -> str:
    """Extract plain text from a supported reference file."""
    path = Path(path)
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        return _load_pdf(path)
    if suffix in (".txt", ".md", ".markdown"):
        return path.read_text(encoding="utf-8", errors="replace")
    raise ValueError(f"Unsupported reference type: {suffix}")


def load_directory(source_dir: Path) -> List[Dict[str, str]]:
    """
    Load all supported files from a directory.
    Returns [{content, source, title, url}, ...]
    """
    if not source_dir.exists():
        return []

    documents: List[Dict[str, str]] = []
    for path in sorted(source_dir.iterdir()):
        if not path.is_file():
            continue
        if path.suffix.lower() not in (".pdf", ".txt", ".md", ".markdown"):
            continue
        try:
            text = load_document(path).strip()
            if len(text) < 50:
                continue
            documents.append({
                "content": text,
                "source": path.name,
                "title": path.stem.replace("_", " ").title(),
                "url": f"file://{path.resolve()}",
            })
            logger.info("RAG loaded reference: {} ({} chars)", path.name, len(text))
        except Exception as exc:
            logger.warning("Failed to load reference {}: {}", path.name, exc)
    return documents


def _load_pdf(path: Path) -> str:
    try:
        from pypdf import PdfReader
    except ImportError as exc:
        raise ImportError("pypdf required for PDF sources: pip install pypdf") from exc

    reader = PdfReader(str(path))
    parts = []
    for page in reader.pages:
        parts.append(page.extract_text() or "")
    return "\n\n".join(parts)
