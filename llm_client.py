"""
AIuthor LLM Client - Groq API wrapper with observability, retry, and cost tracking
"""
from __future__ import annotations
import re
import time
import json
from typing import Optional, Any

from groq import Groq, RateLimitError
from loguru import logger

from core.config import get_settings
from core.exceptions import RateLimitBudgetExceeded
from models import TokenUsage, PromptLog
from utils.observability import obs_store


def _groq_pricing() -> dict:
    return get_settings().pipeline.get("groq_pricing_per_million", {})

_RETRY_AFTER_RE = re.compile(
    r"try again in (?:(\d+)m)?([\d.]+)s",
    re.IGNORECASE,
)


def _parse_retry_after_seconds(message: str) -> Optional[float]:
    """Parse Groq message like 'try again in 59m25.728s' or 'try again in 12.5s'."""
    m = _RETRY_AFTER_RE.search(message)
    if not m:
        return None
    minutes = int(m.group(1) or 0)
    seconds = float(m.group(2))
    return minutes * 60 + seconds


def _fallback_model(model: str) -> Optional[str]:
    """When primary model is rate-limited, try a model with a separate quota."""
    settings = get_settings()
    if not settings.rate_limit_use_fallback:
        return None
    chain = [
        settings.groq_large_model,
        settings.groq_small_model,
        settings.groq_fast_model,
    ]
    # Decommissioned / duplicate entries — skip
    skip = {"gemma2-9b-it"}
    try:
        idx = chain.index(model)
    except ValueError:
        idx = -1
    for candidate in chain[idx + 1 :]:
        if candidate and candidate not in skip and candidate != model:
            return candidate
    return None


def _shrink_prompt(text: str, max_chars: int = 8000) -> str:
    """Groq 8b tier has ~6k TPM — truncate oversized planner/research prompts."""
    if len(text) > max_chars:
        return text[: max_chars - 60] + "\n\n[... truncated for Groq context limit ...]"
    # If it's already under max_chars but still failed, shrink it aggressively
    target = max(1000, len(text) - 2000)
    return text[: target] + "\n\n[... truncated for Groq context limit ...]"


def _is_request_too_large(exc: Exception) -> bool:
    msg = str(exc).lower()
    return "too large" in msg or "413" in msg or "requested" in msg and "limit" in msg


def _estimate_tokens(*parts: str) -> int:
    """Cheap preflight estimate; Groq counts exactly server-side."""
    chars = sum(len(p or "") for p in parts)
    return max(1, chars // 4)


def _cap_completion_tokens(
    *,
    agent_name: str,
    system_prompt: str,
    user_prompt: str,
    requested_max_tokens: int,
) -> int:
    """Keep request plus completion under the configured token budget."""
    settings = get_settings()
    budget = settings.pipeline_int(
        "generation", "max_request_tokens_free_tier", default=5500
    )
    floor = settings.pipeline_int("generation", "min_completion_tokens", default=512)
    prompt_estimate = _estimate_tokens(system_prompt, user_prompt)
    available = max(floor, budget - prompt_estimate)
    # Llama 3.1 8B context TPM limit is 6000
    hard_limit = 5800 - prompt_estimate
    available = min(available, hard_limit)
    capped = min(requested_max_tokens, available)
    if capped < requested_max_tokens:
        logger.warning(
            f"[{agent_name}] Capping max_tokens {requested_max_tokens} -> {capped} "
            f"(~{prompt_estimate} prompt tokens, budget {budget})"
        )
    return capped


def _calc_cost(model: str, prompt_tokens: int, completion_tokens: int) -> float:
    pricing = _groq_pricing().get(model, {"input": 0.59, "output": 0.79})
    return (prompt_tokens * pricing["input"] + completion_tokens * pricing["output"]) / 1_000_000


class GroqClient:
    """Thread-safe Groq client with full observability."""

    def __init__(self) -> None:
        settings = get_settings()
        if not settings.groq_api_key:
            raise ValueError("GROQ_API_KEY is not configured")
        self._api_keys = [k.strip() for k in settings.groq_api_key.split(",") if k.strip()]
        self._current_key_idx = 0
        self._client = Groq(api_key=self._api_keys[self._current_key_idx])
        self._settings = settings

    def _rotate_key(self) -> bool:
        if self._current_key_idx + 1 < len(self._api_keys):
            self._current_key_idx += 1
            self._client = Groq(api_key=self._api_keys[self._current_key_idx])
            logger.warning(f"Rotated to API key index {self._current_key_idx}")
            return True
        return False

    def chat(
        self,
        *,
        run_id: str,
        agent_name: str,
        system_prompt: str,
        user_prompt: str,
        model: Optional[str] = None,
        temperature: float = 0.7,
        max_tokens: int = 4096,
        response_format: Optional[dict] = None,
        json_mode: bool = False,
    ) -> tuple[str, TokenUsage]:
        """
        Call Groq chat completion. Returns (response_text, token_usage).
        Automatically logs to observability store.
        """
        if model is None:
            model = self._settings.get_model_for_agent(agent_name)

        max_tokens = _cap_completion_tokens(
            agent_name=agent_name,
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            requested_max_tokens=max_tokens,
        )

        kwargs: dict[str, Any] = {
            "model": model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        if json_mode:
            kwargs["response_format"] = {"type": "json_object"}

        current_model = model
        kwargs["model"] = current_model
        max_attempts = max(self._settings.max_retries + 2, 5)
        used_fallback = False

        for attempt in range(1, max_attempts + 1):
            t0 = time.time()
            logger.debug(
                f"[{agent_name}] Calling {current_model} | ~{len(user_prompt)//4} tokens est."
            )

            try:
                response = self._client.chat.completions.create(**kwargs)
            except RateLimitError as e:
                err_msg = str(e)
                wait_s = _parse_retry_after_seconds(err_msg)

                if not used_fallback:
                    fb = _fallback_model(current_model)
                    if fb and fb != current_model:
                        logger.warning(
                            f"[{agent_name}] Rate limited on {current_model}; "
                            f"falling back to {fb}"
                        )
                        current_model = fb
                        kwargs["model"] = current_model
                        used_fallback = True
                        continue

                # Try next API key immediately on rate limit (aggressive strategy)
                if self._rotate_key():
                    logger.warning(
                        f"[{agent_name}] Rate limited on key {self._current_key_idx - 1}; "
                        f"trying next API key (index {self._current_key_idx})"
                    )
                    continue

                # All keys exhausted; check if we should wait or give up
                if wait_s is None:
                    wait_s = min(30 * attempt, 120)

                if wait_s > self._settings.rate_limit_max_wait_sec:
                    minutes = wait_s / 60
                    raise RateLimitBudgetExceeded(
                        f"Groq daily/token limit hit for `{current_model}` on all {len(self._api_keys)} keys. "
                        f"API says retry in ~{minutes:.0f} minutes. "
                        f"Options: wait and run with `--resume {run_id}`, upgrade Groq tier, "
                        f"or set GROQ_LARGE_MODEL=llama-3.1-8b-instant in .env. "
                        f"Details: {err_msg}"
                    ) from e

                logger.warning(
                    f"[{agent_name}] Rate limited on all keys ({current_model}); "
                    f"waiting {wait_s:.0f}s (attempt {attempt}/{max_attempts})"
                )
                time.sleep(wait_s)
                continue

            except Exception as e:
                if _is_request_too_large(e):
                    user_prompt = _shrink_prompt(user_prompt)
                    kwargs["messages"][1]["content"] = user_prompt
                    kwargs["max_tokens"] = _cap_completion_tokens(
                        agent_name=agent_name,
                        system_prompt=system_prompt,
                        user_prompt=user_prompt,
                        requested_max_tokens=max_tokens,
                    )
                    logger.warning(
                        f"[{agent_name}] Request too large for {current_model}; "
                        "retrying with reduced request"
                    )
                    continue
                if attempt >= max_attempts:
                    raise
                backoff = min(4 * (2 ** (attempt - 1)), 60)
                logger.warning(
                    f"[{agent_name}] Request failed ({e}); retry in {backoff}s"
                )
                time.sleep(backoff)
                continue

            elapsed = time.time() - t0
            usage = response.usage
            token_usage = TokenUsage(
                prompt_tokens=usage.prompt_tokens,
                completion_tokens=usage.completion_tokens,
                total_tokens=usage.total_tokens,
                model=current_model,
                cost_usd=_calc_cost(
                    current_model, usage.prompt_tokens, usage.completion_tokens
                ),
            )

            text = response.choices[0].message.content or ""

            logger.info(
                f"[{agent_name}] {current_model} | {token_usage.total_tokens} tokens "
                f"(${token_usage.cost_usd:.4f}) | {elapsed:.1f}s"
            )

            prompt_log = PromptLog(
                run_id=run_id,
                agent_name=agent_name,
                model=current_model,
                system_prompt=system_prompt,
                user_prompt=user_prompt[:2000] + ("..." if len(user_prompt) > 2000 else ""),
                response=text[:2000] + ("..." if len(text) > 2000 else ""),
                token_usage=token_usage,
            )
            obs_store.add_prompt_log(run_id, prompt_log)

            return text, token_usage

        raise RuntimeError(f"[{agent_name}] Exhausted {max_attempts} attempts")

    def chat_json(
        self,
        *,
        run_id: str,
        agent_name: str,
        system_prompt: str,
        user_prompt: str,
        model: Optional[str] = None,
        temperature: float = 0.3,
        max_tokens: int = 4096,
    ) -> tuple[dict, TokenUsage]:
        """Chat that enforces JSON output and parses it."""
        text, usage = self.chat(
            run_id=run_id,
            agent_name=agent_name,
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            model=model,
            temperature=temperature,
            max_tokens=max_tokens,
            json_mode=True,
        )
        clean = text.strip()
        if clean.startswith("```"):
            clean = clean.split("```")[1]
            if clean.startswith("json"):
                clean = clean[4:]
        clean = clean.strip()

        try:
            parsed = json.loads(clean)
        except json.JSONDecodeError as e:
            logger.error(f"JSON parse error for {agent_name}: {e}\nRaw: {clean[:500]}")
            raise

        return parsed, usage


# Singleton
llm = GroqClient()
