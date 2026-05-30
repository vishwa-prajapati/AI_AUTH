# AIuthor — Design Decisions Log

## Decision 1: Groq + Llama models instead of Anthropic Claude

**Decision**: Use Groq API (llama-3.3-70b-versatile / llama-3.1-8b-instant)

**Rationale**: Groq's inference speed (500+ tokens/sec) dramatically reduces
wall-clock time for a 10-chapter book. A full Test A run completes in ~27 minutes
vs estimated 2+ hours on Claude at standard throughput. For a 3-day assessment
under time pressure, latency is a practical constraint.

**Trade-off**: Llama 70b has weaker instruction following than Claude Sonnet for
complex structured outputs. Mitigation: JSON mode enforced on every structured
call; fallback to empty model on parse failure.

**Graduation path**: Switch writer/humanizer to Claude 3.5 Sonnet for production;
keep Llama 8b for extraction tasks (researcher, fact-checker, memory-keeper)
where cost matters and the task is mechanical.

## Decision 2: SQLite for memory (not Redis or Postgres)

**Decision**: SQLite with UUID-suffixed tables per run

**Rationale**: Zero-infrastructure deployment. The assessment requires
"one-command runnable" — SQLite needs no server. UUID-suffix isolation
provides per-run safety without a separate schema-per-run migration overhead.

**Trade-off**: No concurrent multi-run support (SQLite WAL mode helps but
doesn't fully solve it). Not suitable for horizontal scaling.

**Graduation path**: Replace with Postgres (one schema per run) when moving
to a multi-tenant hosted service.

## Decision 3: Sequential chapter writing (not parallel)

**Decision**: Chapters written one at a time, MemoryKeeper runs after each

**Rationale**: Each chapter needs the accumulated memory of all prior chapters
to honour callbacks, not contradict established facts, and develop characters
consistently. Parallel writing would require a memory-merge step and risk
contradictions.

**Trade-off**: Wall-clock time scales linearly with chapter count.

**Mitigation**: Checkpoint/resume means a rate-limit interruption doesn't
restart the entire run.

## Decision 4: DAG orchestrator-worker (not event-driven)

**Decision**: Explicit DAG with orchestrator calling workers in order

**Rationale**: The pipeline is deterministic and linear per chapter.
Event-driven would add complexity (message broker, dead-letter queues)
without benefit for a single-tenant sequential workload.

**Trade-off**: The orchestrator is a single point of failure.

**Mitigation**: Typed domain exceptions (`RateLimitBudgetExceeded`) allow
clean state capture before exit.

## Decision 5: Researcher runs before Writer (not interleaved)

**Decision**: All research completed for all chapters before any writing begins

**Rationale**: Research results are saved to checkpoint. If the run is
interrupted mid-writing, the research doesn't need to be repeated.
Also allows the Researcher to take a "book-wide" view of what topics
need grounding vs narrow per-chapter view.

**Trade-off**: Research for Chapter 10 happens before Chapter 1 is written,
so the researcher can't know what Chapter 1 established.

## Decision 6: Citation-or-Soften rule for Researcher

**Decision**: If a claim can't be grounded in retrieved sources, soften it
("research suggests") rather than fabricating a citation

**Rationale**: The assessment explicitly forbids fabricated references implying
real works. Abstention on unverifiable specifics is safer than a hallucinated
"Smith et al. (2019) found..."

**Trade-off**: May produce hedged prose that reads less authoritative.

**Mitigation**: Academic tonality explicitly permits hedged language; other
tonalities (Conversational, Motivational) benefit from de-jargoned hedges.

## Decision 7: Temperature per agent

**Decision**: Writer=0.75, Humanizer=0.7, Editor=0.4, FactChecker=0.1,
MemoryKeeper=0.2, Planner=0.5, Assembler=0.6

**Rationale**: Creative tasks (writer, humanizer) need variance to avoid
repetitive prose patterns. Extraction and verification tasks (fact-checker,
memory-keeper) need near-determinism. Editor sits between — creative enough
to fix prose but not enough to change it.

## Decision 8: ChromaDB + BM25 hybrid (not dense-only)

**Decision**: α=0.65 dense + 0.35 BM25 hybrid retrieval

**Rationale**: BM25 is superior for exact technical term matching
(ticker symbols, specific statistics, named frameworks). Dense retrieval
is superior for semantic similarity. Personal finance content has both:
named concepts ("401(k)", "Roth IRA") and semantic relationships
("building wealth" ≈ "growing net worth").

**Trade-off**: BM25 index must be rebuilt in-memory on each cold start.
Mitigated by ChromaDB persistence for the dense component.

## Decision 9: Tonality injection at every agent, not just Writer

**Decision**: tonality_spec injected into Writer, Humanizer, Editor, Assembler

**Rationale**: If only the Writer receives tonality, the Humanizer may
neutralise it during rewriting. If Assembler doesn't receive it,
front/back matter defaults to a different register. Tonality must cascade
as a first-class parameter through every surface.

## Decision 10: Prompts in YAML, never hardcoded in Python

**Decision**: All agent prompts live in `prompts/instructions.yaml`

**Rationale**: Prompts are the product's core IP and need to be iterable
without touching Python files, triggering deploys, or requiring engineering
access. The YAML file is the single source of truth — editable by
a prompt engineer who doesn't write code.

**Trade-off**: Format-injection variables (e.g. `{tonality_spec}`) must be
kept in sync between the YAML and the Python `str.format()` calls.

**Mitigation**: `prompts/agent_metadata.yaml` documents all expected variables
per prompt.
