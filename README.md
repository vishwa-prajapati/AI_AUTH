# AIuthor — Production Agentic Book Pipeline

Multi-agent orchestration for publication-ready books (assessment deliverable: Tests A–D, prompts dossier, PDF/DOCX, observability).

## Architecture

```
┌─────────────┐     ┌──────────────────────────────────────────────────┐
│  CLI / UI   │────►│  Orchestrator (DAG)                               │
│  FastAPI    │     │  Planner → Researcher → Writer → Humanizer →     │
└─────────────┘     │  Editor → FactChecker → MemoryKeeper → Assembler  │
                    └───────────────┬──────────────────────────────────┘
                                    │
                    ┌───────────────▼───────────────┐
                    │  Groq LLM │ SQLite Memory │ Obs │
                    └───────────────────────────────┘
```

| Layer | Path | Responsibility |
|-------|------|----------------|
| **Core** | `core/` | Settings (`pydantic-settings`), structured logging, exceptions |
| **Config** | `config/*.yaml` | Pipeline limits, test cases (no hardcoded briefs) |
| **Prompts** | `prompts/instructions.yaml` | Agent instructions only (YAML) |
| **Agents** | `agents/` | Planner, Writer, Humanizer, … |
| **Orchestrator** | `orchestrator/` | DAG, checkpoints, resume |
| **Output** | `output/` | PDF, DOCX, TXT via ReportLab / python-docx |
| **API** | `api/main.py` | REST + async generation |
| **UI** | `ui/streamlit_app.py` | Interactive testing |

## Quick start

```powershell
python -m venv venv
.\venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env
# Set GROQ_API_KEY in .env

python main.py --test A          # Single test
python main.py --ui              # Streamlit UI
python main.py --api             # REST API :8000
pytest tests/unit                # Unit tests
python rebuild_outputs.py --run-id <uuid>   # Rebuild PDF from checkpoint
```

## Configuration

| File | Who edits | Purpose |
|------|-----------|---------|
| `.env` | Deployer | API keys, models, ports |
| **`config/book_generation.yaml`** | **User / live demo** | Chapters, words/chapter, characters, defaults, limits |
| `config/test_cases.yaml` | Assessment | PDF Test A–D samples only |
| `config/pipeline.yaml` | DevOps | Model routing, tokens, ISBN placeholder |
| `prompts/instructions.yaml` | Prompt engineer | Agent instructions |

### Live demo (reviewers configure everything)

1. Edit `config/book_generation.yaml` → `defaults:` and `limits:`
2. Open UI: `python main.py --ui` → tab **Live generation**
3. Or API: `GET /config/book-generation` then `POST /books/generate`

Example API body:

```json
{
  "topic": "My Topic",
  "reader_profile": "Target readers",
  "genre": "novella",
  "tonality": "storyteller",
  "num_chapters": 5,
  "words_per_chapter": 3000,
  "characters": ["Elena", "Marcus"],
  "author_name": "Your Name",
  "book_title": "Optional Title",
  "special_instructions": "Optional"
}
```

## RAG (assessment PDF § AI capabilities)

Per the brief: **chunking, embedding model, vector store, top-k, hybrid dense/BM25, reranking** — no ungrounded freestyling on non-fiction facts.

| Step | Implementation |
|------|----------------|
| Chunk | `services/rag/chunker.py` (512 words, 64 overlap) |
| Embed | `sentence-transformers` or TF-IDF fallback |
| Store | **ChromaDB** persistent + BM25 |
| Retrieve | Hybrid α=0.65, top-k=6 |
| Rerank | `services/rag/reranker.py` (lexical + score blend) |
| Tools | `services/rag/tools.py` — logged tool contracts |
| Web | Tavily (`TAVILY_API_KEY`) |
| Reference PDFs | `input/sources/{run_id}/` or API upload |

```powershell
# Optional: upload reference PDFs before Test A (personal finance sources)
mkdir input\sources\my-run-id
copy C:\path\to\finance_guide.pdf input\sources\my-run-id\
python main.py --test A   # uses run_id from brief; or set same folder name after run starts
```

API: `POST /rag/{run_id}/sources/upload` → `POST /rag/{run_id}/sources/ingest`

## Observability

Per run under `output/traces/{run_id}/`:

- `agent_trace.json`, `prompt_log.json`, `token_cost_ledger.json`, `memory_io.json`, `eval_report.json`

## Assessment alignment

| Requirement | Implementation |
|-------------|----------------|
| Test A–D | `config/test_cases.yaml` + `main.py` |
| Prompts dossier (25%) | `prompts/` YAML + `generate_prompts_dossier.py` |
| PDF + DOCX | `output/book_builder.py` |
| Tonality / regeneration | Test C, `regenerate_chapter` |
| Chapter insert + repair | Test D, `insert_chapter` |
| Memory / callbacks | `memory/memory_manager.py` |

## Production practices

- Typed settings and domain exceptions (`core/`)
- Log levels: DEBUG JSONL file + INFO stderr (`core/logging.py`)
- Rate-limit fallback + checkpoint resume (`llm_client.py`, `orchestrator/checkpoint.py`)
- No agent prompts in Python source — edit `prompts/instructions.yaml` only

## License

Assessment / educational use.
