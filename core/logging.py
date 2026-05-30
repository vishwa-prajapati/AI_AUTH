"""
Structured logging setup for AIuthor.

Uses loguru with stderr (human-readable) and rotating file sinks (DEBUG JSON + INFO text).
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Optional

from loguru import logger


_CONFIGURED = False


def setup_logging(
    *,
    log_level: str = "INFO",
    log_dir: Optional[Path] = None,
    json_debug_file: bool = True,
) -> None:
    """
    Configure global loguru sinks once per process.

    Args:
        log_level: Minimum level for stderr (DEBUG, INFO, WARNING, ERROR).
        log_dir: Directory for rotating log files; skipped if None.
        json_debug_file: When True, writes structured JSON at DEBUG to disk.
    """
    global _CONFIGURED
    if _CONFIGURED:
        return

    logger.remove()

    # On Windows, stderr may be cp1252; avoid Unicode markup breaking Streamlit/CLI
    use_color = sys.platform != "win32"

    logger.add(
        sys.stderr,
        level=log_level.upper(),
        colorize=use_color,
        format=(
            "<green>{time:YYYY-MM-DD HH:mm:ss.SSS}</green> | "
            "<level>{level: <8}</level> | "
            "<cyan>{name}</cyan>:<cyan>{function}</cyan>:<cyan>{line}</cyan> | "
            "{message}"
        ),
        filter=lambda record: record["level"].name in (
            "TRACE", "DEBUG", "INFO", "SUCCESS", "WARNING", "ERROR", "CRITICAL"
        ),
    )

    if log_dir is not None:
        log_dir.mkdir(parents=True, exist_ok=True)
        logger.add(
            log_dir / "aiuthor_{time:YYYYMMDD}.log",
            level="DEBUG",
            rotation="50 MB",
            retention="14 days",
            encoding="utf-8",
            format="{time:YYYY-MM-DD HH:mm:ss.SSS} | {level: <8} | {name}:{function}:{line} | {message}",
        )
        if json_debug_file:
            logger.add(
                log_dir / "aiuthor_debug_{time:YYYYMMDD}.jsonl",
                level="DEBUG",
                rotation="50 MB",
                retention="7 days",
                serialize=True,
            )

    logger.info("Logging initialized | stderr={} | log_dir={}", log_level, log_dir)
    _CONFIGURED = True


def get_logger(name: str):
    """Return a contextualized logger for a module or component."""
    return logger.bind(component=name)
