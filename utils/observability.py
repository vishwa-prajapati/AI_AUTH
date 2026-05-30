"""
AIuthor Observability Store - In-memory + disk persistence for traces, logs, ledgers
"""
from __future__ import annotations
import json
from pathlib import Path
from datetime import datetime
from typing import Optional
from collections import defaultdict

from loguru import logger
from models import (
    AgentTrace, PromptLog, MemoryIOLog, RunObservability,
    TokenUsage, AgentStatus
)
from core.config import get_settings


class ObservabilityStore:
    """
    Central store for all run observability data.
    Keyed by run_id. Persists to JSON on demand.
    """
    def __init__(self):
        self._runs: dict[str, RunObservability] = {}

    def init_run(self, run_id: str) -> RunObservability:
        obs = RunObservability(run_id=run_id)
        self._runs[run_id] = obs
        return obs

    def get_run(self, run_id: str) -> RunObservability:
        if run_id not in self._runs:
            self._runs[run_id] = RunObservability(run_id=run_id)
        return self._runs[run_id]

    def add_agent_trace(self, run_id: str, trace: AgentTrace):
        self.get_run(run_id).agent_traces.append(trace)

    def add_prompt_log(self, run_id: str, log: PromptLog):
        run = self.get_run(run_id)
        run.prompt_logs.append(log)
        run.total_tokens += log.token_usage.total_tokens
        run.total_cost_usd += log.token_usage.cost_usd

    def add_memory_io(self, run_id: str, log: MemoryIOLog):
        self.get_run(run_id).memory_io_logs.append(log)

    def update_trace(
        self,
        run_id: str,
        trace_id: str,
        status: AgentStatus,
        output_summary: str = "",
        error: Optional[str] = None,
        duration_seconds: float = 0.0,
        token_usage: Optional[TokenUsage] = None,
    ):
        run = self.get_run(run_id)
        for trace in run.agent_traces:
            if trace.trace_id == trace_id:
                trace.status = status
                trace.completed_at = datetime.utcnow()
                trace.output_summary = output_summary
                trace.duration_seconds = duration_seconds
                if error:
                    trace.error = error
                if token_usage:
                    trace.token_usage = token_usage
                break

    def persist(self, run_id: str):
        """Save full observability bundle to disk."""
        run = self.get_run(run_id)
        out_dir = get_settings().output_dir / "traces" / run_id
        out_dir.mkdir(parents=True, exist_ok=True)

        # Agent trace
        with open(out_dir / "agent_trace.json", "w") as f:
            json.dump(
                [t.model_dump(mode="json") for t in run.agent_traces],
                f, indent=2, default=str
            )

        # Prompt log
        with open(out_dir / "prompt_log.json", "w") as f:
            json.dump(
                [p.model_dump(mode="json") for p in run.prompt_logs],
                f, indent=2, default=str
            )

        # Memory I/O
        with open(out_dir / "memory_io.json", "w") as f:
            json.dump(
                [m.model_dump(mode="json") for m in run.memory_io_logs],
                f, indent=2, default=str
            )

        # Token & cost ledger
        ledger = {
            "run_id": run_id,
            "total_tokens": run.total_tokens,
            "total_cost_usd": round(run.total_cost_usd, 6),
            "total_duration_seconds": run.total_duration_seconds,
            "per_agent": self._per_agent_summary(run),
            "per_model": self._per_model_summary(run),
            "generated_at": datetime.utcnow().isoformat(),
        }
        with open(out_dir / "token_cost_ledger.json", "w") as f:
            json.dump(ledger, f, indent=2)

        logger.info(f"Observability persisted → {out_dir}")
        return str(out_dir)

    def _per_agent_summary(self, run: RunObservability) -> dict:
        summary: dict[str, dict] = defaultdict(lambda: {"tokens": 0, "cost": 0.0, "calls": 0})
        for pl in run.prompt_logs:
            summary[pl.agent_name]["tokens"] += pl.token_usage.total_tokens
            summary[pl.agent_name]["cost"] += pl.token_usage.cost_usd
            summary[pl.agent_name]["calls"] += 1
        return dict(summary)

    def _per_model_summary(self, run: RunObservability) -> dict:
        summary: dict[str, dict] = defaultdict(lambda: {"tokens": 0, "cost": 0.0, "calls": 0})
        for pl in run.prompt_logs:
            summary[pl.model]["tokens"] += pl.token_usage.total_tokens
            summary[pl.model]["cost"] += pl.token_usage.cost_usd
            summary[pl.model]["calls"] += 1
        return dict(summary)

    def summary(self, run_id: str) -> dict:
        run = self.get_run(run_id)
        return {
            "run_id": run_id,
            "total_tokens": run.total_tokens,
            "total_cost_usd": round(run.total_cost_usd, 6),
            "prompt_log_count": len(run.prompt_logs),
            "agent_trace_count": len(run.agent_traces),
            "memory_io_count": len(run.memory_io_logs),
        }


# Singleton
obs_store = ObservabilityStore()