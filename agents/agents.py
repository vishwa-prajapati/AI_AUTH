"""
AIuthor Agents Module
All 8 core agents + tonality calibrator.
Each agent is a class with a .run() method that returns typed output + token usage.
"""
from __future__ import annotations
import time
import json
from typing import Optional
from loguru import logger
from datetime import datetime

from models import (
    UserBrief, BookOutline, ChapterOutline, ResearchResult,
    ChapterDraft, FrontMatter, BackMatter, FactEntry,
    ConceptEntry, CharacterEntry, CallbackEntry, GlossaryEntry,
    TonalityFingerprint, DecisionLogEntry, AgentTrace, AgentStatus,
    TokenUsage, Tonality, EvalReport, EvalResult
)
from prompts import (
    get_system_prompt, get_tonality_spec, get_ai_tells_formatted,
    AI_TELL_BLACKLIST, AGENT_PROMPTS
)
from llm_client import llm
from memory.memory_manager import MemoryManager
from utils.observability import obs_store
from utils.text_sanitize import sanitize_prose, coerce_to_prose
from utils.llm_json import as_str, as_list, as_int
from utils.editor_output import parse_editor_response
from core.config import get_settings
from core.pipeline_params import generation_int, generation_float
from services.book_config import get_book_config
from services.rag.tools import get_rag_tools


def _start_trace(run_id: str, agent_name: str, input_summary: str) -> AgentTrace:
    trace = AgentTrace(
        run_id=run_id,
        agent_name=agent_name,
        status=AgentStatus.RUNNING,
        input_summary=input_summary,
        started_at=datetime.utcnow(),
    )
    obs_store.add_agent_trace(run_id, trace)
    return trace


def _end_trace(run_id: str, trace: AgentTrace, output_summary: str,
               duration: float, usage: Optional[TokenUsage] = None,
               error: Optional[str] = None):
    status = AgentStatus.FAILED if error else AgentStatus.COMPLETED
    obs_store.update_trace(
        run_id, trace.trace_id, status,
        output_summary=output_summary,
        duration_seconds=duration,
        token_usage=usage,
        error=error,
    )


# ─────────────────────────────────────────────────────────────────────────────
# 1. PLANNER AGENT
# ─────────────────────────────────────────────────────────────────────────────

class PlannerAgent:
    """Transforms brief → structured BookOutline."""

    def run(self, brief: UserBrief) -> tuple[BookOutline, TokenUsage]:
        t0 = time.time()
        trace = _start_trace(brief.run_id, "planner", f"Topic: {brief.topic[:80]}")

        system = get_system_prompt("planner")
        user = f"""Create a complete book outline for:

TOPIC: {brief.topic}
READER PROFILE: {brief.reader_profile}
GENRE: {brief.genre.value}
TONALITY: {brief.tonality.value}
CHAPTERS: {brief.num_chapters}
WORDS PER CHAPTER: {brief.words_per_chapter}
CHARACTERS (if fiction): {', '.join(brief.characters) if brief.characters else 'N/A'}
SPECIAL INSTRUCTIONS: {brief.special_instructions or 'None'}

Produce a JSON outline that will guide the entire book production pipeline."""

        try:
            data, usage = llm.chat_json(
                run_id=brief.run_id,
                agent_name="planner",
                system_prompt=system,
                user_prompt=user,
                temperature=0.5,
                max_tokens=6000,
            )

            chapters = []
            for i, ch in enumerate(as_list(data.get("chapters"))):
                if not isinstance(ch, dict):
                    continue
                chapters.append(ChapterOutline(
                    chapter_id=as_str(ch.get("chapter_id"), f"ch_{i+1:02d}"),
                    number=as_int(ch.get("number"), i + 1),
                    title=as_str(ch.get("title"), f"Chapter {i+1}"),
                    subtitle=ch.get("subtitle"),
                    summary=as_str(ch.get("summary")),
                    key_points=[as_str(x) for x in as_list(ch.get("key_points"))],
                    research_queries=[as_str(x) for x in as_list(ch.get("research_queries"))],
                    callback_opportunities=as_list(ch.get("callback_opportunities")),
                    estimated_words=as_int(ch.get("estimated_words"), brief.words_per_chapter),
                ))

            if not chapters:
                raise ValueError("Planner returned no valid chapters")

            outline = BookOutline(
                run_id=brief.run_id,
                title=as_str(data.get("title"), brief.topic),
                subtitle=as_str(data.get("subtitle")),
                tagline=as_str(data.get("tagline")),
                chapters=chapters,
                themes=[as_str(t) for t in as_list(data.get("themes"))],
                narrative_arc=as_str(data.get("narrative_arc")),
                front_matter_notes=as_str(data.get("front_matter_notes")),
                back_matter_notes=as_str(data.get("back_matter_notes")),
            )

            _end_trace(brief.run_id, trace,
                       f"Outline: {outline.title} | {len(chapters)} chapters",
                       time.time() - t0, usage)
            logger.success(f"[Planner] '{outline.title}' — {len(chapters)} chapters")
            return outline, usage

        except Exception as e:
            _end_trace(brief.run_id, trace, "", time.time() - t0, error=str(e))
            raise


# ─────────────────────────────────────────────────────────────────────────────
# 2. RESEARCHER AGENT
# ─────────────────────────────────────────────────────────────────────────────

class ResearcherAgent:
    """Researches each chapter's queries and returns grounded facts."""

    def run(
        self,
        run_id: str,
        chapter: ChapterOutline,
        topic: str,
        genre: str,
    ) -> tuple[list[ResearchResult], TokenUsage]:
        t0 = time.time()
        trace = _start_trace(run_id, "researcher", f"Ch{chapter.number}: {chapter.title}")

        system = get_system_prompt("researcher")
        results = []
        total_usage = TokenUsage()
        rag = get_rag_tools(run_id)
        rag_ns = f"ch_{chapter.number:02d}"

        book_cfg = get_book_config()
        max_q = min(
            generation_int("max_research_queries_per_chapter", 5),
            book_cfg.max_research_queries,
        )
        for query in chapter.research_queries[:max_q]:
            rag_context, hits = rag.tool_research_grounding(
                rag_ns, query, topic=topic, genre=genre, agent_name="researcher",
            )

            grounding_rule = (
                "Use ONLY facts supported by RETRIEVED SOURCES below. "
                "Cite each fact with [n] source label. No ungrounded statistics or named studies."
                if hits
                else "No retrieved sources. ABSTAIN on specific facts; soften or omit unverifiable claims."
            )

            user = f"""Research query for book chapter:

BOOK TOPIC: {topic}
CHAPTER: {chapter.title}
GENRE: {genre}
QUERY: {query}

Chapter context: {chapter.summary}

{grounding_rule}

RETRIEVED SOURCES:
{rag_context or '(none)'}

Provide grounded research as JSON. Abstain if you cannot verify from sources above."""

            try:
                data, usage = llm.chat_json(
                    run_id=run_id,
                    agent_name="researcher",
                    system_prompt=system,
                    user_prompt=user,
                    temperature=0.2,
                    max_tokens=generation_int("max_tokens_research", 2000),
                )

                raw_ctx = data.get("raw_context", "")
                if rag_context and raw_ctx:
                    raw_ctx = f"{raw_ctx}\n\n[RAG context used]\n{rag_context[:1500]}"
                elif rag_context:
                    raw_ctx = rag_context[:2000]

                results.append(ResearchResult(
                    query=query,
                    facts=[as_str(x) for x in as_list(data.get("facts"))],
                    sources=[as_str(x) for x in as_list(data.get("sources"))],
                    key_statistics=[as_str(x) for x in as_list(data.get("key_statistics"))],
                    expert_quotes=[as_str(x) for x in as_list(data.get("expert_quotes"))],
                    raw_context=raw_ctx,
                ))

                total_usage.prompt_tokens += usage.prompt_tokens
                total_usage.completion_tokens += usage.completion_tokens
                total_usage.total_tokens += usage.total_tokens
                total_usage.cost_usd += usage.cost_usd

            except Exception as e:
                logger.warning(f"[Researcher] Query failed: {query[:50]} — {e}")
                results.append(ResearchResult(
                    query=query,
                    facts=["ABSTAIN: research unavailable for this query"],
                    raw_context="Research could not be completed for this query.",
                ))

        _end_trace(run_id, trace,
                   f"{len(results)} queries completed",
                   time.time() - t0, total_usage)
        return results, total_usage


# ─────────────────────────────────────────────────────────────────────────────
# 3. WRITER AGENT
# ─────────────────────────────────────────────────────────────────────────────

class WriterAgent:
    """Writes the full prose draft of a chapter."""

    def run(
        self,
        run_id: str,
        chapter: ChapterOutline,
        research: list[ResearchResult],
        memory: MemoryManager,
        tonality: Tonality,
        brief: UserBrief,
    ) -> tuple[ChapterDraft, TokenUsage]:
        t0 = time.time()
        trace = _start_trace(run_id, "writer", f"Ch{chapter.number}: {chapter.title}")

        rag = get_rag_tools(run_id)
        rag_block = ""
        if rag.enabled:
            rag_ns = f"ch_{chapter.number:02d}"
            rag_query = f"{chapter.title} {chapter.summary[:200]}"
            rag.tool_web_search_and_ingest(rag_ns, rag_query, topic=brief.topic)
            hits = rag.tool_retrieve(
                rag_ns, rag_query, agent_name="writer", include_corpus=True,
            )
            rag_block = rag.tool_format_context(hits)

        # Build research context
        research_text = "\n\n".join([
            f"RESEARCH FOR '{r.query}':\n"
            f"Facts: {chr(10).join(r.facts[:5])}\n"
            f"Stats: {chr(10).join(r.key_statistics[:3])}\n"
            f"Context: {r.raw_context[:500]}"
            for r in research
        ])

        # Get memory context
        mem_ctx = memory.get_context_for_chapter(chapter.number)
        prior_summaries = mem_ctx["prior_summaries"]
        facts_ctx = "\n".join(mem_ctx["facts"][:10])
        concepts_ctx = "\n".join([f"{n}: {d}" for n, d in mem_ctx["concepts"][:8]])
        characters_ctx = "\n".join([
            f"{c['name']}: {c['description'][:100]}"
            for c in mem_ctx["characters"][:5]
        ])
        callbacks_ctx = "\n".join([
            f"Reference from {cb['from']}: {cb['ref'][:100]}"
            for cb in mem_ctx["callbacks"][:5]
        ])

        tonality_spec = get_tonality_spec(tonality)
        ai_tells = get_ai_tells_formatted()

        system = get_system_prompt("writer").format(
            tonality_spec=tonality_spec,
            word_target=chapter.estimated_words,
            ai_tells=ai_tells,
        )

        user = f"""Write Chapter {chapter.number}: "{chapter.title}"
{f'Subtitle: {chapter.subtitle}' if chapter.subtitle else ''}

CHAPTER SUMMARY: {chapter.summary}

KEY POINTS TO COVER:
{chr(10).join(f'  - {p}' for p in chapter.key_points)}

CALLBACK OPPORTUNITIES (plant seeds or echo):
{chr(10).join(f'  - {c}' for c in chapter.callback_opportunities)}

RESEARCH AVAILABLE:
{research_text[:3000]}

{f'RAG RETRIEVED CONTEXT (use for grounding; do not invent beyond this):{chr(10)}{rag_block[:2000]}' if rag_block else ''}

PRIOR CHAPTER SUMMARIES (maintain continuity):
{prior_summaries}

ESTABLISHED CONCEPTS (use and build on):
{concepts_ctx}

ESTABLISHED FACTS (don't contradict):
{facts_ctx[:1000]}

CHARACTERS IN THIS BOOK:
{characters_ctx}

EXISTING CALLBACKS TO HONOR:
{callbacks_ctx}

BOOK DETAILS:
- Title: will be assembled later
- Topic: {brief.topic}
- Reader: {brief.reader_profile}
- Genre: {brief.genre.value}
- Tonality: {tonality.value}

Write the full chapter now. Target {chapter.estimated_words} words."""

        try:
            text, usage = llm.chat(
                run_id=run_id,
                agent_name="writer",
                system_prompt=system,
                user_prompt=user,
                temperature=0.75,
                max_tokens=generation_int("max_tokens_chapter", 8000),
            )

            text = sanitize_prose(text)
            word_count = len(text.split())
            draft = ChapterDraft(
                chapter_id=chapter.chapter_id,
                run_id=run_id,
                number=chapter.number,
                title=chapter.title,
                content=text,
                word_count=word_count,
                tonality=tonality,
                version=1,
            )

            _end_trace(run_id, trace,
                       f"{word_count} words written",
                       time.time() - t0, usage)
            logger.success(f"[Writer] Ch{chapter.number} — {word_count} words")
            return draft, usage

        except Exception as e:
            _end_trace(run_id, trace, "", time.time() - t0, error=str(e))
            raise


# ─────────────────────────────────────────────────────────────────────────────
# 4. HUMANIZER AGENT
# ─────────────────────────────────────────────────────────────────────────────

class HumanizerAgent:
    """Transforms AI prose into human-sounding writing."""

    def run(
        self,
        run_id: str,
        draft: ChapterDraft,
        memory: MemoryManager,
        tonality: Tonality,
    ) -> tuple[str, TokenUsage]:
        t0 = time.time()
        trace = _start_trace(run_id, "humanizer", f"Ch{draft.number}: {draft.title}")

        fp = memory.get_tonality_fingerprint()
        tonality_spec = get_tonality_spec(tonality)
        ai_tell_list = get_ai_tells_formatted()

        system = get_system_prompt("humanizer").format(
            ai_tell_blacklist=ai_tell_list,
            tonality_spec=tonality_spec,
            tonality_name=tonality.value,
        )

        user = f"""Humanize this chapter draft. Tonality: {tonality.value}

{f'TONALITY FINGERPRINT: {fp.model_dump_json()[:500]}' if fp else ''}

CHAPTER TO HUMANIZE:
{draft.content}

Apply the humanizer laws. Output ONLY the rewritten prose."""

        try:
            text, usage = llm.chat(
                run_id=run_id,
                agent_name="humanizer",
                system_prompt=system,
                user_prompt=user,
                temperature=0.7,
                max_tokens=generation_int("max_tokens_chapter", 8000),
            )

            text = sanitize_prose(text)

            # Quick AI-tell scan
            found_tells = [t for t in AI_TELL_BLACKLIST if t.lower() in text.lower()]
            if found_tells:
                logger.warning(f"[Humanizer] Still has {len(found_tells)} AI tells: {found_tells[:3]}")

            _end_trace(run_id, trace,
                       f"Humanized {len(text.split())} words | {len(found_tells)} tells remaining",
                       time.time() - t0, usage)
            return text, usage

        except Exception as e:
            _end_trace(run_id, trace, "", time.time() - t0, error=str(e))
            raise


# ─────────────────────────────────────────────────────────────────────────────
# 5. EDITOR AGENT
# ─────────────────────────────────────────────────────────────────────────────

class EditorAgent:
    """Line-edits the humanized draft for quality and consistency."""

    def run(
        self,
        run_id: str,
        humanized_text: str,
        chapter: ChapterOutline,
        tonality: Tonality,
    ) -> tuple[str, list[str], TokenUsage]:
        t0 = time.time()
        trace = _start_trace(run_id, "editor", f"Ch{chapter.number}: {chapter.title}")

        system = get_system_prompt("editor").format(
            word_target=chapter.estimated_words
        )

        user = f"""Edit this chapter. Tonality: {tonality.value}
Chapter summary: {chapter.summary}
Target length: ~{chapter.estimated_words} words (do NOT expand beyond ~10% of input length).

PROSE TO EDIT:
{humanized_text}

Apply the editorial checklist. Output using the delimiter format from your instructions.
Do not repeat labels like "CHAPTER TEXT". Output only clean edited prose between the markers."""

        try:
            text, usage = llm.chat(
                run_id=run_id,
                agent_name="editor",
                system_prompt=system,
                user_prompt=user,
                temperature=0.4,
                max_tokens=generation_int("max_tokens_chapter", 8000),
            )

            edited, notes, wc = parse_editor_response(
                text,
                humanized_text,
                chapter_title=chapter.title,
                chapter_number=chapter.number,
            )

            _end_trace(run_id, trace,
                       f"Edited: {wc} words | {len(notes)} edit notes",
                       time.time() - t0, usage)
            logger.success(f"[Editor] Ch{chapter.number} — {wc} words final")
            return edited, notes, usage

        except Exception as e:
            logger.warning(f"[Editor] Edit failed, returning humanized text: {e}")
            _end_trace(run_id, trace, "fallback to humanized", time.time() - t0)
            return humanized_text, [], TokenUsage()


# ─────────────────────────────────────────────────────────────────────────────
# 6. FACT CHECKER AGENT
# ─────────────────────────────────────────────────────────────────────────────

class FactCheckerAgent:
    """Verifies factual claims in a chapter."""

    def run(
        self,
        run_id: str,
        chapter_text: str,
        research: list[ResearchResult],
        memory: MemoryManager,
        chapter_id: str,
    ) -> tuple[dict, TokenUsage]:
        t0 = time.time()
        trace = _start_trace(run_id, "fact_checker", f"Checking {chapter_id}")

        facts_in_memory = [f.claim for f in memory.get_facts()]
        research_facts = []
        for r in research:
            research_facts.extend(r.facts)
            research_facts.extend(r.key_statistics)

        system = get_system_prompt("fact_checker")
        user = f"""Fact-check this chapter text.

CHAPTER TEXT (first 3000 chars):
{chapter_text[:3000]}

RESEARCH PROVIDED:
{chr(10).join(research_facts[:20])}

ESTABLISHED FACTS IN MEMORY:
{chr(10).join(facts_in_memory[:15])}

Apply the abstention rule. Return JSON report."""

        try:
            data, usage = llm.chat_json(
                run_id=run_id,
                agent_name="fact_checker",
                system_prompt=system,
                user_prompt=user,
                temperature=0.1,
                max_tokens=2000,
            )

            # Update verified facts in memory
            for claim in data.get("verified_claims", []):
                existing_facts = memory.get_facts(chapter_ref=chapter_id)
                for fact in existing_facts:
                    if claim[:50] in fact.claim:
                        memory.mark_fact_verified(fact.fact_id)

            _end_trace(run_id, trace,
                       f"verified={len(data.get('verified_claims',[]))} "
                       f"flagged={len(data.get('flagged_claims',[]))}",
                       time.time() - t0, usage)
            return data, usage

        except Exception as e:
            _end_trace(run_id, trace, "fact check failed", time.time() - t0, error=str(e))
            return {"verified_claims": [], "flagged_claims": [], "chapter_cleared": False}, TokenUsage()


# ─────────────────────────────────────────────────────────────────────────────
# 7. MEMORY KEEPER AGENT
# ─────────────────────────────────────────────────────────────────────────────

class MemoryKeeperAgent:
    """Extracts and stores structured memory from completed chapters."""

    def run(
        self,
        run_id: str,
        chapter: ChapterDraft,
        memory: MemoryManager,
    ) -> tuple[dict, TokenUsage]:
        t0 = time.time()
        trace = _start_trace(run_id, "memory_keeper",
                              f"Extracting from Ch{chapter.number}")

        existing = memory.get_context_for_chapter(chapter.number)
        system = get_system_prompt("memory_keeper")

        user = f"""Extract memory entities from this completed chapter.

CHAPTER: {chapter.number} - {chapter.title}
CHAPTER_ID: {chapter.chapter_id}

CHAPTER TEXT:
{chapter.content[:4000]}

EXISTING CONCEPTS (to avoid duplicates):
{chr(10).join([n for n, _ in existing['concepts'][:20]])}

EXISTING CHARACTERS:
{chr(10).join([c['name'] for c in existing['characters']])}

Extract all facts, concepts, characters, callbacks, and glossary terms."""

        try:
            data, usage = llm.chat_json(
                run_id=run_id,
                agent_name="memory_keeper",
                system_prompt=system,
                user_prompt=user,
                temperature=0.2,
                max_tokens=3000,
            )

            # Persist to memory
            for f in data.get("facts", []):
                memory.add_fact(FactEntry(
                    claim=f.get("claim", ""),
                    source=f.get("source", "chapter"),
                    chapter_ref=chapter.chapter_id,
                    confidence=f.get("confidence", 0.8),
                ))

            for c in data.get("concepts", []):
                if c.get("is_new", True):
                    memory.add_concept(ConceptEntry(
                        name=c.get("name", ""),
                        definition=c.get("definition", ""),
                        first_introduced=chapter.chapter_id,
                    ))
                else:
                    memory.update_concept_appearances(c.get("name", ""), chapter.chapter_id)

            for ch in data.get("characters", []):
                if ch.get("is_new", True):
                    memory.add_character(CharacterEntry(
                        name=ch.get("name", ""),
                        description=ch.get("description", ""),
                        traits=ch.get("new_traits", []),
                        first_introduced=chapter.chapter_id,
                        appearances=[chapter.chapter_id],
                        key_quotes=ch.get("new_quotes", []),
                    ))
                else:
                    memory.update_character(
                        ch["name"],
                        appearances=memory.get_characters(),
                    )

            for cb in data.get("callbacks", []):
                memory.add_callback(CallbackEntry(
                    source_chapter=chapter.chapter_id,
                    target_chapter=cb.get("target_hint", "future"),
                    reference_text=cb.get("reference_text", ""),
                    callback_text="",
                    type=cb.get("type", "foreshadow"),
                ))

            for g in data.get("glossary_terms", []):
                memory.add_glossary_term(GlossaryEntry(
                    term=g.get("term", ""),
                    definition=g.get("definition", ""),
                    chapter_first_used=chapter.chapter_id,
                ))

            # Generate a proper 200-word summary for cross-chapter memory
            summary_system = "You are a chapter summarizer. Return JSON only."
            summary_user = f"""Summarize this chapter in exactly 150-200 words for use as
cross-chapter memory context. Capture: main argument/events, key characters
mentioned, important facts introduced, and any foreshadowing planted.

CHAPTER {chapter.number}: {chapter.title}
{chapter.content[:6000]}

Return JSON: {{"summary": "150-200 word summary here"}}"""
            try:
                sum_data, _ = llm.chat_json(
                    run_id=run_id, agent_name="memory_keeper",
                    system_prompt=summary_system, user_prompt=summary_user,
                    temperature=0.2, max_tokens=400,
                )
                summary_text = sum_data.get(
                    "summary", chapter.content[:300].replace("\n", " ")
                )
            except Exception:
                summary_text = chapter.content[:300].replace("\n", " ")

            memory.save_chapter_summary(
                chapter.chapter_id, summary_text, chapter.number
            )

            _end_trace(run_id, trace,
                       f"facts={len(data.get('facts',[]))} "
                       f"concepts={len(data.get('concepts',[]))} "
                       f"glossary={len(data.get('glossary_terms',[]))}",
                       time.time() - t0, usage)
            return data, usage

        except Exception as e:
            _end_trace(run_id, trace, "extraction failed", time.time() - t0, error=str(e))
            return {}, TokenUsage()


# ─────────────────────────────────────────────────────────────────────────────
# 8. ASSEMBLER AGENT
# ─────────────────────────────────────────────────────────────────────────────

class AssemblerAgent:
    """Generates all front matter and back matter for the book."""

    def run(
        self,
        run_id: str,
        outline: BookOutline,
        chapters: list[ChapterDraft],
        memory: MemoryManager,
        brief: UserBrief,
    ) -> tuple[FrontMatter, BackMatter, TokenUsage]:
        t0 = time.time()
        trace = _start_trace(run_id, "assembler", f"Assembling {outline.title}")

        tonality_spec = get_tonality_spec(brief.tonality)
        full_memory = memory.export_full_memory()
        chapter_titles = [f"Ch {c.number}: {c.title}" for c in chapters]
        glossary = memory.get_glossary()
        callbacks = memory.get_callbacks()
        decisions = memory.get_decisions()

        chapter_summaries_text = "\n".join([
            f"Chapter {c.number} — {c.title}: {c.content[:200]}..."
            for c in chapters
        ])

        system = get_system_prompt("assembler").format(
            tonality_spec=tonality_spec
        )
        total_usage = TokenUsage()

        # ── Front matter ──────────────────────────────
        front_user = f"""Generate ALL front matter for this book:

TITLE: {outline.title}
SUBTITLE: {outline.subtitle}
AUTHOR: {brief.author_name}
TONALITY: {brief.tonality.value}
GENRE: {brief.genre.value}
TOPIC: {brief.topic}
TAGLINE: {outline.tagline}

CHAPTERS:
{chr(10).join(chapter_titles)}

THEMES: {', '.join(outline.themes)}
NARRATIVE ARC: {outline.narrative_arc}
FRONT MATTER NOTES: {outline.front_matter_notes}

CHAPTER SUMMARIES (for introduction & foreword):
{chapter_summaries_text[:2000]}

Generate JSON with keys: half_title, title_page, copyright_page, dedication,
epigraph, toc, foreword, preface, acknowledgments, introduction"""

        try:
            front_data, fu = llm.chat_json(
                run_id=run_id,
                agent_name="assembler",
                system_prompt=system,
                user_prompt=front_user,
                temperature=0.6,
                max_tokens=generation_int("max_tokens_chapter", 8000),
            )
            total_usage.total_tokens += fu.total_tokens
            total_usage.cost_usd += fu.cost_usd

            front_matter = FrontMatter(
                half_title=front_data.get("half_title", outline.title),
                title_page=front_data.get("title_page", ""),
                copyright_page=front_data.get("copyright_page", ""),
                dedication=front_data.get("dedication", ""),
                epigraph=front_data.get("epigraph", ""),
                toc=self._build_toc(outline, chapters),
                foreword=front_data.get("foreword", ""),
                preface=front_data.get("preface", ""),
                acknowledgments=front_data.get("acknowledgments", ""),
                introduction=front_data.get("introduction", ""),
            )

            def _is_thin(text, min_chars: int = 150) -> bool:
                return not text or len(str(text).strip()) < min_chars

            thin_front = [
                k for k, v in {
                    "half_title": front_matter.half_title,
                    "epigraph": front_matter.epigraph,
                    "introduction": front_matter.introduction,
                }.items()
                if _is_thin(v, 20 if k == "epigraph" else 150)
            ]
            if thin_front:
                logger.warning(f"[Assembler] Thin front matter sections: {thin_front}. Retrying.")
                front_retry_user = f"""The following front matter sections were too short or missing.
Regenerate ONLY these sections with full length (introduction: 400+ words if requested):

SECTIONS NEEDED: {thin_front}

BOOK: {outline.title}
AUTHOR: {brief.author_name}
TONALITY: {brief.tonality.value}
TOPIC: {brief.topic}

Return JSON with ONLY the keys: {thin_front}
Each value must be a complete prose string, not null, not empty."""
                try:
                    retry_front, rfu = llm.chat_json(
                        run_id=run_id, agent_name="assembler",
                        system_prompt=system, user_prompt=front_retry_user,
                        temperature=0.65, max_tokens=4000,
                    )
                    for k in thin_front:
                        if retry_front.get(k) and len(str(retry_front[k]).strip()) > 20:
                            setattr(front_matter, k, retry_front[k])
                    total_usage.total_tokens += rfu.total_tokens
                    total_usage.cost_usd += rfu.cost_usd
                except Exception as retry_err:
                    logger.warning(f"[Assembler] Front matter retry failed: {retry_err}")

            if not front_matter.epigraph or len(front_matter.epigraph.strip()) < 20:
                epigraph_user = f"""Write a single powerful epigraph (1–2 lines) for this book.
It must be original — do NOT attribute to a real person.
Use attribution like "— Anonymous" or "— [fictional sage]" or leave unattributed.

Book: {outline.title}
Tonality: {brief.tonality.value}
Theme: {', '.join(outline.themes[:3])}

Return JSON: {{"epigraph": "The quote line here\\n— Attribution"}}"""
                try:
                    epig_data, _ = llm.chat_json(
                        run_id=run_id, agent_name="assembler",
                        system_prompt=system, user_prompt=epigraph_user,
                        temperature=0.8, max_tokens=200,
                    )
                    front_matter.epigraph = epig_data.get("epigraph", "")
                except Exception:
                    front_matter.epigraph = (
                        "Every journey begins with a single page.\n— Anonymous"
                    )
        except Exception as e:
            logger.warning(f"[Assembler] Front matter failed: {e}")
            front_matter = FrontMatter(
                half_title=outline.title,
                toc=self._build_toc(outline, chapters),
            )

        # ── Back matter ──────────────────────────────
        glossary_terms = "\n".join([f"- {g.term}: {g.definition}" for g in glossary])
        refs = self._build_references(full_memory)

        back_user = f"""Generate ALL back matter for this book:

TITLE: {outline.title}
AUTHOR: {brief.author_name}
TONALITY: {brief.tonality.value}
TOPIC: {brief.topic}

BACK MATTER NOTES: {outline.back_matter_notes}

GLOSSARY TERMS FROM MEMORY:
{glossary_terms[:2000]}

CHAPTER SUMMARIES (for afterword):
{chapter_summaries_text[:1500]}

Generate JSON with keys: afterword, appendix, glossary, references, about_author, back_cover_copy"""

        try:
            back_data, bu = llm.chat_json(
                run_id=run_id,
                agent_name="assembler",
                system_prompt=system,
                user_prompt=back_user,
                temperature=0.6,
                max_tokens=6000,
            )
            total_usage.total_tokens += bu.total_tokens
            total_usage.cost_usd += bu.cost_usd

            def _is_thin(text, min_chars: int = 150) -> bool:
                return not text or len(str(text).strip()) < min_chars

            thin_sections = [
                k for k, v in back_data.items()
                if _is_thin(v) and k in ("afterword", "about_author", "back_cover_copy")
            ]

            if thin_sections:
                logger.warning(f"[Assembler] Thin back matter sections: {thin_sections}. Retrying.")
                thin_retry_user = f"""The following back matter sections were too short or missing.
Regenerate ONLY these sections with full length (afterword: 400+ words,
about_author: 250+ words, back_cover_copy: 180+ words):

SECTIONS NEEDED: {thin_sections}

BOOK: {outline.title}
AUTHOR: {brief.author_name}
TONALITY: {brief.tonality.value}
TOPIC: {brief.topic}

Return JSON with ONLY the keys: {thin_sections}
Each value must be a complete prose string, not null, not empty."""

                try:
                    retry_data, ru = llm.chat_json(
                        run_id=run_id, agent_name="assembler",
                        system_prompt=system, user_prompt=thin_retry_user,
                        temperature=0.65, max_tokens=4000,
                    )
                    for k in thin_sections:
                        if retry_data.get(k) and len(str(retry_data[k]).strip()) > 100:
                            back_data[k] = retry_data[k]
                    total_usage.total_tokens += ru.total_tokens
                    total_usage.cost_usd += ru.cost_usd
                except Exception as retry_err:
                    logger.warning(f"[Assembler] Back matter retry failed: {retry_err}")

            back_matter = BackMatter(
                afterword=coerce_to_prose(back_data.get("afterword"), ""),
                appendix=coerce_to_prose(back_data.get("appendix"), ""),
                glossary=coerce_to_prose(back_data.get("glossary"), glossary_terms),
                references=coerce_to_prose(back_data.get("references"), refs),
                about_author=coerce_to_prose(back_data.get("about_author"), ""),
                back_cover_copy=coerce_to_prose(back_data.get("back_cover_copy"), ""),
            )
        except Exception as e:
            logger.warning(f"[Assembler] Back matter failed: {e}")
            back_matter = BackMatter(
                glossary=glossary_terms,
                references=refs,
            )

        _end_trace(run_id, trace,
                   f"Front+Back matter assembled for '{outline.title}'",
                   time.time() - t0, total_usage)
        logger.success(f"[Assembler] Book assembled: {outline.title}")
        return front_matter, back_matter, total_usage

    def _build_toc(self, outline: BookOutline, chapters: list[ChapterDraft]) -> str:
        """Build a formatted Table of Contents with roman numeral front matter."""
        lines = ["TABLE OF CONTENTS", ""]
        # Front matter with roman numerals
        front_items = [
            ("Half-Title", "i"),
            ("Title Page", "ii"),
            ("Copyright", "iii"),
            ("Dedication", "iv"),
            ("Epigraph", "v"),
            ("Foreword", "vi"),
            ("Preface", "viii"),
            ("Acknowledgments", "x"),
            ("Introduction", "xi"),
        ]
        for title, page in front_items:
            lines.append(f"  {title:<40} {page}")

        lines.append("")
        lines.append("BODY")
        lines.append("")

        # Chapters with arabic numerals (start at 1 from Introduction)
        page_num = 1
        for ch in chapters:
            lines.append(f"  Chapter {ch.number}: {ch.title:<35} {page_num}")
            page_num += max(1, ch.word_count // 300)

        lines.append("")
        lines.append("BACK MATTER")
        lines.append("")
        back_items = ["Afterword", "Appendix", "Glossary", "References", "About the Author"]
        for item in back_items:
            lines.append(f"  {item:<40} {page_num}")
            page_num += 5

        return "\n".join(lines)

    def _build_references(self, memory) -> str:
        """Build references section from fact registry (no fabricated citations)."""
        lines = ["REFERENCES", "", "Note: This book draws on research from the following source categories:"]
        source_types = set()
        for fact in memory.facts:
            if fact.source and fact.source != "chapter":
                source_types.add(fact.source)
        for src in sorted(source_types):
            lines.append(f"  - {src}")
        lines.append("")
        lines.append("All statistical claims reflect available research at time of writing.")
        lines.append("Readers are encouraged to consult primary sources for the most current data.")
        return "\n".join(lines)


# ─────────────────────────────────────────────────────────────────────────────
# 9. EVALUATOR AGENT
# ─────────────────────────────────────────────────────────────────────────────

class EvaluatorAgent:
    """Automated book quality evaluation."""

    def run(
        self,
        run_id: str,
        front: FrontMatter,
        chapters: list[ChapterDraft],
        back: BackMatter,
        brief: UserBrief,
        memory: MemoryManager,
    ) -> EvalReport:
        t0 = time.time()
        trace = _start_trace(run_id, "evaluator", f"Evaluating {len(chapters)} chapters")

        report = EvalReport(run_id=run_id)

        # ── 1. Structural Completeness ─────────────
        struct_score, struct_failures = self._check_structure(front, chapters, back)
        report.structural_completeness = struct_score
        report.results.append(EvalResult(
            run_id=run_id, dimension="structural_completeness",
            score=struct_score, failures=struct_failures
        ))

        # ── 2. AI-Tell Detection ──────────────────
        all_text = " ".join([c.content for c in chapters[:3]])  # sample first 3
        tell_score, found_tells = self._check_ai_tells(all_text)
        report.ai_tell_score = tell_score
        report.results.append(EvalResult(
            run_id=run_id, dimension="ai_tell_detection",
            score=tell_score, failures=found_tells
        ))

        # ── 3. Tonality Fidelity (LLM judge) ──────
        tonal_score = self._check_tonality_llm(run_id, chapters, brief)
        report.tonality_fidelity = tonal_score
        report.results.append(EvalResult(
            run_id=run_id, dimension="tonality_fidelity",
            score=tonal_score
        ))

        # ── 4. Fact Coverage ──────────────────────
        fact_score = self._check_fact_coverage(memory)
        report.fact_coverage = fact_score
        report.results.append(EvalResult(
            run_id=run_id, dimension="fact_coverage",
            score=fact_score
        ))

        # ── 5. Callback Recall ────────────────────
        cb_score, missing_cbs = self._check_callbacks(chapters, memory)
        report.callback_recall = cb_score
        report.results.append(EvalResult(
            run_id=run_id, dimension="callback_recall",
            score=cb_score, failures=missing_cbs
        ))

        # Overall
        scores = [struct_score, tell_score, tonal_score, fact_score, cb_score]
        report.overall_score = sum(scores) / len(scores)

        _end_trace(run_id, trace,
                   f"Overall: {report.overall_score:.2f}/5",
                   time.time() - t0)
        logger.success(f"[Evaluator] Score: {report.overall_score:.2f}/5")
        return report

    def _check_structure(self, front: FrontMatter, chapters: list[ChapterDraft],
                          back: BackMatter) -> tuple[float, list[str]]:
        score = 5.0
        failures = []
        checks = [
            (front.half_title, "half_title"),
            (front.title_page, "title_page"),
            (front.copyright_page, "copyright_page"),
            (front.dedication, "dedication"),
            (front.epigraph, "epigraph"),
            (front.toc, "table_of_contents"),
            (front.foreword, "foreword"),
            (front.preface, "preface"),
            (front.acknowledgments, "acknowledgments"),
            (front.introduction, "introduction"),
            (back.afterword, "afterword"),
            (back.appendix, "appendix"),
            (back.glossary, "glossary"),
            (back.references, "references"),
            (back.about_author, "about_author"),
            (back.back_cover_copy, "back_cover_copy"),
        ]
        for content, name in checks:
            if not content or len(content.strip()) < 50:
                score -= 0.3
                failures.append(f"Missing or thin: {name}")

        if len(chapters) == 0:
            score -= 2.0
            failures.append("No chapters generated")

        return max(0.0, score), failures

    def _check_ai_tells(self, text: str) -> tuple[float, list[str]]:
        text_lower = text.lower()
        found = [t for t in AI_TELL_BLACKLIST if t.lower() in text_lower]
        score = max(0.0, 5.0 - len(set(found)) * 0.5)
        return score, list(set(found))

    def _check_tonality_llm(
        self, run_id: str, chapters: list[ChapterDraft], brief: UserBrief
    ) -> float:
        if not chapters:
            return 0.0
        sample = chapters[0].content[:1500]
        system = get_system_prompt("evaluator")
        user = f"""Score tonality fidelity (0-5) for this text.
Target tonality: {brief.tonality.value}
Tonality spec: {get_tonality_spec(brief.tonality)}

TEXT SAMPLE:
{sample}

Return JSON: {{"score": 4.2, "reason": "..."}}"""
        try:
            data, _ = llm.chat_json(
                run_id=run_id, agent_name="evaluator",
                system_prompt=system, user_prompt=user,
                temperature=0.1, max_tokens=200,
            )
            return float(data.get("score", 3.0))
        except:
            return 3.0

    def _check_fact_coverage(self, memory: MemoryManager) -> float:
        facts = memory.get_facts()
        if not facts:
            return 3.0  # no facts to check
        verified = sum(1 for f in facts if f.verified)
        ratio = verified / len(facts) if facts else 0
        return min(5.0, 2.5 + ratio * 2.5)

    def _check_callbacks(
        self, chapters: list[ChapterDraft], memory: MemoryManager
    ) -> tuple[float, list[str]]:
        callbacks = memory.get_callbacks()
        if not callbacks:
            return 3.0, ["No callbacks planted"]
        chapter_texts = {c.chapter_id: c.content.lower() for c in chapters}
        verified, missing = [], []
        for cb in callbacks:
            tgt = cb.target_chapter
            ref = cb.reference_text[:50].lower().strip() if cb.reference_text else ""
            if not ref or len(ref) < 8 or tgt == "future":
                continue
            if tgt in chapter_texts:
                fragments = [
                    ref[i:i + 15] for i in range(0, max(1, len(ref) - 14), 8)
                ]
                found = any(
                    frag in chapter_texts[tgt]
                    for frag in fragments
                    if len(frag) >= 8
                )
                if found:
                    verified.append(cb.source_chapter)
                else:
                    missing.append(
                        f"Callback from {cb.source_chapter} not found in {tgt}"
                    )
        total = len(verified) + len(missing)
        score = 5.0 if total == 0 else round(2.5 + (len(verified) / total) * 2.5, 2)
        return score, missing


# ─────────────────────────────────────────────────────────────────────────────
# 10. TONALITY CALIBRATOR AGENT
# ─────────────────────────────────────────────────────────────────────────────

class TonalityCalibrator:
    """Generates tonality fingerprints and DPO-style preference pairs."""

    def run(
        self,
        run_id: str,
        tonality: Tonality,
        sample_chapters: list[ChapterDraft],
        memory: MemoryManager,
    ) -> tuple[TonalityFingerprint, TokenUsage]:
        t0 = time.time()
        trace = _start_trace(run_id, "tonality_calibrator",
                              f"Calibrating {tonality.value}")

        if not sample_chapters:
            fp = TonalityFingerprint(tonality=tonality)
            memory.save_tonality_fingerprint(fp)
            return fp, TokenUsage()

        sample = sample_chapters[0].content[:2000]
        system = get_system_prompt("tonality_calibrator")
        user = f"""Analyze this sample for {tonality.value} tonality.

SAMPLE:
{sample}

Extract fingerprint and generate 2 preference pairs."""

        try:
            data, usage = llm.chat_json(
                run_id=run_id, agent_name="tonality_calibrator",
                system_prompt=system, user_prompt=user,
                temperature=0.3, max_tokens=2000,
            )
            fp_data = data.get("fingerprint", {})
            fp = TonalityFingerprint(
                tonality=tonality,
                sentence_avg_length=fp_data.get("sentence_avg_length", 18.0),
                vocabulary_complexity=fp_data.get("vocabulary_complexity", 0.4),
                second_person_ratio=fp_data.get("second_person_ratio", 0.2),
                exemplar_phrases=fp_data.get("exemplar_phrases", []),
                forbidden_phrases=fp_data.get("forbidden_phrases", []),
                tone_markers=fp_data.get("tone_markers", []),
            )
            memory.save_tonality_fingerprint(fp)

            # Save preference pairs to disk for potential DPO training
            self._save_preference_pairs(run_id, data.get("preference_pairs", []), tonality)

            _end_trace(run_id, trace, f"Fingerprint: {tonality.value}",
                       time.time() - t0, usage)
            return fp, usage

        except Exception as e:
            _end_trace(run_id, trace, "calibration failed", time.time() - t0, error=str(e))
            fp = TonalityFingerprint(tonality=tonality)
            memory.save_tonality_fingerprint(fp)
            return fp, TokenUsage()

    def _save_preference_pairs(self, run_id: str, pairs: list, tonality: Tonality):
        import json
        out_dir = get_settings().output_dir / "traces" / run_id
        out_dir.mkdir(parents=True, exist_ok=True)
        with open(out_dir / f"preference_pairs_{tonality.value}.json", "w") as f:
            json.dump(pairs, f, indent=2)