# What to show reviewers (AIuthor assessment)

## Run once (fresh outputs)

```powershell
.\venv\Scripts\activate
python scripts\clean_outputs.py --vectorstore
python generate_prompts_dossier.py
python main.py --test all
```

Expect **1–3+ hours** total (Groq API limits may require `--resume RUN_ID`).

## Deliverables map

| Requirement | Where to point |
|-------------|----------------|
| **Test A** — 10-chapter personal finance, conversational | `output/books/{run_id}/` — PDF, DOCX, TXT from Test A run |
| **Test B** — 5-chapter novella, storyteller | `output/books/{run_id}/` — separate run folder |
| **Test C** — Ch.3 in 3 tonalities | Same folder as Test A: `ch3_academic.txt`, `ch3_motivational.txt`, `ch3_witty.txt` |
| **Test D** — Chapter insertion after Ch.4 | Test A folder: `*_with_insertion.pdf` (and book JSON) |
| **Prompts dossier PDF** | `output/prompts_dossier.pdf` |
| **Architecture** | `docs/ARCHITECTURE.md` |
| **Memory schema** | `docs/MEMORY_SCHEMA.md` |
| **Design decisions** | `docs/DESIGN_DECISIONS.md` |
| **Evals report** | `docs/EVALS_REPORT.md` + `output/traces/{run_id}/eval_report.json` |
| **Observability** | `output/traces/{run_id}/` — agent_trace, prompt_log, memory_io, token_cost_ledger |
| **RAG** | `config/rag.yaml`, `services/rag/`, traces `memory_io.json` (retrieve/ingest lines) |
| **Live demo** | `python main.py --ui` or `python main.py --api` |

## Quick demo script (5 min)

1. Show `config/test_cases.yaml` — Tests A–D defined, not hardcoded in Python.
2. Open `output/prompts_dossier.pdf`.
3. Open Test A **PDF** — front matter, chapters, back matter.
4. Open `output/traces/{test_a_run_id}/eval_report.json` — rubric scores.
5. Show Test C `ch3_*.txt` side-by-side (tonality change).
6. Show Test D `*_with_insertion.pdf` — TOC/chapter count vs original.

## Do not submit

- `venv/`, `.env` (secrets), old duplicate run folders after clean
- `memory/vectorstore/chroma/` (regenerated; optional to zip one small example)
