"""Backward-compatible config re-export. Prefer: from core.config import get_settings."""

from core.config import config, get_settings, Settings

__all__ = ["config", "get_settings", "Settings"]
