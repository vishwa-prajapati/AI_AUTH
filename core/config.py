"""
Application settings — environment variables and YAML-backed defaults.

No magic numbers in business logic: load limits from config/pipeline.yaml.
"""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict

import yaml
from dotenv import load_dotenv
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

load_dotenv()

PROJECT_ROOT = Path(__file__).resolve().parent.parent
CONFIG_DIR = PROJECT_ROOT / "config"
PROMPTS_DIR = PROJECT_ROOT / "prompts"
OUTPUT_DIR = PROJECT_ROOT / "output"
MEMORY_DIR = PROJECT_ROOT / "memory"


def _load_yaml(name: str) -> Dict[str, Any]:
    """Load a YAML file from config/; return empty dict if missing."""
    path = CONFIG_DIR / name
    if not path.exists():
        return {}
    try:
        with open(path, encoding="utf-8") as fh:
            data = yaml.safe_load(fh)
        return data if isinstance(data, dict) else {}
    except Exception as exc:
        raise RuntimeError(f"Invalid YAML config: {path}") from exc


def _ensure_dirs() -> None:
    """Create runtime directories idempotently."""
    for path in (
        OUTPUT_DIR,
        MEMORY_DIR,
        OUTPUT_DIR / "books",
        OUTPUT_DIR / "traces",
        OUTPUT_DIR / "checkpoints",
        OUTPUT_DIR / "logs",
        MEMORY_DIR / "vectorstore",
        PROJECT_ROOT / "input" / "sources",
    ):
        path.mkdir(parents=True, exist_ok=True)


class Settings(BaseSettings):
    """Environment-driven settings with sensible defaults."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    groq_api_key: str = Field(default="", alias="GROQ_API_KEY")
    groq_large_model: str = Field(default="llama-3.3-70b-versatile", alias="GROQ_LARGE_MODEL")
    groq_small_model: str = Field(default="llama-3.1-8b-instant", alias="GROQ_SMALL_MODEL")
    groq_fast_model: str = Field(default="llama-3.1-8b-instant", alias="GROQ_FAST_MODEL")
    tavily_api_key: str = Field(default="", alias="TAVILY_API_KEY")

    max_retries: int = Field(default=3, alias="MAX_RETRIES")
    chapter_word_target: int = Field(default=2500, alias="CHAPTER_WORD_TARGET")
    request_timeout: int = Field(default=120, alias="REQUEST_TIMEOUT")
    log_level: str = Field(default="INFO", alias="LOG_LEVEL")

    rate_limit_max_wait_sec: int = Field(default=7200, alias="GROQ_RATE_LIMIT_MAX_WAIT_SEC")
    rate_limit_use_fallback: bool = Field(default=True, alias="GROQ_RATE_LIMIT_USE_FALLBACK")
    checkpoint_enabled: bool = Field(default=True, alias="CHECKPOINT_ENABLED")

    book_config_file: str = Field(
        default="book_generation.yaml",
        alias="BOOK_CONFIG_FILE",
        description="Filename under config/ for user book defaults",
    )

    memory_db_path: str = Field(default="", alias="MEMORY_DB_PATH")
    vector_store_path: str = Field(default="", alias="VECTOR_STORE_PATH")

    api_host: str = Field(default="0.0.0.0", alias="API_HOST")
    api_port: int = Field(default=8000, alias="API_PORT")
    ui_port: int = Field(default=8501, alias="UI_PORT")

    @property
    def project_root(self) -> Path:
        return PROJECT_ROOT

    @property
    def output_dir(self) -> Path:
        return OUTPUT_DIR

    @property
    def logs_dir(self) -> Path:
        return OUTPUT_DIR / "logs"

    @property
    def memory_dir(self) -> Path:
        return MEMORY_DIR

    @property
    def prompts_dir(self) -> Path:
        return PROMPTS_DIR

    @property
    def pipeline(self) -> Dict[str, Any]:
        return _load_yaml("pipeline.yaml")

    @property
    def agent_model_map(self) -> Dict[str, str]:
        return self.pipeline.get("agent_models", {})

    def get_model_for_agent(self, agent_name: str) -> str:
        """Resolve LARGE | SMALL | FAST to concrete Groq model id."""
        size = self.agent_model_map.get(agent_name, "LARGE")
        if size == "SMALL":
            return self.groq_small_model
        if size == "FAST":
            return self.groq_fast_model
        return self.groq_large_model

    def pipeline_int(self, *keys: str, default: int) -> int:
        """Nested lookup in pipeline.yaml with int default."""
        node: Any = self.pipeline
        for key in keys:
            if not isinstance(node, dict):
                return default
            node = node.get(key, {})
        return int(node) if isinstance(node, (int, float)) else default

    def pipeline_str(self, *keys: str, default: str) -> str:
        node: Any = self.pipeline
        for key in keys:
            if not isinstance(node, dict):
                return default
            node = node.get(key, {})
        return str(node) if node is not None else default


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Cached settings singleton."""
    _ensure_dirs()
    settings = Settings()
    updates: Dict[str, str] = {}
    if not settings.memory_db_path:
        updates["memory_db_path"] = str(MEMORY_DIR / "aiuthor_memory.db")
    if not settings.vector_store_path:
        updates["vector_store_path"] = str(MEMORY_DIR / "vectorstore")
    if updates:
        settings = settings.model_copy(update=updates)
    return settings


# Backward-compatible module-level config object for legacy imports
class _LegacyConfigProxy:
    """Maps old `config.X` attribute access to Settings."""

    def __getattr__(self, name: str) -> Any:
        s = get_settings()
        mapping = {
            "GROQ_API_KEY": s.groq_api_key,
            "GROQ_LARGE_MODEL": s.groq_large_model,
            "GROQ_SMALL_MODEL": s.groq_small_model,
            "GROQ_FAST_MODEL": s.groq_fast_model,
            "TAVILY_API_KEY": s.tavily_api_key,
            "BASE_DIR": s.project_root,
            "OUTPUT_DIR": s.output_dir,
            "MEMORY_DIR": s.memory_dir,
            "LOGS_DIR": s.logs_dir,
            "MEMORY_DB_PATH": s.memory_db_path,
            "VECTOR_STORE_PATH": s.vector_store_path,
            "MAX_RETRIES": s.max_retries,
            "CHAPTER_WORD_TARGET": s.chapter_word_target,
            "REQUEST_TIMEOUT": s.request_timeout,
            "LOG_LEVEL": s.log_level,
            "RATE_LIMIT_MAX_WAIT_SEC": s.rate_limit_max_wait_sec,
            "RATE_LIMIT_USE_FALLBACK": s.rate_limit_use_fallback,
            "CHECKPOINT_ENABLED": s.checkpoint_enabled,
            "AGENT_MODEL_MAP": s.agent_model_map,
        }
        if name in mapping:
            return mapping[name]
        if name == "get_model_for_agent":
            return s.get_model_for_agent
        raise AttributeError(name)


config = _LegacyConfigProxy()
