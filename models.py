"""
AIuthor Data Models - All Pydantic schemas for the system
"""
from __future__ import annotations
from enum import Enum
from typing import Any, Optional
from pydantic import BaseModel, Field
from datetime import datetime
import uuid


# ─────────────────────────────────────────────
# Enumerations
# ─────────────────────────────────────────────

class Tonality(str, Enum):
    CONVERSATIONAL = "conversational"
    ACADEMIC = "academic"
    STORYTELLER = "storyteller"
    MOTIVATIONAL = "motivational"
    WITTY = "witty"


class Genre(str, Enum):
    NON_FICTION = "non_fiction"
    SELF_HELP = "self_help"
    FICTION = "fiction"
    NOVELLA = "novella"
    BUSINESS = "business"
    EDUCATIONAL = "educational"


class AgentStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    RETRYING = "retrying"


# ─────────────────────────────────────────────
# User Brief
# ─────────────────────────────────────────────

class UserBrief(BaseModel):
    run_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    topic: str
    reader_profile: str
    genre: Genre = Genre.NON_FICTION
    tonality: Tonality = Tonality.CONVERSATIONAL
    num_chapters: int = Field(default=10, ge=1, le=30)
    words_per_chapter: int = Field(default=2500, ge=500, le=10000)
    author_name: str = "AIuthor"
    book_title: Optional[str] = None
    subtitle: Optional[str] = None
    special_instructions: Optional[str] = None
    characters: list[str] = Field(default_factory=list)  # For fiction
    created_at: datetime = Field(default_factory=datetime.utcnow)


# ─────────────────────────────────────────────
# Memory Models
# ─────────────────────────────────────────────

class FactEntry(BaseModel):
    fact_id: str = Field(default_factory=lambda: str(uuid.uuid4())[:8])
    claim: str
    source: str
    chapter_ref: str
    verified: bool = False
    confidence: float = 1.0
    citations: list[str] = Field(default_factory=list)


class ConceptEntry(BaseModel):
    concept_id: str = Field(default_factory=lambda: str(uuid.uuid4())[:8])
    name: str
    definition: str
    first_introduced: str  # chapter_id
    appearances: list[str] = Field(default_factory=list)
    related_concepts: list[str] = Field(default_factory=list)


class CharacterEntry(BaseModel):
    character_id: str = Field(default_factory=lambda: str(uuid.uuid4())[:8])
    name: str
    description: str
    traits: list[str] = Field(default_factory=list)
    arc: str = ""
    first_introduced: str
    appearances: list[str] = Field(default_factory=list)
    key_quotes: list[str] = Field(default_factory=list)


class CallbackEntry(BaseModel):
    callback_id: str = Field(default_factory=lambda: str(uuid.uuid4())[:8])
    source_chapter: str
    target_chapter: str
    reference_text: str
    callback_text: str
    type: str  # "foreshadow", "callback", "echo", "mirror"


class GlossaryEntry(BaseModel):
    term: str
    definition: str
    chapter_first_used: str
    tonality_definition: dict[str, str] = Field(default_factory=dict)


class TonalityFingerprint(BaseModel):
    tonality: Tonality
    sentence_avg_length: float = 0.0
    vocabulary_complexity: float = 0.0
    second_person_ratio: float = 0.0
    exemplar_phrases: list[str] = Field(default_factory=list)
    forbidden_phrases: list[str] = Field(default_factory=list)
    tone_markers: list[str] = Field(default_factory=list)


class DecisionLogEntry(BaseModel):
    decision_id: str = Field(default_factory=lambda: str(uuid.uuid4())[:8])
    agent: str
    decision: str
    rationale: str
    alternatives_considered: list[str] = Field(default_factory=list)
    impact: str
    timestamp: datetime = Field(default_factory=datetime.utcnow)


class BookMemory(BaseModel):
    """Master memory object for a book run"""
    run_id: str
    brief: UserBrief
    facts: list[FactEntry] = Field(default_factory=list)
    concepts: list[ConceptEntry] = Field(default_factory=list)
    characters: list[CharacterEntry] = Field(default_factory=list)
    callbacks: list[CallbackEntry] = Field(default_factory=list)
    glossary: list[GlossaryEntry] = Field(default_factory=list)
    tonality_fingerprint: Optional[TonalityFingerprint] = None
    decision_log: list[DecisionLogEntry] = Field(default_factory=list)
    chapter_summaries: dict[str, str] = Field(default_factory=dict)
    chapter_order: list[str] = Field(default_factory=list)
    updated_at: datetime = Field(default_factory=datetime.utcnow)


# ─────────────────────────────────────────────
# Book Structure Models
# ─────────────────────────────────────────────

class ChapterOutline(BaseModel):
    chapter_id: str
    number: int
    title: str
    subtitle: Optional[str] = None
    summary: str
    key_points: list[str] = Field(default_factory=list)
    research_queries: list[str] = Field(default_factory=list)
    callback_opportunities: list[str] = Field(default_factory=list)
    estimated_words: int = 2500


class BookOutline(BaseModel):
    run_id: str
    title: str
    subtitle: str
    tagline: str
    chapters: list[ChapterOutline] = Field(default_factory=list)
    themes: list[str] = Field(default_factory=list)
    narrative_arc: str = ""
    front_matter_notes: str = ""
    back_matter_notes: str = ""


class ResearchResult(BaseModel):
    query: str
    facts: list[str] = Field(default_factory=list)
    sources: list[str] = Field(default_factory=list)
    key_statistics: list[str] = Field(default_factory=list)
    expert_quotes: list[str] = Field(default_factory=list)
    raw_context: str = ""


class ChapterDraft(BaseModel):
    chapter_id: str
    run_id: str
    number: int
    title: str
    content: str
    word_count: int = 0
    tonality: Tonality
    version: int = 1
    research_used: list[str] = Field(default_factory=list)
    callbacks_made: list[str] = Field(default_factory=list)
    concepts_introduced: list[str] = Field(default_factory=list)
    facts_used: list[str] = Field(default_factory=list)


class FrontMatter(BaseModel):
    half_title: str = ""
    title_page: str = ""
    copyright_page: str = ""
    dedication: str = ""
    epigraph: str = ""
    toc: str = ""
    foreword: str = ""
    preface: str = ""
    acknowledgments: str = ""
    introduction: str = ""


class BackMatter(BaseModel):
    afterword: str = ""
    appendix: str = ""
    glossary: str = ""
    references: str = ""
    about_author: str = ""
    back_cover_copy: str = ""


class FullBook(BaseModel):
    run_id: str
    brief: UserBrief
    outline: BookOutline
    front_matter: FrontMatter
    chapters: list[ChapterDraft] = Field(default_factory=list)
    back_matter: BackMatter
    memory: Optional[BookMemory] = None
    completed_at: datetime = Field(default_factory=datetime.utcnow)


# ─────────────────────────────────────────────
# Observability Models
# ─────────────────────────────────────────────

class TokenUsage(BaseModel):
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    model: str = ""
    cost_usd: float = 0.0


class AgentTrace(BaseModel):
    trace_id: str = Field(default_factory=lambda: str(uuid.uuid4())[:8])
    run_id: str
    agent_name: str
    status: AgentStatus = AgentStatus.PENDING
    input_summary: str = ""
    output_summary: str = ""
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    duration_seconds: float = 0.0
    token_usage: TokenUsage = Field(default_factory=TokenUsage)
    error: Optional[str] = None
    retries: int = 0


class PromptLog(BaseModel):
    log_id: str = Field(default_factory=lambda: str(uuid.uuid4())[:8])
    run_id: str
    agent_name: str
    model: str
    system_prompt: str
    user_prompt: str
    response: str
    token_usage: TokenUsage
    timestamp: datetime = Field(default_factory=datetime.utcnow)


class MemoryIOLog(BaseModel):
    log_id: str = Field(default_factory=lambda: str(uuid.uuid4())[:8])
    run_id: str
    agent_name: str
    operation: str  # "read" | "write" | "update"
    key: str
    value_summary: str
    timestamp: datetime = Field(default_factory=datetime.utcnow)


class RunObservability(BaseModel):
    run_id: str
    agent_traces: list[AgentTrace] = Field(default_factory=list)
    prompt_logs: list[PromptLog] = Field(default_factory=list)
    memory_io_logs: list[MemoryIOLog] = Field(default_factory=list)
    total_tokens: int = 0
    total_cost_usd: float = 0.0
    total_duration_seconds: float = 0.0


# ─────────────────────────────────────────────
# Eval Models
# ─────────────────────────────────────────────

class EvalResult(BaseModel):
    eval_id: str = Field(default_factory=lambda: str(uuid.uuid4())[:8])
    run_id: str
    dimension: str
    score: float  # 0-5
    max_score: float = 5.0
    details: str = ""
    passed: bool = True
    failures: list[str] = Field(default_factory=list)


class EvalReport(BaseModel):
    run_id: str
    results: list[EvalResult] = Field(default_factory=list)
    overall_score: float = 0.0
    structural_completeness: float = 0.0
    tonality_fidelity: float = 0.0
    ai_tell_score: float = 0.0
    fact_coverage: float = 0.0
    callback_recall: float = 0.0
    generated_at: datetime = Field(default_factory=datetime.utcnow)


# ─────────────────────────────────────────────
# API Request/Response Models
# ─────────────────────────────────────────────

class GenerateBookRequest(BaseModel):
    topic: str
    reader_profile: str
    genre: Genre = Genre.NON_FICTION
    tonality: Tonality = Tonality.CONVERSATIONAL
    num_chapters: int = 10
    words_per_chapter: int = 2500
    author_name: str = "AIuthor"
    book_title: Optional[str] = None
    special_instructions: Optional[str] = None
    characters: list[str] = Field(default_factory=list)


class GenerateBookResponse(BaseModel):
    run_id: str
    status: str
    message: str
    estimated_time_minutes: float = 0.0


class RunStatusResponse(BaseModel):
    run_id: str
    status: str
    progress_percent: float = 0.0
    current_agent: str = ""
    completed_chapters: int = 0
    total_chapters: int = 0
    error: Optional[str] = None