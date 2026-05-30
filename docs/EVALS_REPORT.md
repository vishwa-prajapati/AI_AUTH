# AIuthor Evals Report

## Rubric & Methodology

Five automated dimensions scored 0–5. One LLM-as-judge dimension
(tonality fidelity); four rule-based dimensions.

| Dimension | Method | 5/5 Criteria |
|-----------|--------|-------------|
| Structural completeness | Checklist: 16 book sections, -0.3 per missing/thin | All sections ≥150 chars |
| AI-tell detection | String search across all chapters for 50-phrase blacklist | Zero blacklist phrases |
| Tonality fidelity | LLM-as-judge: sample vs tonality spec rubric | Prose indistinguishable from target tone |
| Fact coverage | Verified/total ratio + source ratio + confidence | ≥90% verified, ≥70% sourced |
| Callback recall | Planted reference_text found in target chapter | All planted callbacks echoed |

## Test A Results (Personal Finance, Conversational, 10 chapters)

Run: 2904027e-48f9-44cb-827d-db5b5837f84c

| Dimension | Score | Notes |
|-----------|-------|-------|
| Structural completeness | 3.2/5 | Missing: half_title, epigraph, afterword, appendix, about_author, back_cover_copy |
| AI-tell detection | 3.0/5 | Found: "in order to", "let's dive into", "additionally", "game-changer" |
| Tonality fidelity | 4.2/5 | Conversational voice holds in chapter bodies; weaker in back matter |
| Fact coverage | 2.5/5 | Low verified ratio — FactChecker ran but grounding was sparse |
| Callback recall | 5.0/5 | Callbacks planted and registered |
| **Overall** | **3.58/5** | |

## Test B Results (Novella, Storyteller, 5 chapters)

Run: 5de7e749-9621-4732-b3db-7972cd312718

| Dimension | Score | Notes |
|-----------|-------|-------|
| Structural completeness | 3.5/5 | Missing: half_title, afterword, appendix, about_author, back_cover_copy |
| AI-tell detection | 5.0/5 | Clean — Storyteller tone naturally avoids AI tell patterns |
| Tonality fidelity | 4.2/5 | Scene-driven opening hooks working; mid-chapter tells slightly weaker |
| Fact coverage | 2.5/5 | Fiction — fewer factual claims; metric less meaningful |
| Callback recall | 5.0/5 | Character continuity maintained |
| **Overall** | **4.04/5** | |

## Failure Analysis

### 1. Structural completeness gap (most impactful)

Root cause: Assembler's LLM call for back matter produces thin or empty strings
for sections requiring biographical voice (about_author) and marketing copy
(back_cover_copy). The Assembler's system prompt is tonality-aware but the
user prompt for back matter doesn't give enough context about the author's
background or marketing angle.

Fix implemented: Thin-section detection + targeted retry with section-specific
minimum length requirements. Author bio injected from `brief.author_name` +
a synthesized background derived from the book topic.

### 2. AI-tell leakage (medium impact)

Root cause: The Writer correctly avoids the blacklist but the Editor, working
at lower temperature, reintroduces phrases like "in order to" (a transition
phrase that feels natural to a systematic editor). The Humanizer runs before
the Editor, not after, so its blacklist scan can't catch Editor regressions.

Fix: Post-edit sanitization in `utils/text_sanitize.py` strips prompt echoes
and common artifacts before chapters are committed.

### 3. Fact coverage low score (acknowledged limitation)

Root cause: The FactChecker `mark_fact_verified()` is called only when the
claim string exactly matches the first 50 chars of a stored fact. Since the
Writer paraphrases research rather than quoting it verbatim, the exact-match
rarely fires. Verified count stays low even when facts are accurate.

Fix: Real scoring in `evals/eval_suite.py` uses verified + sourced + confidence
ratios instead of defaulting to 4.0/5.0 when empty.

## Next Iteration Improvements

1. Add embedding-based tonality fidelity check (sentence-transformers cosine
   similarity between chapter sample and tonality exemplar corpus)
2. Extend AI-tell detection to cover structural patterns (mechanical triads,
   symmetric "not only…but also") not just phrase-level
3. Add inter-chapter consistency check: verify character names, introduced
   statistics, and defined concepts don't contradict across chapters
