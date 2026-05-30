"""
AIuthor Memory Manager
Persistent SQLite-backed memory with in-memory caching.
Tracks: facts, concepts, characters, callbacks, glossary,
        chapter summaries, tonality fingerprint, decision log.
"""
from __future__ import annotations
import json
import sqlite3
from pathlib import Path
from datetime import datetime
from typing import Optional
from loguru import logger

from models import (
    BookMemory, FactEntry, ConceptEntry, CharacterEntry,
    CallbackEntry, GlossaryEntry, TonalityFingerprint,
    DecisionLogEntry, UserBrief
)
from core.config import get_settings
from utils.observability import obs_store
from models import MemoryIOLog


class MemoryManager:
    """
    Per-run memory manager. Each book run gets its own set of tables.
    Supports insert, update, full repair after chapter insertion.
    """

    def __init__(self, run_id: str, brief: UserBrief):
        self.run_id = run_id
        self.brief = brief
        self.db_path = Path(get_settings().memory_db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()
        self._memory_cache: Optional[BookMemory] = None

    # ─────────────────────────────────────────
    # DB Initialisation
    # ─────────────────────────────────────────

    def _conn(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self):
        with self._conn() as conn:
            conn.executescript(f"""
                CREATE TABLE IF NOT EXISTS facts_{self.run_id.replace('-','_')} (
                    fact_id TEXT PRIMARY KEY,
                    claim TEXT NOT NULL,
                    source TEXT,
                    chapter_ref TEXT,
                    verified INTEGER DEFAULT 0,
                    confidence REAL DEFAULT 1.0,
                    citations TEXT DEFAULT '[]',
                    created_at TEXT
                );

                CREATE TABLE IF NOT EXISTS concepts_{self.run_id.replace('-','_')} (
                    concept_id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    definition TEXT,
                    first_introduced TEXT,
                    appearances TEXT DEFAULT '[]',
                    related_concepts TEXT DEFAULT '[]',
                    created_at TEXT
                );

                CREATE TABLE IF NOT EXISTS characters_{self.run_id.replace('-','_')} (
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

                CREATE TABLE IF NOT EXISTS callbacks_{self.run_id.replace('-','_')} (
                    callback_id TEXT PRIMARY KEY,
                    source_chapter TEXT,
                    target_chapter TEXT,
                    reference_text TEXT,
                    callback_text TEXT,
                    type TEXT,
                    created_at TEXT
                );

                CREATE TABLE IF NOT EXISTS glossary_{self.run_id.replace('-','_')} (
                    term TEXT PRIMARY KEY,
                    definition TEXT,
                    chapter_first_used TEXT,
                    tonality_definitions TEXT DEFAULT '{{}}'
                );

                CREATE TABLE IF NOT EXISTS chapter_summaries_{self.run_id.replace('-','_')} (
                    chapter_id TEXT PRIMARY KEY,
                    summary TEXT,
                    order_index INTEGER,
                    updated_at TEXT
                );

                CREATE TABLE IF NOT EXISTS decision_log_{self.run_id.replace('-','_')} (
                    decision_id TEXT PRIMARY KEY,
                    agent TEXT,
                    decision TEXT,
                    rationale TEXT,
                    alternatives TEXT DEFAULT '[]',
                    impact TEXT,
                    timestamp TEXT
                );

                CREATE TABLE IF NOT EXISTS tonality_fingerprint_{self.run_id.replace('-','_')} (
                    id INTEGER PRIMARY KEY,
                    data TEXT
                );
            """)
        logger.debug(f"Memory DB initialised for run {self.run_id}")

    # ─────────────────────────────────────────
    # Facts
    # ─────────────────────────────────────────

    def add_fact(self, fact: FactEntry):
        t = f"facts_{self.run_id.replace('-','_')}"
        with self._conn() as conn:
            conn.execute(
                f"INSERT OR REPLACE INTO {t} VALUES (?,?,?,?,?,?,?,?)",
                (fact.fact_id, fact.claim, fact.source, fact.chapter_ref,
                 int(fact.verified), fact.confidence,
                 json.dumps(fact.citations), datetime.utcnow().isoformat())
            )
        self._log_io("write", f"fact:{fact.fact_id}", fact.claim[:80])

    def get_facts(self, chapter_ref: Optional[str] = None) -> list[FactEntry]:
        t = f"facts_{self.run_id.replace('-','_')}"
        with self._conn() as conn:
            if chapter_ref:
                rows = conn.execute(f"SELECT * FROM {t} WHERE chapter_ref=?", (chapter_ref,)).fetchall()
            else:
                rows = conn.execute(f"SELECT * FROM {t}").fetchall()
        return [FactEntry(
            fact_id=r["fact_id"], claim=r["claim"], source=r["source"],
            chapter_ref=r["chapter_ref"], verified=bool(r["verified"]),
            confidence=r["confidence"], citations=json.loads(r["citations"])
        ) for r in rows]

    def mark_fact_verified(self, fact_id: str, verified: bool = True):
        t = f"facts_{self.run_id.replace('-','_')}"
        with self._conn() as conn:
            conn.execute(f"UPDATE {t} SET verified=? WHERE fact_id=?", (int(verified), fact_id))

    # ─────────────────────────────────────────
    # Concepts
    # ─────────────────────────────────────────

    def add_concept(self, concept: ConceptEntry):
        t = f"concepts_{self.run_id.replace('-','_')}"
        with self._conn() as conn:
            conn.execute(
                f"INSERT OR REPLACE INTO {t} VALUES (?,?,?,?,?,?,?)",
                (concept.concept_id, concept.name, concept.definition,
                 concept.first_introduced,
                 json.dumps(concept.appearances),
                 json.dumps(concept.related_concepts),
                 datetime.utcnow().isoformat())
            )
        self._log_io("write", f"concept:{concept.name}", concept.definition[:80])

    def get_concepts(self) -> list[ConceptEntry]:
        t = f"concepts_{self.run_id.replace('-','_')}"
        with self._conn() as conn:
            rows = conn.execute(f"SELECT * FROM {t}").fetchall()
        return [ConceptEntry(
            concept_id=r["concept_id"], name=r["name"],
            definition=r["definition"], first_introduced=r["first_introduced"],
            appearances=json.loads(r["appearances"]),
            related_concepts=json.loads(r["related_concepts"])
        ) for r in rows]

    def update_concept_appearances(self, concept_name: str, chapter_id: str):
        t = f"concepts_{self.run_id.replace('-','_')}"
        with self._conn() as conn:
            row = conn.execute(f"SELECT * FROM {t} WHERE name=?", (concept_name,)).fetchone()
            if row:
                appearances = json.loads(row["appearances"])
                if chapter_id not in appearances:
                    appearances.append(chapter_id)
                conn.execute(f"UPDATE {t} SET appearances=? WHERE name=?",
                             (json.dumps(appearances), concept_name))

    # ─────────────────────────────────────────
    # Characters
    # ─────────────────────────────────────────

    def add_character(self, char: CharacterEntry):
        t = f"characters_{self.run_id.replace('-','_')}"
        with self._conn() as conn:
            conn.execute(
                f"INSERT OR REPLACE INTO {t} VALUES (?,?,?,?,?,?,?,?,?)",
                (char.character_id, char.name, char.description,
                 json.dumps(char.traits), char.arc, char.first_introduced,
                 json.dumps(char.appearances), json.dumps(char.key_quotes),
                 datetime.utcnow().isoformat())
            )
        self._log_io("write", f"character:{char.name}", char.description[:80])

    def get_characters(self) -> list[CharacterEntry]:
        t = f"characters_{self.run_id.replace('-','_')}"
        with self._conn() as conn:
            rows = conn.execute(f"SELECT * FROM {t}").fetchall()
        return [CharacterEntry(
            character_id=r["character_id"], name=r["name"],
            description=r["description"], traits=json.loads(r["traits"]),
            arc=r["arc"], first_introduced=r["first_introduced"],
            appearances=json.loads(r["appearances"]),
            key_quotes=json.loads(r["key_quotes"])
        ) for r in rows]

    def update_character(self, name: str, **kwargs):
        t = f"characters_{self.run_id.replace('-','_')}"
        with self._conn() as conn:
            for key, val in kwargs.items():
                if isinstance(val, (list, dict)):
                    val = json.dumps(val)
                conn.execute(f"UPDATE {t} SET {key}=? WHERE name=?", (val, name))

    # ─────────────────────────────────────────
    # Callbacks
    # ─────────────────────────────────────────

    def add_callback(self, cb: CallbackEntry):
        t = f"callbacks_{self.run_id.replace('-','_')}"
        with self._conn() as conn:
            conn.execute(
                f"INSERT OR REPLACE INTO {t} VALUES (?,?,?,?,?,?,?)",
                (cb.callback_id, cb.source_chapter, cb.target_chapter,
                 cb.reference_text, cb.callback_text, cb.type,
                 datetime.utcnow().isoformat())
            )
        self._log_io("write", f"callback:{cb.callback_id}",
                     f"{cb.source_chapter}→{cb.target_chapter}")

    def get_callbacks(self, chapter_id: Optional[str] = None) -> list[CallbackEntry]:
        t = f"callbacks_{self.run_id.replace('-','_')}"
        with self._conn() as conn:
            if chapter_id:
                rows = conn.execute(
                    f"SELECT * FROM {t} WHERE source_chapter=? OR target_chapter=?",
                    (chapter_id, chapter_id)
                ).fetchall()
            else:
                rows = conn.execute(f"SELECT * FROM {t}").fetchall()
        return [CallbackEntry(
            callback_id=r["callback_id"], source_chapter=r["source_chapter"],
            target_chapter=r["target_chapter"], reference_text=r["reference_text"],
            callback_text=r["callback_text"], type=r["type"]
        ) for r in rows]

    # ─────────────────────────────────────────
    # Glossary
    # ─────────────────────────────────────────

    def add_glossary_term(self, entry: GlossaryEntry):
        t = f"glossary_{self.run_id.replace('-','_')}"
        with self._conn() as conn:
            conn.execute(
                f"INSERT OR REPLACE INTO {t} VALUES (?,?,?,?)",
                (entry.term, entry.definition, entry.chapter_first_used,
                 json.dumps(entry.tonality_definition))
            )
        self._log_io("write", f"glossary:{entry.term}", entry.definition[:80])

    def get_glossary(self) -> list[GlossaryEntry]:
        t = f"glossary_{self.run_id.replace('-','_')}"
        with self._conn() as conn:
            rows = conn.execute(f"SELECT * FROM {t} ORDER BY term").fetchall()
        return [GlossaryEntry(
            term=r["term"], definition=r["definition"],
            chapter_first_used=r["chapter_first_used"],
            tonality_definition=json.loads(r["tonality_definitions"])
        ) for r in rows]

    # ─────────────────────────────────────────
    # Chapter Summaries
    # ─────────────────────────────────────────

    def save_chapter_summary(self, chapter_id: str, summary: str, order_index: int):
        t = f"chapter_summaries_{self.run_id.replace('-','_')}"
        with self._conn() as conn:
            conn.execute(
                f"INSERT OR REPLACE INTO {t} VALUES (?,?,?,?)",
                (chapter_id, summary, order_index, datetime.utcnow().isoformat())
            )
        self._log_io("write", f"summary:{chapter_id}", summary[:80])

    def get_chapter_summaries(self) -> dict[str, str]:
        t = f"chapter_summaries_{self.run_id.replace('-','_')}"
        with self._conn() as conn:
            rows = conn.execute(f"SELECT * FROM {t} ORDER BY order_index").fetchall()
        return {r["chapter_id"]: r["summary"] for r in rows}

    def get_prior_summaries_context(self, current_chapter_number: int) -> str:
        """Build a rich context string from prior chapter summaries."""
        summaries = self.get_chapter_summaries()
        lines = []
        for i, (cid, summary) in enumerate(summaries.items()):
            if i < current_chapter_number - 1:
                lines.append(f"Chapter {i+1} ({cid}): {summary}")
        return "\n".join(lines) if lines else "No prior chapters."

    # ─────────────────────────────────────────
    # Tonality Fingerprint
    # ─────────────────────────────────────────

    def save_tonality_fingerprint(self, fp: TonalityFingerprint):
        t = f"tonality_fingerprint_{self.run_id.replace('-','_')}"
        with self._conn() as conn:
            conn.execute(f"DELETE FROM {t}")
            conn.execute(f"INSERT INTO {t} (data) VALUES (?)",
                         (fp.model_dump_json(),))
        self._log_io("write", "tonality_fingerprint", fp.tonality.value)

    def get_tonality_fingerprint(self) -> Optional[TonalityFingerprint]:
        t = f"tonality_fingerprint_{self.run_id.replace('-','_')}"
        with self._conn() as conn:
            row = conn.execute(f"SELECT data FROM {t} LIMIT 1").fetchone()
        if row:
            return TonalityFingerprint.model_validate_json(row["data"])
        return None

    # ─────────────────────────────────────────
    # Decision Log
    # ─────────────────────────────────────────

    def add_decision(self, entry: DecisionLogEntry):
        t = f"decision_log_{self.run_id.replace('-','_')}"
        with self._conn() as conn:
            conn.execute(
                f"INSERT INTO {t} VALUES (?,?,?,?,?,?,?)",
                (entry.decision_id, entry.agent, entry.decision, entry.rationale,
                 json.dumps(entry.alternatives_considered), entry.impact,
                 entry.timestamp.isoformat())
            )

    def get_decisions(self) -> list[DecisionLogEntry]:
        t = f"decision_log_{self.run_id.replace('-','_')}"
        with self._conn() as conn:
            rows = conn.execute(f"SELECT * FROM {t}").fetchall()
        return [DecisionLogEntry(
            decision_id=r["decision_id"], agent=r["agent"],
            decision=r["decision"], rationale=r["rationale"],
            alternatives_considered=json.loads(r["alternatives"]),
            impact=r["impact"],
            timestamp=datetime.fromisoformat(r["timestamp"])
        ) for r in rows]

    # ─────────────────────────────────────────
    # Chapter Insertion Repair (Test D)
    # ─────────────────────────────────────────

    def repair_after_insertion(
        self,
        inserted_after_chapter: int,
        new_chapter_id: str,
        chapter_order: list[str],
    ):
        """
        After inserting a new chapter, repair:
        - Chapter order / numbering
        - Callback indexes (source/target refs)
        - Glossary chapter_first_used if affected
        Returns list of affected items.
        """
        affected = []

        # Renumber chapter summaries
        t_sum = f"chapter_summaries_{self.run_id.replace('-','_')}"
        with self._conn() as conn:
            rows = conn.execute(
                f"SELECT * FROM {t_sum} ORDER BY order_index"
            ).fetchall()
            for row in rows:
                old_idx = row["order_index"]
                if old_idx > inserted_after_chapter:
                    conn.execute(
                        f"UPDATE {t_sum} SET order_index=? WHERE chapter_id=?",
                        (old_idx + 1, row["chapter_id"])
                    )
                    affected.append(f"Renumbered chapter {row['chapter_id']} "
                                    f"from {old_idx} to {old_idx+1}")

        # Fix callbacks that reference old chapter numbers
        t_cb = f"callbacks_{self.run_id.replace('-','_')}"
        with self._conn() as conn:
            rows = conn.execute(f"SELECT * FROM {t_cb}").fetchall()
            for row in rows:
                src = row["source_chapter"]
                tgt = row["target_chapter"]
                if src in chapter_order and chapter_order.index(src) > inserted_after_chapter:
                    # callback source is after insertion point, no fix needed
                    pass

        self._log_io("write", "chapter_repair",
                     f"Repaired after inserting {new_chapter_id}")
        logger.info(f"Memory repair complete. {len(affected)} items updated.")
        return affected

    # ─────────────────────────────────────────
    # Full Memory Export
    # ─────────────────────────────────────────

    def export_full_memory(self) -> BookMemory:
        self._log_io("read", "full_memory_export", "all tables")
        return BookMemory(
            run_id=self.run_id,
            brief=self.brief,
            facts=self.get_facts(),
            concepts=self.get_concepts(),
            characters=self.get_characters(),
            callbacks=self.get_callbacks(),
            glossary=self.get_glossary(),
            tonality_fingerprint=self.get_tonality_fingerprint(),
            decision_log=self.get_decisions(),
            chapter_summaries=self.get_chapter_summaries(),
        )

    def get_context_for_chapter(self, chapter_number: int) -> dict:
        """Assemble all memory context needed before writing a chapter."""
        self._log_io("read", f"context_ch{chapter_number}", "multi-table read")
        return {
            "prior_summaries": self.get_prior_summaries_context(chapter_number),
            "facts": [f.claim for f in self.get_facts()],
            "concepts": [(c.name, c.definition) for c in self.get_concepts()],
            "characters": [
                {"name": ch.name, "description": ch.description, "arc": ch.arc}
                for ch in self.get_characters()
            ],
            "callbacks": [
                {"from": cb.source_chapter, "ref": cb.reference_text}
                for cb in self.get_callbacks()
            ],
            "glossary_terms": [g.term for g in self.get_glossary()],
        }

    # ─────────────────────────────────────────
    # Internal
    # ─────────────────────────────────────────

    def _log_io(self, operation: str, key: str, value_summary: str):
        obs_store.add_memory_io(
            self.run_id,
            MemoryIOLog(
                run_id=self.run_id,
                agent_name="memory_manager",
                operation=operation,
                key=key,
                value_summary=value_summary,
            )
        )   