# AIuthor — Architecture Document

## Agent Topology

Orchestration pattern: **DAG orchestrator-worker**.

```
UserBrief
    │
    ▼
┌─────────────────────────────────────────────────────────────────┐
│  ORCHESTRATOR (orchestrator/orchestrator.py)                    │
│                                                                 │
│  [Planner] ──► [Researcher × N chapters, sequential]           │
│                     │                                           │
│                     ▼ (per chapter, sequential)                 │
│              [Writer] ──► [Humanizer] ──► [Editor]              │
│                                              │                  │
│                                    [FactChecker]                │
│                                              │                  │
│                                    [MemoryKeeper] ──► SQLite DB │
│                                                                 │
│  (after all chapters)                                           │
│  [TonalityCalibrator] ──► preference_pairs_{tone}.json          │
│         │                                                       │
│  [Assembler] ──► FrontMatter + BackMatter                       │
│         │                                                       │
│  [Evaluator] ──► EvalReport                                     │
│         │                                                       │
│  [BookBuilder] ──► .pdf + .docx + .txt                          │
└─────────────────────────────────────────────────────────────────┘
```

## Memory Stores

| Store | Technology | Purpose | Scope |
|-------|-----------|---------|-------|
| Facts | SQLite `facts_{run_id}` | Grounded claims per chapter | Per run |
| Concepts | SQLite `concepts_{run_id}` | Domain terms + definitions | Per run |
| Characters | SQLite `characters_{run_id}` | Fiction character bible | Per run |
| Callbacks | SQLite `callbacks_{run_id}` | Foreshadow/echo index | Per run |
| Glossary | SQLite `glossary_{run_id}` | Terms for back matter | Per run |
| Chapter summaries | SQLite `chapter_summaries_{run_id}` | Cross-chapter context | Per run |
| Decision log | SQLite `decision_log_{run_id}` | Agent decision audit trail | Per run |
| Tonality fingerprint | SQLite `tonality_fingerprint_{run_id}` | DPO/RLHF fingerprint | Per run |
| Vector store | ChromaDB + BM25 | RAG chunks per chapter namespace | Per run/chapter |

## Data Flow

```
UserBrief → Planner → BookOutline (JSON)
BookOutline.chapters[i].research_queries → Researcher → ResearchResult[]
ResearchResult[] + MemoryContext → Writer → ChapterDraft (prose)
ChapterDraft → Humanizer → humanized prose
humanized prose → Editor → edited prose + edit_notes[]
edited prose + ResearchResult[] → FactChecker → fc_report (JSON)
fc_report.flagged_claims → inline softening in edited prose
edited prose → MemoryKeeper → (facts, concepts, chars, callbacks, glossary) → SQLite
(after all chapters) → TonalityCalibrator → TonalityFingerprint + preference_pairs[]
BookOutline + all chapters + MemoryManager → Assembler → FrontMatter + BackMatter
FrontMatter + chapters[] + BackMatter → Evaluator → EvalReport
FullBook + EvalReport → BookBuilder → .pdf + .docx
```

## Failure Paths

| Failure | Detection | Recovery |
|---------|-----------|----------|
| LLM rate limit | `RateLimitBudgetExceeded` exception | Checkpoint saved; `--resume {run_id}` resumes from last completed chapter |
| Malformed JSON from agent | `json.JSONDecodeError` in `llm.chat_json` | Retry up to `MAX_RETRIES`; fallback to empty model on exhaustion |
| Chapter under word target | Word count check post-edit | Retry writer once with explicit expansion instruction |
| Assembler thin back matter | Character count check per section | Targeted retry for only the thin sections |
| FactChecker can't verify | Abstention rule | Claim marked `abstained`; softening suggestion applied to prose |
| RAG no results | Empty retrieval list | Researcher switches to abstain mode; no fabricated facts |
| Writer output empty | `len(text.strip()) == 0` | Exception raised; orchestrator logs and uses research-only summary as fallback |

## Observability

Every run produces under `output/traces/{run_id}/`:

- `agent_trace.json` — start/end timestamps, status, duration per agent call
- `prompt_log.json` — full system + user prompt for every LLM call
- `memory_io.json` — every SQLite read/write and RAG retrieve/ingest
- `token_cost_ledger.json` — tokens and cost per agent and per model
- `eval_report.json` — scores across all 5 rubric dimensions
- `preference_pairs_{tonality}.json` — DPO training pairs from TonalityCalibrator
