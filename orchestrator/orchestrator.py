"""
AIuthor Orchestrator
=====================
DAG-based orchestration pattern.
Pipeline: Planner → [Researcher×N] → [Writer→Humanizer→Editor→FactChecker→MemoryKeeper]×N → Assembler → Evaluator

Supports:
- Full book generation
- Chapter regeneration (tonality change)
- Chapter insertion with downstream repair (Test D)
- Observability throughout
"""
from __future__ import annotations
import time
import json
import asyncio
from copy import deepcopy
from pathlib import Path
from datetime import datetime
from typing import Optional
from loguru import logger
from rich.console import Console
from rich.progress import Progress, SpinnerColumn, TextColumn, BarColumn, TimeElapsedColumn

from models import (
    UserBrief, BookOutline, ChapterDraft, FullBook,
    FrontMatter, BackMatter, Tonality, AgentStatus,
    DecisionLogEntry, RunStatusResponse
)
from agents import (
    PlannerAgent, ResearcherAgent, WriterAgent, HumanizerAgent,
    EditorAgent, FactCheckerAgent, MemoryKeeperAgent, AssemblerAgent,
    EvaluatorAgent, TonalityCalibrator
)
from memory.memory_manager import MemoryManager
from utils.observability import obs_store
from output.book_builder import BookBuilder
from core.config import get_settings
from orchestrator.checkpoint import (
    PipelineCheckpoint, save_checkpoint, load_checkpoint, clear_checkpoint,
)
from core.exceptions import RateLimitBudgetExceeded

# legacy_windows=True avoids Unicode (e.g. >) charmap errors on Windows cp1252 consoles
console = Console(legacy_windows=True)

# ─────────────────────────────────────────────────────────────────────────────
# Run State Registry (in-memory for API status polling)
# ─────────────────────────────────────────────────────────────────────────────

_run_registry: dict[str, RunStatusResponse] = {}


def get_run_status(run_id: str) -> Optional[RunStatusResponse]:
    return _run_registry.get(run_id)


def _update_status(run_id: str, **kwargs):
    if run_id not in _run_registry:
        _run_registry[run_id] = RunStatusResponse(run_id=run_id, status="running")
    for k, v in kwargs.items():
        setattr(_run_registry[run_id], k, v)


# ─────────────────────────────────────────────────────────────────────────────
# ORCHESTRATOR
# ─────────────────────────────────────────────────────────────────────────────

class Orchestrator:
    """
    Coordinates all agents in a DAG pipeline.
    Orchestration pattern: orchestrator-worker with explicit coordination contracts.

    DAG:
    Planner ──> Researcher (parallel per chapter)
                    │
                    ▼
              Writer (sequential — needs prior chapter memory)
                    │
                    ▼
              Humanizer
                    │
                    ▼
              Editor
                    │
                    ▼
              FactChecker
                    │
                    ▼
              MemoryKeeper ── (updates shared memory after each chapter)
                    │
                    ▼ (after all chapters)
              TonalityCalibrator
                    │
                    ▼
              Assembler (front + back matter)
                    │
                    ▼
              Evaluator ── > EvalReport
                    │
                    ▼
              BookBuilder (PDF + DOCX)
    """

    def __init__(self):
        self.planner = PlannerAgent()
        self.researcher = ResearcherAgent()
        self.writer = WriterAgent()
        self.humanizer = HumanizerAgent()
        self.editor = EditorAgent()
        self.fact_checker = FactCheckerAgent()
        self.memory_keeper = MemoryKeeperAgent()
        self.assembler = AssemblerAgent()
        self.evaluator = EvaluatorAgent()
        self.calibrator = TonalityCalibrator()
        self.builder = BookBuilder()

    # ─────────────────────────────────────────
    # MAIN ENTRY: Generate Full Book
    # ─────────────────────────────────────────

    def generate_book(self, brief: UserBrief, *, resume: bool = False) -> FullBook:
        """
        Full book generation pipeline.
        Returns a FullBook with all content, memory, and eval report.
        Use resume=True to continue from output/checkpoints/{run_id}/checkpoint.json.
        """
        run_id = brief.run_id
        obs_store.init_run(run_id)
        _update_status(run_id, status="running", total_chapters=brief.num_chapters)
        t_start = time.time()

        logger.info(f"{'='*60}")
        logger.info(f"AIuthor Pipeline START | Run: {run_id}")
        logger.info(f"Topic: {brief.topic}")
        logger.info(f"Tonality: {brief.tonality.value} | Chapters: {brief.num_chapters}")
        if resume:
            logger.info("Resume mode: loading checkpoint if present")
        logger.info(f"{'='*60}")

        memory = MemoryManager(run_id=run_id, brief=brief)
        cp: Optional[PipelineCheckpoint] = load_checkpoint(run_id) if resume else None
        outline = None
        all_research: dict[str, list] = {}
        chapters: list[ChapterDraft] = []
        start_index = 0

        try:
            if cp and resume:
                console.print(
                    f"[bold yellow]> RESUME[/bold yellow] From checkpoint "
                    f"({len(cp.chapters)} chapters done, "
                    f"next: Ch {cp.next_chapter_index + 1})"
                )
                outline = cp.outline
                all_research = cp.all_research
                chapters = list(cp.chapters)
                start_index = cp.next_chapter_index
            else:
                start_index = 0
                if resume and not cp:
                    logger.warning(f"No checkpoint for {run_id}; starting fresh")

                # ── STEP 1: PLAN ─────────────────────────
                _update_status(run_id, current_agent="planner", progress_percent=5.0)
                console.print("[bold cyan]> PLANNER[/bold cyan] Building book outline...")
                outline, _ = self.planner.run(brief)

                from services.rag.sources import bootstrap_run_sources
                n_src = bootstrap_run_sources(run_id)
                if n_src:
                    console.print(
                        f"[bold cyan]> RAG[/bold cyan] Ingested {n_src} chunks "
                        f"from reference sources"
                    )

                memory.add_decision(DecisionLogEntry(
                    agent="planner",
                    decision=f"Book title: '{outline.title}'",
                    rationale=f"Generated from topic '{brief.topic}' for {brief.reader_profile}",
                    alternatives_considered=["alternative titles considered by LLM"],
                    impact="Sets the entire book structure and narrative arc",
                ))

                # ── STEP 2: RESEARCH (per chapter) ────────
                _update_status(run_id, current_agent="researcher", progress_percent=15.0)
                console.print(
                    f"[bold cyan]> RESEARCHER[/bold cyan] "
                    f"Researching {len(outline.chapters)} chapters..."
                )
                all_research: dict[str, list] = {}
                for ch in outline.chapters:
                    research_results, _ = self.researcher.run(
                        run_id=run_id,
                        chapter=ch,
                        topic=brief.topic,
                        genre=brief.genre.value,
                    )
                    all_research[ch.chapter_id] = research_results

                save_checkpoint(PipelineCheckpoint(
                    run_id=run_id,
                    brief=brief,
                    outline=outline,
                    all_research=all_research,
                    chapters=[],
                    next_chapter_index=0,
                    research_complete=True,
                ))
                chapters = []

            _update_status(run_id, current_agent="tonality_calibrator", progress_percent=20.0)

            # ── STEP 4: WRITE CHAPTERS (sequential) ───
            total_chs = len(outline.chapters)

            for i, ch in enumerate(outline.chapters):
                if i < start_index:
                    continue
                pct = 20.0 + (i / total_chs) * 55.0
                _update_status(run_id, current_agent=f"writer_ch{ch.number}",
                               progress_percent=pct, completed_chapters=i)

                console.print(
                    f"[bold green]> PIPELINE[/bold green] Chapter {ch.number}/{total_chs}: "
                    f"[italic]{ch.title}[/italic]"
                )

                chapter = self._process_chapter(
                    run_id=run_id,
                    ch_outline=ch,
                    research=all_research.get(ch.chapter_id, []),
                    memory=memory,
                    tonality=brief.tonality,
                    brief=brief,
                )
                chapters.append(chapter)

                if not hasattr(self, '_chapter_order'):
                    self._chapter_order = []
                self._chapter_order.append(ch.chapter_id)

                save_checkpoint(PipelineCheckpoint(
                    run_id=run_id,
                    brief=brief,
                    outline=outline,
                    all_research=all_research,
                    chapters=chapters,
                    next_chapter_index=i + 1,
                    research_complete=True,
                ))

            # ── STEP 5: CALIBRATE (using first chapters) ──
            _update_status(run_id, current_agent="tonality_calibrator", progress_percent=77.0)
            console.print("[bold cyan]> CALIBRATOR[/bold cyan] Generating tonality fingerprint...")
            if chapters:
                self.calibrator.run(run_id, brief.tonality, chapters[:2], memory)

            # ── STEP 6: ASSEMBLE ──────────────────────
            _update_status(run_id, current_agent="assembler", progress_percent=82.0)
            console.print("[bold cyan]> ASSEMBLER[/bold cyan] Building front & back matter...")
            front_matter, back_matter, _ = self.assembler.run(
                run_id=run_id,
                outline=outline,
                chapters=chapters,
                memory=memory,
                brief=brief,
            )

            # ── STEP 7: EVALUATE ──────────────────────
            _update_status(run_id, current_agent="evaluator", progress_percent=90.0)
            console.print("[bold cyan]> EVALUATOR[/bold cyan] Running automated evals...")
            eval_report = self.evaluator.run(
                run_id=run_id,
                front=front_matter,
                chapters=chapters,
                back=back_matter,
                brief=brief,
                memory=memory,
            )

            # ── STEP 8: BUILD OUTPUT FILES ────────────
            _update_status(run_id, current_agent="builder", progress_percent=95.0)
            console.print("[bold cyan]> BUILDER[/bold cyan] Generating PDF + DOCX...")
            full_book = FullBook(
                run_id=run_id,
                brief=brief,
                outline=outline,
                front_matter=front_matter,
                chapters=chapters,
                back_matter=back_matter,
                memory=memory.export_full_memory(),
            )

            output_paths = self.builder.build(full_book, eval_report)

            # ── FINALIZE ─────────────────────────────
            obs_store.get_run(run_id).total_duration_seconds = time.time() - t_start
            obs_store.persist(run_id)

            # Save eval report
            self._save_eval_report(run_id, eval_report)

            duration = time.time() - t_start
            _update_status(run_id, status="completed", progress_percent=100.0,
                           completed_chapters=len(chapters))

            clear_checkpoint(run_id)

            console.print(f"\n[bold green]COMPLETE[/bold green] "
                          f"'{outline.title}' | {len(chapters)} chapters | "
                          f"{duration:.0f}s | "
                          f"${obs_store.summary(run_id)['total_cost_usd']:.4f}")
            console.print(f"  Output: {output_paths}")

            return full_book

        except RateLimitBudgetExceeded as e:
            logger.error(f"[Orchestrator] Rate limit: {e}")
            if outline is not None:
                save_checkpoint(PipelineCheckpoint(
                    run_id=run_id,
                    brief=brief,
                    outline=outline,
                    all_research=all_research,
                    chapters=chapters,
                    next_chapter_index=len(chapters),
                    research_complete=bool(all_research),
                ))
            _update_status(run_id, status="rate_limited", error=str(e))
            obs_store.persist(run_id)
            console.print(
                f"\n[bold yellow]RATE LIMITED[/bold yellow]\n"
                f"  Checkpoint saved. After quota resets, resume with:\n"
                f"  python main.py --test A --resume {run_id}\n"
            )
            raise

        except Exception as e:
            logger.error(f"[Orchestrator] Pipeline failed: {e}")
            _update_status(run_id, status="failed", error=str(e))
            obs_store.persist(run_id)
            raise

    # ─────────────────────────────────────────
    # CHAPTER PIPELINE (single chapter)
    # ─────────────────────────────────────────

    def _process_chapter(
        self,
        run_id: str,
        ch_outline,
        research: list,
        memory: MemoryManager,
        tonality: Tonality,
        brief: UserBrief,
    ) -> ChapterDraft:
        """
        Runs the full per-chapter pipeline:
        Writer → Humanizer → Editor → FactChecker → MemoryKeeper
        """
        # Write
        draft, _ = self.writer.run(
            run_id=run_id, chapter=ch_outline,
            research=research, memory=memory,
            tonality=tonality, brief=brief,
        )

        # Humanize
        humanized, _ = self.humanizer.run(
            run_id=run_id, draft=draft,
            memory=memory, tonality=tonality,
        )
        draft.content = humanized

        # Edit
        edited, edit_notes, _ = self.editor.run(
            run_id=run_id, humanized_text=draft.content,
            chapter=ch_outline, tonality=tonality,
        )
        draft.content = edited
        draft.word_count = len(edited.split()) if edited else 0

        # Word count validation — retry writer if output is under 75% of target
        target_words = ch_outline.estimated_words
        if draft.word_count < int(target_words * 0.75):
            logger.warning(
                f"[Orchestrator] Ch{ch_outline.number} too short "
                f"({draft.word_count} words, target {target_words}). Retrying writer."
            )
            expanded_outline = deepcopy(ch_outline)
            expanded_outline.key_points = list(ch_outline.key_points) + [
                f"IMPORTANT: This chapter must reach {target_words} words. "
                f"Expand every section with concrete examples, stories, and detail. "
                f"Do not summarise — show, explain, and illustrate."
            ]
            draft, _ = self.writer.run(
                run_id=run_id, chapter=expanded_outline,
                research=research, memory=memory,
                tonality=tonality, brief=brief,
            )
            humanized, _ = self.humanizer.run(
                run_id=run_id, draft=draft,
                memory=memory, tonality=tonality,
            )
            draft.content = humanized
            edited, edit_notes, _ = self.editor.run(
                run_id=run_id, humanized_text=draft.content,
                chapter=ch_outline, tonality=tonality,
            )
            draft.content = edited
            draft.word_count = len(edited.split()) if edited else 0
            logger.info(
                f"[Orchestrator] Ch{ch_outline.number} retry: {draft.word_count} words"
            )

        # Fact-check
        fc_report, _ = self.fact_checker.run(
            run_id=run_id, chapter_text=edited,
            research=research, memory=memory,
            chapter_id=ch_outline.chapter_id,
        )

        # Apply fact-checker softenings if any
        if fc_report.get("flagged_claims"):
            for flagged in fc_report["flagged_claims"][:3]:
                if flagged.get("suggested_softening") and flagged.get("claim"):
                    draft.content = draft.content.replace(
                        flagged["claim"][:50],
                        flagged["suggested_softening"][:50],
                        1,
                    )

        # Memory extraction
        self.memory_keeper.run(run_id=run_id, chapter=draft, memory=memory)

        return draft

    # ─────────────────────────────────────────
    # REGENERATE CHAPTER (Test C)
    # ─────────────────────────────────────────

    def regenerate_chapter(
        self,
        original_book: FullBook,
        chapter_number: int,
        new_tonality: Tonality,
    ) -> ChapterDraft:
        """
        Regenerate a specific chapter in a new tonality.
        Used for Test C: regenerate Chapter 3 in Academic, Motivational, Witty.
        """
        run_id = original_book.run_id
        ch_outline = next(
            (c for c in original_book.outline.chapters if c.number == chapter_number),
            None
        )
        if not ch_outline:
            raise ValueError(f"Chapter {chapter_number} not found")

        memory = MemoryManager(run_id=run_id, brief=original_book.brief)
        brief_copy = original_book.brief.model_copy(update={"tonality": new_tonality})

        # Re-research
        research, _ = self.researcher.run(
            run_id=run_id, chapter=ch_outline,
            topic=original_book.brief.topic,
            genre=original_book.brief.genre.value,
        )

        logger.info(f"[Orchestrator] Regenerating Ch{chapter_number} in {new_tonality.value}")
        return self._process_chapter(
            run_id=run_id, ch_outline=ch_outline,
            research=research, memory=memory,
            tonality=new_tonality, brief=brief_copy,
        )

    # ─────────────────────────────────────────
    # INSERT CHAPTER + REPAIR (Test D)
    # ─────────────────────────────────────────

    def insert_chapter(
        self,
        original_book: FullBook,
        insert_after: int,
        new_chapter_brief: str,
    ) -> FullBook:
        """
        Insert a new chapter between chapters N and N+1.
        Triggers: TOC repair, callback repair, glossary repair.
        """
        run_id = original_book.run_id
        memory = MemoryManager(run_id=run_id, brief=original_book.brief)

        logger.info(f"[Orchestrator] Inserting chapter after Ch{insert_after}")

        # Plan the new chapter
        new_ch_num = insert_after + 1
        new_ch_id = f"ch_{new_ch_num:02d}_inserted"

        from models import ChapterOutline

        before_title = (
            original_book.outline.chapters[insert_after - 1].title
            if insert_after <= len(original_book.outline.chapters)
            else "start"
        )
        after_title = (
            original_book.outline.chapters[insert_after].title
            if insert_after < len(original_book.outline.chapters)
            else "end"
        )
        insertion_brief = original_book.brief.model_copy(update={
            "topic": (
                f"[SINGLE CHAPTER INSERTION] {new_chapter_brief}. "
                f"Context: inserting between Chapter {insert_after} "
                f"('{before_title}') and Chapter {insert_after + 1} "
                f"('{after_title}'). "
                f"Book title: {original_book.outline.title}. "
                f"Return an outline with EXACTLY 1 chapter."
            ),
            "num_chapters": 1,
            "run_id": run_id,
        })
        try:
            insertion_outline, _ = self.planner.run(insertion_brief)
            if insertion_outline.chapters:
                new_ch_outline = insertion_outline.chapters[0]
                new_ch_outline.chapter_id = new_ch_id
                new_ch_outline.number = new_ch_num
            else:
                raise ValueError("Planner returned no chapters")
        except Exception as e:
            logger.warning(f"PlannerAgent insertion failed ({e}), using manual outline")
            new_ch_outline = ChapterOutline(
                chapter_id=new_ch_id,
                number=new_ch_num,
                title=f"Chapter {new_ch_num}: {new_chapter_brief[:50]}",
                summary=new_chapter_brief,
                key_points=[new_chapter_brief],
                research_queries=[new_chapter_brief],
                callback_opportunities=[],
                estimated_words=original_book.brief.words_per_chapter,
            )

        # Research
        research, _ = self.researcher.run(
            run_id=run_id, chapter=new_ch_outline,
            topic=original_book.brief.topic,
            genre=original_book.brief.genre.value,
        )

        # Write + full pipeline
        new_chapter = self._process_chapter(
            run_id=run_id, ch_outline=new_ch_outline,
            research=research, memory=memory,
            tonality=original_book.brief.tonality,
            brief=original_book.brief,
        )

        # Insert into chapter list
        chapters = list(original_book.chapters)
        chapters.insert(insert_after, new_chapter)

        # Renumber chapters after insertion
        for i, ch in enumerate(chapters):
            ch.number = i + 1

        # Repair memory
        chapter_order = [c.chapter_id for c in chapters]
        affected = memory.repair_after_insertion(
            inserted_after_chapter=insert_after,
            new_chapter_id=new_ch_id,
            chapter_order=chapter_order,
        )
        logger.info(f"[Orchestrator] Repair affected {len(affected)} items")

        # Insert into outline
        outline_chapters = list(original_book.outline.chapters)
        outline_chapters.insert(insert_after, new_ch_outline)
        for i, ch in enumerate(outline_chapters):
            ch.number = i + 1
        original_book.outline.chapters = outline_chapters

        # Rebuild TOC
        original_book.front_matter.toc = self.assembler._build_toc(
            original_book.outline, chapters
        )

        # Rebuild glossary
        glossary = memory.get_glossary()
        glossary_text = "\n".join([f"{g.term}: {g.definition}" for g in glossary])
        original_book.back_matter.glossary = glossary_text

        original_book.chapters = chapters
        original_book.memory = memory.export_full_memory()

        # Rebuild output files
        eval_report = self.evaluator.run(
            run_id=run_id, front=original_book.front_matter,
            chapters=chapters, back=original_book.back_matter,
            brief=original_book.brief, memory=memory,
        )
        self.builder.build(original_book, eval_report, suffix="_with_insertion")

        logger.success(f"[Orchestrator] Chapter inserted. Book now has {len(chapters)} chapters.")
        return original_book

    # ─────────────────────────────────────────
    # Helpers
    # ─────────────────────────────────────────

    def _save_eval_report(self, run_id: str, report):
        out_dir = get_settings().output_dir / "traces" / run_id
        out_dir.mkdir(parents=True, exist_ok=True)
        with open(out_dir / "eval_report.json", "w") as f:
            f.write(report.model_dump_json(indent=2))
        logger.info(f"Eval report saved to {out_dir}/eval_report.json")