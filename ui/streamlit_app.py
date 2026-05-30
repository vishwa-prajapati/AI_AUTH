"""
AIuthor Web UI — live book configuration, RAG explorer, assessment tests.

Run: python main.py --ui
     streamlit run ui/streamlit_app.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

# UTF-8 stdio before Streamlit/loguru/Rich (fixes Windows charmap / U+25BA errors)
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from utils.win_encoding import configure_utf8_stdio

configure_utf8_stdio()

import streamlit as st

try:
    from core.config import CONFIG_DIR, get_settings
    from core.logging import setup_logging
    from models import Genre, Tonality
    from services.book_config import get_book_config
    from services.test_cases import TestCaseLoader, load_user_brief
    from utils.observability import obs_store

    _IMPORT_ERROR = None
except Exception as _exc:
    _IMPORT_ERROR = _exc
    CONFIG_DIR = ROOT / "config"
    get_settings = None  # type: ignore
    Genre = Tonality = None  # type: ignore
    book_cfg = None
    defaults = {}
    settings = None

st.set_page_config(
    page_title="AIuthor",
    page_icon="📚",
    layout="wide",
    initial_sidebar_state="expanded",
)

if _IMPORT_ERROR is not None:
    st.error("AIuthor failed to load. Fix the error below and refresh the page.")
    st.exception(_IMPORT_ERROR)
    st.stop()

setup_logging(log_level="WARNING", log_dir=None)
settings = get_settings()
book_cfg = get_book_config()
defaults = book_cfg.defaults

st.markdown("""
<style>
    .main-header { font-size: 2rem; font-weight: 700; margin-bottom: 0.2rem; }
    .sub-header { color: #666; margin-bottom: 1.5rem; }
    div[data-testid="stMetric"] { background: #f8f9fb; padding: 0.75rem; border-radius: 8px; }
</style>
""", unsafe_allow_html=True)

st.markdown('<p class="main-header">AIuthor</p>', unsafe_allow_html=True)
st.markdown(
    '<p class="sub-header">Agentic book pipeline · RAG-grounded research · PDF/DOCX export</p>',
    unsafe_allow_html=True,
)

preset_key = "(none)"

with st.sidebar:
    st.header("Settings")
    st.markdown(f"**Config:** `{CONFIG_DIR / 'book_generation.yaml'}`")
    st.markdown(f"**Vector store:** `{settings.vector_store_path}`")
    rag_ok = bool(settings.tavily_api_key)
    st.metric("Tavily (web RAG)", "Connected" if rag_ok else "Not set")
    if not rag_ok:
        st.caption("Add `TAVILY_API_KEY` to `.env` for web search ingestion.")
    st.metric("Groq API", "Ready" if settings.groq_api_key else "Missing")
    st.markdown("---")
    st.markdown("**Limits**")
    st.write(f"Chapters: {book_cfg.min_chapters}–{book_cfg.max_chapters}")
    st.write(f"Words/ch: {book_cfg.min_words_per_chapter:,}–{book_cfg.max_words_per_chapter:,}")
    if book_cfg.presets:
        preset_key = st.selectbox("Preset", ["(none)"] + list(book_cfg.presets.keys()))
    else:
        preset_key = "(none)"

if preset_key and preset_key != "(none)" and preset_key in book_cfg.presets:
    for k, v in book_cfg.presets[preset_key].items():
        if k != "label":
            st.session_state[f"field_{k}"] = v

(
    tab_live,
    tab_rag,
    tab_tests,
    tab_status,
    tab_outputs,
    tab_config,
) = st.tabs([
    "Generate book",
    "RAG explorer",
    "Assessment tests",
    "Run status",
    "Outputs",
    "Config",
])

with tab_live:
    st.subheader("Configure your book")
    with st.form("live_brief_form"):
        c1, c2 = st.columns(2)
        with c1:
            topic = st.text_input(
                "Topic *",
                st.session_state.get("field_topic", defaults.get("topic") or ""),
            )
            reader = st.text_area(
                "Reader profile *",
                st.session_state.get("field_reader_profile", defaults.get("reader_profile") or ""),
                height=100,
            )
            genre = st.selectbox("Genre", [g.value for g in Genre])
            tonality = st.selectbox("Tonality", [t.value for t in Tonality])
        with c2:
            chapters = st.number_input(
                "Chapters",
                book_cfg.min_chapters,
                book_cfg.max_chapters,
                int(defaults.get("num_chapters", book_cfg.default_chapters)),
            )
            words = st.number_input(
                "Words per chapter",
                book_cfg.min_words_per_chapter,
                book_cfg.max_words_per_chapter,
                int(defaults.get("words_per_chapter", book_cfg.default_words_per_chapter)),
                step=100,
            )
            author = st.text_input("Author", defaults.get("author_name", "AIuthor"))
            title = st.text_input("Book title (optional)", defaults.get("book_title") or "")
            subtitle = st.text_input("Subtitle (optional)", defaults.get("subtitle") or "")

        char_default = defaults.get("characters") or []
        char_text = "\n".join(char_default) if isinstance(char_default, list) else str(char_default)
        characters_raw = st.text_area("Characters (one per line)", char_text, height=80)
        instructions = st.text_area("Special instructions", defaults.get("special_instructions") or "", height=80)
        resume_id = st.text_input("Resume run ID (optional)", "")
        submitted = st.form_submit_button("Generate book", type="primary", use_container_width=True)

    if submitted:
        if not settings.groq_api_key:
            st.error("Set `GROQ_API_KEY` in `.env` before generating.")
        elif not topic.strip():
            st.error("Topic is required.")
        else:
            try:
                from orchestrator import Orchestrator

                brief = load_user_brief({
                    "topic": topic.strip(),
                    "reader_profile": reader.strip(),
                    "genre": genre,
                    "tonality": tonality,
                    "num_chapters": int(chapters),
                    "words_per_chapter": int(words),
                    "author_name": author.strip() or "AIuthor",
                    "book_title": title.strip() or None,
                    "subtitle": subtitle.strip() or None,
                    "special_instructions": instructions.strip() or None,
                    "characters": characters_raw,
                })
                if resume_id.strip():
                    brief.run_id = resume_id.strip()
                st.info(f"Run ID: `{brief.run_id}`")
                with st.spinner("Pipeline running — planner, research (RAG), write, export..."):
                    book = Orchestrator().generate_book(brief, resume=bool(resume_id.strip()))
                    st.success(f"**{book.outline.title}** — {len(book.chapters)} chapters")
                    st.session_state["last_run_id"] = brief.run_id
                    run_dir = settings.output_dir / "books" / brief.run_id
                    for ext in (".pdf", ".docx", ".txt"):
                        matches = list(run_dir.glob(f"*{ext}"))
                        if matches:
                            st.download_button(
                                f"Download {ext.upper()}",
                                matches[0].read_bytes(),
                                file_name=matches[0].name,
                                key=f"dl_{ext}_{brief.run_id}",
                            )
            except Exception as exc:
                st.error(str(exc))
                st.exception(exc)

with tab_rag:
    st.subheader("RAG — per assessment PDF")
    st.markdown(
        """
**Assessment requirement:** chunking, embedding, vector store (ChromaDB), top-k,
**hybrid dense/BM25**, **reranking**, grounded non-fiction facts.

Agents call RAG **tools** during book generation:
`web_search_and_ingest` -> `retrieve` (hybrid + rerank) -> Researcher/Writer prompts.
        """
    )

    rag_run = st.text_input("Run ID", st.session_state.get("last_run_id", "") or "demo-run")

    st.markdown("#### 1. Reference sources (optional PDFs for grounding)")
    st.caption("Upload finance guides, articles, or notes. Ingested into the **corpus** namespace at pipeline start.")
    uploaded = st.file_uploader(
        "Reference files (PDF, TXT, MD)",
        type=["pdf", "txt", "md"],
        accept_multiple_files=True,
    )
    if st.button("Save & ingest reference sources", use_container_width=True) and rag_run:
        from services.rag.sources import bootstrap_run_sources, sources_dir_for_run

        dest = sources_dir_for_run(rag_run)
        dest.mkdir(parents=True, exist_ok=True)
        for uf in uploaded or []:
            (dest / uf.name).write_bytes(uf.getvalue())
        n = bootstrap_run_sources(rag_run)
        st.success(f"Ingested **{n}** chunks into corpus for run `{rag_run}`")

    st.markdown("#### 2. Test retrieval (same tools as agents)")
    rag_ns = st.text_input("Chapter namespace", "ch_01")
    rag_query = st.text_input("Query", "emergency fund savings young adults")

    if st.button("Run RAG tool chain", use_container_width=True) and rag_run:
        from services.rag.tools import get_rag_tools

        tools = get_rag_tools(rag_run)
        ctx, hits = tools.tool_research_grounding(
            rag_ns, rag_query, topic=rag_query, genre="non_fiction", agent_name="ui",
        )
        st.write(f"Corpus chunks indexed: **{tools.corpus_chunk_count()}**")
        if not hits:
            st.warning("No hits — upload reference PDFs and/or set TAVILY_API_KEY for web search.")
        for i, h in enumerate(hits, 1):
            with st.expander(f"[{i}] score={h.score:.3f}"):
                st.write(h.text[:1000])
        if ctx:
            st.text_area("Formatted context (passed to Researcher)", ctx, height=200)

with tab_tests:
    st.subheader("Assessment samples (PDF rubric)")
    case = st.selectbox("Test case", TestCaseLoader.list_cases())
    with st.expander("Brief preview"):
        st.json({k: v for k, v in TestCaseLoader.get_raw(case).items() if k != "id"})
    if st.button("Run assessment test", type="primary"):
        if not settings.groq_api_key:
            st.error("Set GROQ_API_KEY in .env")
        else:
            from orchestrator import Orchestrator

            brief = TestCaseLoader.to_brief(case)
            with st.spinner(f"Running {case}..."):
                try:
                    book = Orchestrator().generate_book(brief)
                    st.success(f"Done: {book.outline.title}")
                    st.session_state["last_run_id"] = brief.run_id
                except Exception as exc:
                    st.error(str(exc))
                    st.exception(exc)

with tab_status:
    from orchestrator import get_run_status

    run_id = st.text_input("Run ID", st.session_state.get("last_run_id", ""))
    if st.button("Check status") and run_id:
        status = get_run_status(run_id)
        if status:
            st.json(status.model_dump())
        else:
            st.warning("Unknown run.")
    trace_dir = settings.output_dir / "traces" / (run_id or "")
    if run_id and trace_dir.exists():
        eval_file = trace_dir / "eval_report.json"
        if eval_file.exists():
            st.subheader("Eval report")
            st.json(json.loads(eval_file.read_text(encoding="utf-8")))

with tab_outputs:
    run_id = st.text_input("Output run ID", st.session_state.get("last_run_id", ""))
    if run_id:
        run_dir = settings.output_dir / "books" / run_id
        if not run_dir.exists():
            st.warning(f"No folder: `{run_dir}`")
        else:
            st.markdown(f"**Folder:** `{run_dir}`")
            if st.button("Rebuild PDF/DOCX from saved JSON"):
                import subprocess

                r = subprocess.run(
                    [sys.executable, "rebuild_outputs.py", "--run-id", run_id],
                    cwd=str(ROOT),
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                )
                if r.returncode == 0:
                    st.success("Rebuilt. Refresh file list.")
                    st.code(r.stdout)
                else:
                    st.error(r.stderr or r.stdout)
            for f in sorted(run_dir.iterdir()):
                col_a, col_b = st.columns([3, 1])
                col_a.write(f"**{f.name}** — {f.stat().st_size // 1024} KB")
                if f.suffix in (".pdf", ".docx", ".txt"):
                    col_b.download_button("Download", f.read_bytes(), f.name, key=f"out_{f.name}")
                if f.suffix == ".txt" and f.stat().st_size < 500_000:
                    with st.expander(f"Preview · {f.name}"):
                        st.text(f.read_text(encoding="utf-8", errors="replace")[:12000])

with tab_config:
    st.code((CONFIG_DIR / "book_generation.yaml").read_text(encoding="utf-8"), language="yaml")
    st.code((CONFIG_DIR / "rag.yaml").read_text(encoding="utf-8"), language="yaml")
