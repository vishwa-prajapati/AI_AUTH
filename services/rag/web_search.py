"""Optional Tavily web search for RAG document ingestion."""

from __future__ import annotations

from typing import Any, Dict, List

import httpx
from loguru import logger

from core.config import get_settings
from services.rag.config import get_rag_config


def search_web(query: str) -> List[Dict[str, str]]:
    """
    Return list of {title, url, content} from Tavily.
    Empty list if no API key or request fails.
    """
    settings = get_settings()
    if not settings.tavily_api_key:
        logger.debug("TAVILY_API_KEY not set; skipping web search")
        return []

    cfg = get_rag_config().get("web_search", {})
    max_results = int(cfg.get("max_results", 5))
    depth = cfg.get("search_depth", "basic")

    try:
        resp = httpx.post(
            "https://api.tavily.com/search",
            json={
                "api_key": settings.tavily_api_key.strip(),
                "query": query,
                "max_results": max_results,
                "search_depth": depth,
                "include_answer": False,
            },
            timeout=30.0,
        )
        resp.raise_for_status()
        data = resp.json()
        results: List[Dict[str, str]] = []
        for item in data.get("results", []):
            content = (item.get("content") or "").strip()
            if content:
                results.append({
                    "title": item.get("title", "Web source"),
                    "url": item.get("url", ""),
                    "content": content,
                })
        return results
    except Exception as exc:
        logger.warning("Tavily search failed for '{}': {}", query[:60], exc)
        return []
