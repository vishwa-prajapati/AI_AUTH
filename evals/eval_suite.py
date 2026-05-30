"""
AIuthor Evaluation Suite
========================
Automated evals for all 5 rubric dimensions.
Ships rubric, runs, and scores.
"""
from __future__ import annotations
import json
import re
from pathlib import Path
from datetime import datetime
from loguru import logger

from models import (
    FullBook, EvalReport, EvalResult, Tonality
)
from prompts import AI_TELL_BLACKLIST, get_tonality_spec
from core.config import get_settings


class EvalSuite:
    """
    Full automated evaluation of a generated book.
    Dimensions: structural_completeness, tonality_fidelity, ai_tell_detection,
                fact_coverage, callback_recall.

    Additionally reports: word_count_accuracy, chapter_consistency, glossary_coverage.
    """

    def run(self, book: FullBook) -> EvalReport:
        run_id = book.run_id
        report = EvalReport(run_id=run_id)

        # 1. Structural completeness
        struct = self._eval_structure(book)
        report.results.append(struct)
        report.structural_completeness = struct.score

        # 2. AI-tell detection
        ai_tells = self._eval_ai_tells(book)
        report.results.append(ai_tells)
        report.ai_tell_score = ai_tells.score

        # 3. Tonality fidelity (rule-based, no LLM cost)
        tonality = self._eval_tonality_rules(book)
        report.results.append(tonality)
        report.tonality_fidelity = tonality.score

        # 4. Fact coverage
        facts = self._eval_facts(book)
        report.results.append(facts)
        report.fact_coverage = facts.score

        # 5. Callback recall
        callbacks = self._eval_callbacks(book)
        report.results.append(callbacks)
        report.callback_recall = callbacks.score

        # 6. Word count accuracy
        wc = self._eval_word_counts(book)
        report.results.append(wc)

        # 7. Chapter count
        ch_count = self._eval_chapter_count(book)
        report.results.append(ch_count)

        # Overall
        core_scores = [
            report.structural_completeness,
            report.ai_tell_score,
            report.tonality_fidelity,
            report.fact_coverage,
            report.callback_recall,
        ]
        report.overall_score = sum(core_scores) / len(core_scores)

        self._save_report(book.run_id, report)
        return report

    def _eval_structure(self, book: FullBook) -> EvalResult:
        score = 5.0
        failures = []
        fm = book.front_matter
        bm = book.back_matter

        checks = [
            (fm.half_title, "half_title", 0.2),
            (fm.title_page, "title_page", 0.3),
            (fm.copyright_page, "copyright_page", 0.3),
            (fm.dedication, "dedication", 0.2),
            (fm.epigraph, "epigraph", 0.2),
            (fm.toc, "table_of_contents", 0.3),
            (fm.foreword, "foreword", 0.3),
            (fm.preface, "preface", 0.3),
            (fm.acknowledgments, "acknowledgments", 0.2),
            (fm.introduction, "introduction", 0.3),
            (bm.afterword, "afterword", 0.2),
            (bm.appendix, "appendix", 0.2),
            (bm.glossary, "glossary", 0.3),
            (bm.references, "references", 0.2),
            (bm.about_author, "about_author", 0.3),
            (bm.back_cover_copy, "back_cover_copy", 0.3),
        ]

        for content, name, deduction in checks:
            if not content or len(content.strip()) < 50:
                score -= deduction
                failures.append(f"Missing/thin: {name}")

        if len(book.chapters) == 0:
            score -= 2.0
            failures.append("No chapters")

        # Check ISBN placeholder in copyright
        if fm.copyright_page and "978-" not in fm.copyright_page:
            score -= 0.1
            failures.append("No ISBN placeholder")

        return EvalResult(
            run_id=book.run_id,
            dimension="structural_completeness",
            score=max(0.0, score),
            failures=failures,
            details=f"{len(book.chapters)} chapters, {len(failures)} structural issues",
        )

    def _eval_ai_tells(self, book: FullBook) -> EvalResult:
        # Sample all chapter content + front/back matter
        all_text = (
            " ".join(c.content for c in book.chapters)
            + " " + book.front_matter.introduction
            + " " + book.front_matter.preface
            + " " + book.back_matter.afterword
            + " " + book.back_matter.back_cover_copy
        ).lower()

        found_unique = set()
        for tell in AI_TELL_BLACKLIST:
            if tell.lower() in all_text:
                found_unique.add(tell)

        score = max(0.0, 5.0 - len(found_unique) * 0.5)
        return EvalResult(
            run_id=book.run_id,
            dimension="ai_tell_detection",
            score=score,
            failures=list(found_unique),
            details=f"Found {len(found_unique)} unique AI tells across {len(book.chapters)} chapters",
        )

    def _eval_tonality_rules(self, book: FullBook) -> EvalResult:
        """Rule-based tonality check (no LLM call needed)."""
        tonality = book.brief.tonality
        sample_text = " ".join(c.content[:1000] for c in book.chapters[:3])
        word_count = len(sample_text.split())
        score = 5.0
        failures = []

        if tonality == Tonality.CONVERSATIONAL:
            you_count = sample_text.lower().count(" you ") + sample_text.lower().count(" your ")
            ratio = you_count / max(word_count / 100, 1)
            if ratio < 0.5:
                score -= 1.0
                failures.append("Low second-person usage for conversational tone")
            if len(re.findall(r'[A-Z][^.!?]*[.!?]', sample_text)) > 0:
                avg_len = sum(len(s.split()) for s in re.findall(r'[A-Z][^.!?]*[.!?]', sample_text[:2000])) / max(1, len(re.findall(r'[.!?]', sample_text[:2000])))
                if avg_len > 30:
                    score -= 0.5
                    failures.append("Sentences too long for conversational tone (avg >30 words)")

        elif tonality == Tonality.ACADEMIC:
            # Should NOT have heavy second person
            you_count = sample_text.lower().count(" you ") + sample_text.lower().count(" your ")
            ratio = you_count / max(word_count / 100, 1)
            if ratio > 2.0:
                score -= 0.5
                failures.append("Too much second-person for academic tone")

        elif tonality == Tonality.STORYTELLER:
            # Check for narrative markers
            dialogue_count = sample_text.count('"') + sample_text.count('"') + sample_text.count('"')
            if dialogue_count < 4 and book.brief.num_chapters >= 3:
                score -= 0.5
                failures.append("Low dialogue density for storyteller tone")

        elif tonality == Tonality.MOTIVATIONAL:
            imperatives = len(re.findall(r'\b(start|begin|take|make|build|create|choose|decide|commit)\b', sample_text.lower()))
            if imperatives < 5:
                score -= 0.5
                failures.append("Low imperative usage for motivational tone")

        elif tonality == Tonality.WITTY:
            em_dashes = sample_text.count("—") + sample_text.count("--")
            parens = sample_text.count("(")
            if em_dashes + parens < 5:
                score -= 0.5
                failures.append("Low em-dash/parenthetical usage for witty tone")

        return EvalResult(
            run_id=book.run_id,
            dimension="tonality_fidelity",
            score=max(0.0, score),
            failures=failures,
            details=f"Rule-based check for {tonality.value} tone",
        )

    def _eval_facts(self, book: FullBook) -> EvalResult:
        if not book.memory or not book.memory.facts:
            return EvalResult(
                run_id=book.run_id,
                dimension="fact_coverage",
                score=2.0,
                details=(
                    "No facts in memory registry — researcher or memory_keeper may have failed"
                ),
                failures=[
                    "Zero facts registered — grounding pipeline did not run correctly"
                ],
            )

        facts = book.memory.facts
        total = len(facts)
        verified = sum(1 for f in facts if f.verified)
        sourced = sum(
            1 for f in facts if f.source and f.source not in ("chapter", "", None)
        )
        high_conf = sum(1 for f in facts if f.confidence >= 0.8)

        verified_score = (verified / total) * 2.5
        sourced_score = (sourced / total) * 1.5
        conf_score = (high_conf / total) * 1.0
        score = round(min(5.0, verified_score + sourced_score + conf_score), 2)

        return EvalResult(
            run_id=book.run_id,
            dimension="fact_coverage",
            score=score,
            details=(
                f"{total} facts registered | {verified} verified | "
                f"{sourced} sourced | {high_conf} high-confidence"
            ),
            failures=(
                [f"Only {verified}/{total} facts verified by FactChecker"]
                if verified < total * 0.5
                else []
            ),
        )

    def _eval_callbacks(self, book: FullBook) -> EvalResult:
        if not book.memory or not book.memory.callbacks:
            expected = len(book.chapters) >= 3
            score = 3.0 if expected else 4.5
            return EvalResult(
                run_id=book.run_id,
                dimension="callback_recall",
                score=score,
                details="No callbacks registered in memory",
                failures=(
                    ["No callbacks planted — memory_keeper may have failed extraction"]
                    if expected
                    else []
                ),
            )

        callbacks = [
            cb for cb in book.memory.callbacks if cb.target_chapter != "future"
        ]
        if not callbacks:
            return EvalResult(
                run_id=book.run_id,
                dimension="callback_recall",
                score=3.5,
                details="All callbacks marked 'future' — unresolved foreshadowing",
            )

        chapter_texts = {c.chapter_id: c.content.lower() for c in book.chapters}
        verified, missing = [], []

        for cb in callbacks:
            tgt = cb.target_chapter
            ref = cb.reference_text[:50].lower().strip() if cb.reference_text else ""
            if not ref or len(ref) < 8:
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
                    verified.append(f"✓ {cb.source_chapter}→{tgt}: '{ref[:30]}'")
                else:
                    missing.append(
                        f"✗ {cb.source_chapter}→{tgt}: '{ref[:30]}' not found"
                    )

        total = len(verified) + len(missing)
        score = 5.0 if total == 0 else round(2.5 + (len(verified) / total) * 2.5, 2)
        return EvalResult(
            run_id=book.run_id,
            dimension="callback_recall",
            score=score,
            details=f"{len(verified)}/{total} callbacks verified",
            failures=missing,
        )

    def _eval_word_counts(self, book: FullBook) -> EvalResult:
        target = book.brief.words_per_chapter
        scores = []
        failures = []
        for ch in book.chapters:
            wc = ch.word_count or len(ch.content.split())
            ratio = wc / target
            if ratio < 0.7:
                failures.append(f"Ch{ch.number} too short: {wc} words (target {target})")
                scores.append(2.0)
            elif ratio < 0.85:
                scores.append(3.5)
            elif ratio > 1.3:
                failures.append(f"Ch{ch.number} too long: {wc} words (target {target})")
                scores.append(4.0)
            else:
                scores.append(5.0)

        avg = sum(scores) / len(scores) if scores else 5.0
        return EvalResult(
            run_id=book.run_id,
            dimension="word_count_accuracy",
            score=avg,
            failures=failures,
            details=f"Avg chapter words: {sum(ch.word_count or 0 for ch in book.chapters) // max(1, len(book.chapters))}",
        )

    def _eval_chapter_count(self, book: FullBook) -> EvalResult:
        target = book.brief.num_chapters
        actual = len(book.chapters)
        if actual == target:
            score = 5.0
        elif abs(actual - target) <= 1:
            score = 4.0
        else:
            score = max(0.0, 5.0 - abs(actual - target) * 0.5)

        return EvalResult(
            run_id=book.run_id,
            dimension="chapter_count",
            score=score,
            details=f"Target: {target}, Actual: {actual}",
        )

    def _save_report(self, run_id: str, report: EvalReport):
        out_dir = get_settings().output_dir / "traces" / run_id
        out_dir.mkdir(parents=True, exist_ok=True)

        with open(out_dir / "eval_report.json", "w") as f:
            f.write(report.model_dump_json(indent=2))

        # Human-readable summary
        lines = [
            f"EVAL REPORT — Run: {run_id}",
            f"Generated: {datetime.utcnow().isoformat()}",
            "=" * 50,
        ]
        for r in report.results:
            bar = "█" * int(r.score) + "░" * (5 - int(r.score))
            lines.append(f"{r.dimension:<30} [{bar}] {r.score:.1f}/5")
            for f in r.failures[:3]:
                lines.append(f"    ⚠ {f}")

        lines.append("=" * 50)
        lines.append(f"OVERALL: {report.overall_score:.2f}/5")

        with open(out_dir / "eval_summary.txt", "w") as f:
            f.write("\n".join(lines))

        logger.info(f"[EvalSuite] Report saved → {out_dir}/eval_report.json")
        for line in lines:
            logger.info(line)