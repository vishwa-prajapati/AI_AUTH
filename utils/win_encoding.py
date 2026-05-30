"""Force UTF-8 stdio on Windows so Rich/loguru/Streamlit avoid charmap errors."""

from __future__ import annotations

import os
import sys


def configure_utf8_stdio() -> None:
    """Call at process entry (CLI, Streamlit, API) before other imports print."""
    if sys.platform != "win32":
        return
    os.environ.setdefault("PYTHONUTF8", "1")
    os.environ.setdefault("PYTHONIOENCODING", "utf-8")
    for stream in (sys.stdout, sys.stderr):
        if stream is None or not hasattr(stream, "reconfigure"):
            continue
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
