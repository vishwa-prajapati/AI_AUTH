# AIuthor Memory Schema

## Overview

Per-run SQLite database at `memory/aiuthor_memory.db`.
Each book run gets isolated tables suffixed with the run UUID
(hyphens replaced with underscores) to prevent cross-run contamination.

## Table: facts_{run_id}

### Schema

```sql
CREATE TABLE IF NOT EXISTS facts_{run_id} (
    fact_id TEXT PRIMARY KEY,
    claim TEXT NOT NULL,
    source TEXT,
    chapter_ref TEXT,
    verified INTEGER DEFAULT 0,
    confidence REAL DEFAULT 1.0,
    citations TEXT DEFAULT '[]',
    created_at TEXT
);
```

### Example record

```json
{
  "fact_id": "fact_a1b2c3d4",
  "claim": "The average American household carries $6,194 in credit card debt.",
  "source": "web_search:federalreserve.gov",
  "chapter_ref": "ch_03",
  "verified": 1,
  "confidence": 0.9,
  "citations": ["[1] Federal Reserve Consumer Credit report, 2023"],
  "created_at": "2026-05-29T04:12:33Z"
}
```

### I/O contract

- **Writer**: reads facts via `get_context_for_chapter()` to avoid contradicting prior claims
- **FactChecker**: reads `get_facts(chapter_ref)`; calls `mark_fact_verified()`
- **MemoryKeeper**: writes `add_fact()` after each chapter

## Table: concepts_{run_id}

### Schema

```sql
CREATE TABLE IF NOT EXISTS concepts_{run_id} (
    concept_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    definition TEXT,
    first_introduced TEXT,
    appearances TEXT DEFAULT '[]',
    related_concepts TEXT DEFAULT '[]',
    created_at TEXT
);
```

### Example record

```json
{
  "concept_id": "concept_emergency_fund",
  "name": "Emergency fund",
  "definition": "Cash reserve covering 3–6 months of essential expenses for unexpected events.",
  "first_introduced": "ch_02",
  "appearances": ["ch_02", "ch_05", "ch_08"],
  "related_concepts": ["liquidity", "high-yield savings"],
  "created_at": "2026-05-29T04:15:00Z"
}
```

### I/O contract

- **Writer / Researcher**: read via memory context
- **MemoryKeeper**: writes `add_concept()`; updates appearances per chapter

## Table: characters_{run_id}

### Schema

```sql
CREATE TABLE IF NOT EXISTS characters_{run_id} (
    character_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    description TEXT,
    traits TEXT DEFAULT '[]',
    arc TEXT DEFAULT '',
    first_introduced TEXT,
    appearances TEXT DEFAULT '[]',
    key_quotes TEXT DEFAULT '[]',
    created_at TEXT
);
```

### Example record (fiction)

```json
{
  "character_id": "char_maya",
  "name": "Maya Chen",
  "description": "Night-shift nurse who trades connection for safety.",
  "traits": ["guarded", "observant", "dry humor"],
  "arc": "Learns to accept vulnerability",
  "first_introduced": "ch_01",
  "appearances": ["ch_01", "ch_03", "ch_05"],
  "key_quotes": ["Some doors only open when you stop knocking."],
  "created_at": "2026-05-29T05:00:00Z"
}
```

### I/O contract

- **Writer**: reads character bible for consistency
- **MemoryKeeper**: writes new characters and trait updates

## Table: callbacks_{run_id}

### Schema

```sql
CREATE TABLE IF NOT EXISTS callbacks_{run_id} (
    callback_id TEXT PRIMARY KEY,
    source_chapter TEXT,
    target_chapter TEXT,
    reference_text TEXT,
    callback_text TEXT,
    type TEXT,
    created_at TEXT
);
```

### Example record

```json
{
  "callback_id": "cb_001",
  "source_chapter": "ch_02",
  "target_chapter": "ch_07",
  "reference_text": "the jar labeled 'freedom' on the kitchen shelf",
  "callback_text": "",
  "type": "foreshadow",
  "created_at": "2026-05-29T04:20:00Z"
}
```

### I/O contract

- **Writer**: plants callbacks from outline opportunities
- **MemoryKeeper**: registers foreshadowing; **Evaluator** verifies echo in target chapter

## Table: glossary_{run_id}

### Schema

```sql
CREATE TABLE IF NOT EXISTS glossary_{run_id} (
    term TEXT PRIMARY KEY,
    definition TEXT,
    chapter_first_used TEXT,
    tonality_definitions TEXT DEFAULT '{}'
);
```

### Example record

```json
{
  "term": "Roth IRA",
  "definition": "Individual retirement account funded with after-tax dollars; qualified withdrawals are tax-free.",
  "chapter_first_used": "ch_04",
  "tonality_definitions": "{}"
}
```

### I/O contract

- **Writer**: introduces terms; **MemoryKeeper** writes entries
- **Assembler**: reads glossary for back matter

## Table: chapter_summaries_{run_id}

### Schema

```sql
CREATE TABLE IF NOT EXISTS chapter_summaries_{run_id} (
    chapter_id TEXT PRIMARY KEY,
    summary TEXT,
    order_index INTEGER,
    updated_at TEXT
);
```

### Example record

```json
{
  "chapter_id": "ch_03",
  "summary": "Chapter 3 explains debt snowball vs avalanche methods, walks through a $12k payoff scenario, and introduces the psychological win of small victories. Plants callback to the 'freedom jar' for Chapter 7.",
  "order_index": 3,
  "updated_at": "2026-05-29T04:25:00Z"
}
```

### I/O contract

- **MemoryKeeper**: writes 150–200 word LLM summary after each chapter
- **Writer / Researcher**: reads prior summaries via `get_context_for_chapter()`

## Table: decision_log_{run_id}

### Schema

```sql
CREATE TABLE IF NOT EXISTS decision_log_{run_id} (
    decision_id TEXT PRIMARY KEY,
    agent TEXT,
    decision TEXT,
    rationale TEXT,
    alternatives TEXT DEFAULT '[]',
    impact TEXT,
    timestamp TEXT
);
```

### Example record

```json
{
  "decision_id": "dec_042",
  "agent": "planner",
  "decision": "Split investing basics across Ch4 and Ch5",
  "rationale": "2500-word target requires depth without overwhelming Ch4",
  "alternatives": ["Single mega-chapter on investing"],
  "impact": "Clearer pacing for beginner readers",
  "timestamp": "2026-05-29T04:00:00Z"
}
```

### I/O contract

- **All agents**: may append via `memory.log_decision()`
- **Assembler / Evaluator**: audit trail for rubric review

## Table: tonality_fingerprint_{run_id}

### Schema

```sql
CREATE TABLE IF NOT EXISTS tonality_fingerprint_{run_id} (
    id INTEGER PRIMARY KEY,
    data TEXT
);
```

### Example record

```json
{
  "tonality": "conversational",
  "sentence_rhythm": "mix of 8–15 word and 20+ word sentences",
  "vocabulary_level": "grade 8–10, minimal jargon",
  "rhetorical_devices": ["direct address", "rhetorical questions", "anecdote openers"],
  "avoid_patterns": ["Furthermore", "In conclusion", "leverage"]
}
```

### I/O contract

- **TonalityCalibrator**: writes fingerprint after sample chapters
- **Writer / Humanizer**: optional reference for tone consistency
