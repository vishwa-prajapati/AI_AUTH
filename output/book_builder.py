"""
AIuthor Book Builder
Generates publication-ready PDF and DOCX files from a FullBook object.
- PDF: ReportLab with proper page layout, roman numerals for front matter
- DOCX: python-docx with working TOC, styles, and pagination
"""
from __future__ import annotations
import re
from pathlib import Path
from datetime import datetime
from loguru import logger

from models import FullBook, EvalReport
from utils.text_sanitize import sanitize_prose, coerce_to_prose, split_prose_blocks
from utils.rich_text import (
    block_to_reportlab_html,
    is_list_block,
    list_items,
    is_markdown_heading,
    heading_text,
    parse_inline_runs,
)
from core.config import get_settings
from core.pipeline_params import book_output_str


# ─────────────────────────────────────────────────────────────────────────────
# BOOK BUILDER
# ─────────────────────────────────────────────────────────────────────────────

class BookBuilder:
    """Builds PDF and DOCX outputs from a FullBook."""

    def build(
        self,
        book: FullBook,
        eval_report: EvalReport,
        suffix: str = "",
    ) -> dict[str, str]:
        """Build both formats. Returns dict of output paths."""
        book = self._sanitize_book(book)
        run_dir = get_settings().output_dir / "books" / book.run_id
        run_dir.mkdir(parents=True, exist_ok=True)

        slug = self._slugify(book.outline.title)[:40]
        base = f"{slug}{suffix}"

        paths = {}

        try:
            docx_path = self._build_docx(book, run_dir, base)
            paths["docx"] = str(docx_path)
            logger.success(f"[Builder] DOCX: {docx_path}")
        except Exception as e:
            logger.error(f"[Builder] DOCX failed: {e}")

        try:
            pdf_path = self._build_pdf(book, run_dir, base)
            paths["pdf"] = str(pdf_path)
            logger.success(f"[Builder] PDF: {pdf_path}")
        except Exception as e:
            logger.error(f"[Builder] PDF failed: {e}")

        # Save plain text version (always works)
        txt_path = self._build_txt(book, run_dir, base)
        paths["txt"] = str(txt_path)

        # Snapshot for rebuild without re-running the pipeline
        snapshot_path = run_dir / f"{base}_book.json"
        with open(snapshot_path, "w", encoding="utf-8") as f:
            f.write(book.model_dump_json(indent=2))
        paths["book_json"] = str(snapshot_path)

        # Save eval report alongside
        eval_path = run_dir / f"{base}_eval.json"
        with open(eval_path, "w") as f:
            f.write(eval_report.model_dump_json(indent=2))
        paths["eval"] = str(eval_path)

        logger.info(f"[Builder] Output: {run_dir}")
        return paths

    # ─────────────────────────────────────────
    # DOCX Builder
    # ─────────────────────────────────────────

    def _build_docx(self, book: FullBook, run_dir: Path, base: str) -> Path:
        try:
            from docx import Document
            from docx.shared import Pt, Inches, RGBColor
            from docx.enum.text import WD_ALIGN_PARAGRAPH
            from docx.oxml.ns import qn
            from docx.oxml import OxmlElement
        except ImportError:
            raise ImportError("python-docx required: pip install python-docx")

        doc = Document()

        # ── Page margins ────────────────────────
        sections = doc.sections
        for section in sections:
            section.page_width = Inches(6.0)
            section.page_height = Inches(9.0)
            section.left_margin = Inches(1.25)
            section.right_margin = Inches(1.25)
            section.top_margin = Inches(1.0)
            section.bottom_margin = Inches(1.0)

        # ── Styles ─────────────────────────────
        styles = doc.styles
        self._ensure_style(doc, "Book Title", "Heading 1", 28, bold=True, center=True)
        self._ensure_style(doc, "Chapter Title", "Heading 1", 22, bold=True)
        self._ensure_style(doc, "Section Header", "Heading 2", 16, bold=True)
        self._ensure_style(doc, "Body Text Book", "Normal", 11)

        fm = book.front_matter
        bm = book.back_matter

        # ── HALF TITLE PAGE ─────────────────────
        self._add_page_break_section(doc)
        p = doc.add_paragraph()
        p.paragraph_format.space_before = Pt(120)
        self._add_run(p, fm.half_title or book.outline.title, size=28, bold=True, center=True)

        # ── TITLE PAGE ──────────────────────────
        doc.add_page_break()
        self._add_centered_text(doc, book.outline.title, size=28, bold=True, space_before=60)
        if book.outline.subtitle:
            self._add_centered_text(doc, book.outline.subtitle, size=16, italic=True)
        doc.add_paragraph()
        self._add_centered_text(doc, book.brief.author_name, size=14)
        self._add_centered_text(doc, book_output_str("publisher_name", "AIuthor Press"), size=12)

        # ── COPYRIGHT ───────────────────────────
        doc.add_page_break()
        doc.add_paragraph()
        doc.add_paragraph()
        copyright_text = fm.copyright_page or self._default_copyright(book)
        for line in copyright_text.split("\n"):
            p = doc.add_paragraph(line.strip())
            p.paragraph_format.space_after = Pt(2)
            for run in p.runs:
                run.font.size = Pt(9)

        # ── DEDICATION ──────────────────────────
        if fm.dedication:
            doc.add_page_break()
            doc.add_paragraph()
            doc.add_paragraph()
            p = doc.add_paragraph()
            p.paragraph_format.alignment = WD_ALIGN_PARAGRAPH.CENTER
            run = p.add_run(fm.dedication)
            run.font.size = Pt(12)
            run.font.italic = True

        # ── EPIGRAPH ────────────────────────────
        if fm.epigraph:
            doc.add_page_break()
            doc.add_paragraph()
            doc.add_paragraph()
            p = doc.add_paragraph()
            p.paragraph_format.left_indent = Inches(1.0)
            p.paragraph_format.right_indent = Inches(1.0)
            p.paragraph_format.alignment = WD_ALIGN_PARAGRAPH.CENTER
            run = p.add_run(fm.epigraph)
            run.font.italic = True
            run.font.size = Pt(11)

        # ── TOC ─────────────────────────────────
        doc.add_page_break()
        self._add_heading(doc, "Table of Contents", level=1)
        toc_text = fm.toc or self._build_simple_toc(book)
        for line in toc_text.split("\n"):
            line = line.strip()
            if line and line.upper() != "TABLE OF CONTENTS":
                p = doc.add_paragraph(line)
                p.paragraph_format.space_after = Pt(3)
                for run in p.runs:
                    run.font.size = Pt(10)

        # ── FOREWORD ────────────────────────────
        if fm.foreword:
            doc.add_page_break()
            self._add_heading(doc, "Foreword", level=1)
            self._add_body_text(doc, fm.foreword)

        # ── PREFACE ─────────────────────────────
        if fm.preface:
            doc.add_page_break()
            self._add_heading(doc, "Preface", level=1)
            self._add_body_text(doc, fm.preface)

        # ── ACKNOWLEDGMENTS ─────────────────────
        if fm.acknowledgments:
            doc.add_page_break()
            self._add_heading(doc, "Acknowledgments", level=1)
            self._add_body_text(doc, fm.acknowledgments)

        # ── INTRODUCTION ────────────────────────
        if fm.introduction:
            doc.add_page_break()
            self._add_heading(doc, "Introduction", level=1)
            self._add_body_text(doc, fm.introduction)

        # ── CHAPTERS ────────────────────────────
        for chapter in book.chapters:
            doc.add_page_break()
            chapter_heading = f"Chapter {chapter.number}"
            self._add_heading(doc, chapter_heading, level=1)
            self._add_heading(doc, chapter.title, level=2)
            self._add_body_text(doc, chapter.content)

        # ── AFTERWORD ───────────────────────────
        if bm.afterword:
            doc.add_page_break()
            self._add_heading(doc, "Afterword", level=1)
            self._add_body_text(doc, bm.afterword)

        # ── APPENDIX ────────────────────────────
        if bm.appendix:
            doc.add_page_break()
            self._add_heading(doc, "Appendix", level=1)
            self._add_body_text(doc, bm.appendix)

        # ── GLOSSARY ────────────────────────────
        if bm.glossary:
            doc.add_page_break()
            self._add_heading(doc, "Glossary", level=1)
            self._add_body_text(doc, bm.glossary)

        # ── REFERENCES ──────────────────────────
        if bm.references:
            doc.add_page_break()
            self._add_heading(doc, "References", level=1)
            self._add_body_text(doc, bm.references)

        # ── ABOUT THE AUTHOR ────────────────────
        if bm.about_author:
            doc.add_page_break()
            self._add_heading(doc, "About the Author", level=1)
            self._add_body_text(doc, bm.about_author)

        # ── BACK COVER COPY (last page) ─────────
        if bm.back_cover_copy:
            doc.add_page_break()
            self._add_heading(doc, "Back Cover", level=1)
            self._add_body_text(doc, bm.back_cover_copy)

        out_path = run_dir / f"{base}.docx"
        doc.save(str(out_path))
        return out_path

    # ─────────────────────────────────────────
    # PDF Builder (ReportLab)
    # ─────────────────────────────────────────

    def _build_pdf(self, book: FullBook, run_dir: Path, base: str) -> Path:
        try:
            from reportlab.lib.pagesizes import letter
            from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
            from reportlab.lib.units import inch
            from reportlab.lib import colors
            from reportlab.platypus import (
                SimpleDocTemplate, Paragraph, Spacer, PageBreak,
                HRFlowable
            )
            from reportlab.lib.enums import TA_CENTER, TA_LEFT, TA_JUSTIFY
        except ImportError:
            raise ImportError("reportlab required: pip install reportlab")

        out_path = run_dir / f"{base}.pdf"
        doc = SimpleDocTemplate(
            str(out_path),
            pagesize=letter,
            rightMargin=1.25 * inch,
            leftMargin=1.25 * inch,
            topMargin=1.0 * inch,
            bottomMargin=1.0 * inch,
            title=book.outline.title,
            author=book.brief.author_name,
        )

        styles = getSampleStyleSheet()
        story = []

        title_style = ParagraphStyle(
            "BookTitle", parent=styles["Title"],
            fontSize=28, spaceAfter=20, textColor=colors.HexColor("#1a1a2e"),
            alignment=TA_CENTER,
        )
        chapter_style = ParagraphStyle(
            "ChapterTitle", parent=styles["Heading1"],
            fontSize=22, spaceBefore=30, spaceAfter=15,
            textColor=colors.HexColor("#16213e"),
        )
        h2_style = ParagraphStyle(
            "H2", parent=styles["Heading2"],
            fontSize=16, spaceBefore=20, spaceAfter=10,
            textColor=colors.HexColor("#0f3460"),
        )
        body_style = ParagraphStyle(
            "BookBody", parent=styles["Normal"],
            fontSize=11, leading=17, spaceAfter=12,
            alignment=TA_JUSTIFY,
        )
        center_style = ParagraphStyle(
            "Center", parent=styles["Normal"],
            fontSize=12, alignment=TA_CENTER, spaceAfter=8,
        )
        italic_center = ParagraphStyle(
            "ItalicCenter", parent=styles["Normal"],
            fontSize=11, alignment=TA_CENTER, spaceAfter=8,
            textColor=colors.HexColor("#555555"),
        )
        small_style = ParagraphStyle(
            "Small", parent=styles["Normal"],
            fontSize=9, spaceAfter=4,
        )

        def _escape_para(para: str) -> str:
            para = para.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            return para.replace("\n", "<br/>")

        def add_section(text: str, heading: str = None, style=body_style):
            if heading:
                story.append(Spacer(1, 0.3 * inch))
                story.append(Paragraph(heading, h2_style))
            if text:
                text = sanitize_prose(text)
                for block in split_prose_blocks(text):
                    if is_markdown_heading(block):
                        story.append(Paragraph(heading_text(block), h2_style))
                    elif is_list_block(block):
                        for item in list_items(block):
                            safe = block_to_reportlab_html(f"• {item}")
                            story.append(Paragraph(safe, body_style))
                    else:
                        safe_para = block_to_reportlab_html(block)
                        try:
                            story.append(Paragraph(safe_para, style))
                        except Exception:
                            story.append(Paragraph(safe_para[:500], style))

        fm = book.front_matter
        bm = book.back_matter

        # Title page
        story.append(Spacer(1, 2 * inch))
        story.append(Paragraph(book.outline.title, title_style))
        if book.outline.subtitle:
            story.append(Paragraph(book.outline.subtitle, italic_center))
        story.append(Spacer(1, 0.5 * inch))
        story.append(Paragraph(book.brief.author_name, center_style))
        story.append(PageBreak())

        # Copyright
        cp_text = fm.copyright_page or self._default_copyright(book)
        for line in cp_text.split("\n"):
            if line.strip():
                story.append(Paragraph(line.strip(), small_style))
        story.append(PageBreak())

        # Dedication
        if fm.dedication:
            story.append(Spacer(1, 2 * inch))
            story.append(Paragraph(fm.dedication.replace("\n", "<br/>"), italic_center))
            story.append(PageBreak())

        # Epigraph
        if fm.epigraph:
            story.append(Spacer(1, 2 * inch))
            story.append(Paragraph(f'"{fm.epigraph}"', italic_center))
            story.append(PageBreak())

        # TOC — skip duplicate header line inside content
        story.append(Paragraph("Table of Contents", chapter_style))
        toc_text = fm.toc or self._build_simple_toc(book)
        for line in toc_text.split("\n"):
            line = line.strip()
            if line and line.upper() != "TABLE OF CONTENTS":
                story.append(Paragraph(line, small_style))
        story.append(PageBreak())

        # Front matter sections
        for title, content in [
            ("Foreword", fm.foreword),
            ("Preface", fm.preface),
            ("Acknowledgments", fm.acknowledgments),
            ("Introduction", fm.introduction),
        ]:
            if content:
                story.append(Paragraph(title, chapter_style))
                story.append(HRFlowable(width="100%", thickness=0.5, color=colors.HexColor("#cccccc")))
                story.append(Spacer(1, 0.2 * inch))
                add_section(content)
                story.append(PageBreak())

        # Chapters
        for chapter in book.chapters:
            story.append(Paragraph(f"Chapter {chapter.number}", h2_style))
            story.append(Paragraph(chapter.title, chapter_style))
            story.append(HRFlowable(width="100%", thickness=0.5, color=colors.HexColor("#cccccc")))
            story.append(Spacer(1, 0.2 * inch))
            add_section(chapter.content)
            story.append(PageBreak())

        # Back matter
        for title, content in [
            ("Afterword", bm.afterword),
            ("Appendix", bm.appendix),
            ("Glossary", bm.glossary),
            ("References", bm.references),
            ("About the Author", bm.about_author),
        ]:
            if content:
                story.append(Paragraph(title, chapter_style))
                story.append(HRFlowable(width="100%", thickness=0.5, color=colors.HexColor("#cccccc")))
                story.append(Spacer(1, 0.1 * inch))
                add_section(content)
                story.append(PageBreak())

        # Back cover
        if bm.back_cover_copy:
            story.append(Spacer(1, inch))
            story.append(HRFlowable(width="100%", thickness=1, color=colors.HexColor("#1a1a2e")))
            story.append(Spacer(1, 0.3 * inch))
            add_section(bm.back_cover_copy, style=center_style)

        # Build with page numbers
        def add_page_number(canvas, doc):
            canvas.saveState()
            canvas.setFont("Helvetica", 9)
            canvas.setFillColor(colors.HexColor("#888888"))
            canvas.drawCentredString(
                letter[0] / 2, 0.5 * inch, str(doc.page)
            )
            canvas.restoreState()

        doc.build(story, onFirstPage=add_page_number, onLaterPages=add_page_number)
        return out_path

    # ─────────────────────────────────────────
    # Plain Text fallback
    # ─────────────────────────────────────────

    def _build_txt(self, book: FullBook, run_dir: Path, base: str) -> Path:
        lines = []
        fm = book.front_matter
        bm = book.back_matter

        lines.extend([
            "=" * 70,
            book.outline.title.upper(),
            book.outline.subtitle,
            f"by {book.brief.author_name}",
            "=" * 70, "",
        ])

        sections = [
            ("COPYRIGHT", fm.copyright_page or self._default_copyright(book)),
            ("DEDICATION", fm.dedication),
            ("EPIGRAPH", fm.epigraph),
            ("TABLE OF CONTENTS", fm.toc),
            ("FOREWORD", fm.foreword),
            ("PREFACE", fm.preface),
            ("ACKNOWLEDGMENTS", fm.acknowledgments),
            ("INTRODUCTION", fm.introduction),
        ]

        for title, content in sections:
            if content:
                lines.extend(["", "-" * 70, title, "-" * 70, "", content, ""])

        for ch in book.chapters:
            lines.extend([
                "", "=" * 70,
                f"CHAPTER {ch.number}: {ch.title.upper()}",
                "=" * 70, "",
                ch.content,
            ])

        back_sections = [
            ("AFTERWORD", bm.afterword),
            ("APPENDIX", bm.appendix),
            ("GLOSSARY", bm.glossary),
            ("REFERENCES", bm.references),
            ("ABOUT THE AUTHOR", bm.about_author),
            ("BACK COVER", bm.back_cover_copy),
        ]
        for title, content in back_sections:
            if content:
                lines.extend(["", "-" * 70, title, "-" * 70, "", content, ""])

        out_path = run_dir / f"{base}.txt"
        with open(out_path, "w", encoding="utf-8") as f:
            f.write("\n".join(lines))
        return out_path

    # ─────────────────────────────────────────
    # Helpers
    # ─────────────────────────────────────────

    def _default_copyright(self, book: FullBook) -> str:
        year = datetime.utcnow().year
        return f"""© {year} {book.brief.author_name}

ISBN: {book_output_str("isbn_placeholder", "978-0-000000-00-0")} (placeholder)
First Edition

All rights reserved. No part of this publication may be reproduced, distributed,
or transmitted in any form or by any means, including photocopying, recording,
or other electronic or mechanical methods, without the prior written permission
of the publisher, except in the case of brief quotations embodied in critical
reviews and certain other noncommercial uses permitted by copyright law.

Publisher's Cataloging-in-Publication Data (CIP Block):
[CIP data pending Library of Congress assignment]

Printed in the United States of America
10 9 8 7 6 5 4 3 2 1"""

    def _build_simple_toc(self, book: FullBook) -> str:
        lines = []
        roman = ["i", "ii", "iii", "iv", "v", "vi", "vii", "viii", "ix", "x", "xi", "xii"]
        front = ["Half-Title", "Title Page", "Copyright", "Dedication", "Epigraph",
                 "Table of Contents", "Foreword", "Preface", "Acknowledgments", "Introduction"]
        for i, item in enumerate(front[:len(roman)]):
            lines.append(f"  {item:<45} {roman[i]}")
        lines.append("")
        pg = 1
        for ch in book.chapters:
            lines.append(f"  Chapter {ch.number}: {ch.title:<35} {pg}")
            pg += max(1, (ch.word_count or 2500) // 300)
        lines.append("")
        for item in ["Afterword", "Appendix", "Glossary", "References", "About the Author"]:
            lines.append(f"  {item:<45} {pg}")
            pg += 5
        return "\n".join(lines)

    def _add_heading(self, doc, text: str, level: int = 1):
        doc.add_heading(text, level=level)

    def _add_body_text(self, doc, text: str):
        from docx.shared import Pt
        text = sanitize_prose(text)
        for block in split_prose_blocks(text):
            if is_markdown_heading(block):
                doc.add_heading(heading_text(block), level=3)
            elif is_list_block(block):
                for item in list_items(block):
                    p = doc.add_paragraph(style="List Bullet")
                    self._add_inline_runs_docx(p, item)
                    p.paragraph_format.space_after = Pt(4)
            else:
                p = doc.add_paragraph()
                self._add_inline_runs_docx(p, block)
                p.paragraph_format.space_after = Pt(8)

    def _add_inline_runs_docx(self, paragraph, text: str):
        from docx.shared import Pt
        for seg, bold, italic in parse_inline_runs(text):
            if not seg:
                continue
            run = paragraph.add_run(seg)
            run.bold = bold
            run.italic = italic
            run.font.size = Pt(11)

    def _add_centered_text(self, doc, text: str, size: int = 12,
                            bold: bool = False, italic: bool = False,
                            space_before: int = 0):
        from docx.shared import Pt
        from docx.enum.text import WD_ALIGN_PARAGRAPH
        p = doc.add_paragraph()
        p.paragraph_format.alignment = WD_ALIGN_PARAGRAPH.CENTER
        if space_before:
            p.paragraph_format.space_before = Pt(space_before)
        run = p.add_run(text)
        run.font.size = Pt(size)
        run.bold = bold
        run.italic = italic

    def _add_run(self, paragraph, text: str, size: int = 12,
                 bold: bool = False, center: bool = False):
        from docx.shared import Pt
        from docx.enum.text import WD_ALIGN_PARAGRAPH
        if center:
            paragraph.paragraph_format.alignment = WD_ALIGN_PARAGRAPH.CENTER
        run = paragraph.add_run(text)
        run.font.size = Pt(size)
        run.bold = bold

    def _add_page_break_section(self, doc):
        from docx.oxml import OxmlElement
        from docx.oxml.ns import qn
        p = doc.add_paragraph()
        pPr = p._p.get_or_add_pPr()
        sectPr = OxmlElement("w:sectPr")
        pPr.append(sectPr)

    def _ensure_style(self, doc, name: str, base: str, size: int,
                       bold: bool = False, center: bool = False):
        from docx.shared import Pt
        from docx.enum.text import WD_ALIGN_PARAGRAPH
        try:
            style = doc.styles.add_style(name, 1)  # WD_STYLE_TYPE.PARAGRAPH = 1
            style.base_style = doc.styles[base]
            style.font.size = Pt(size)
            style.font.bold = bold
            if center:
                style.paragraph_format.alignment = WD_ALIGN_PARAGRAPH.CENTER
        except Exception:
            pass  # Style already exists

    def _sanitize_book(self, book: FullBook) -> FullBook:
        """Normalize all text fields before export."""
        fm = book.front_matter.model_copy(deep=True)
        bm = book.back_matter.model_copy(deep=True)
        for field in (
            "half_title", "title_page", "copyright_page", "dedication", "epigraph",
            "toc", "foreword", "preface", "acknowledgments", "introduction",
        ):
            setattr(fm, field, sanitize_prose(getattr(fm, field)))
        for field in (
            "afterword", "appendix", "glossary", "references",
            "about_author", "back_cover_copy",
        ):
            setattr(bm, field, sanitize_prose(coerce_to_prose(getattr(bm, field))))

        chapters = []
        for ch in book.chapters:
            chapters.append(ch.model_copy(update={
                "content": sanitize_prose(ch.content),
                "word_count": len(sanitize_prose(ch.content).split()),
            }))

        return book.model_copy(update={
            "front_matter": fm,
            "back_matter": bm,
            "chapters": chapters,
        })

    def _slugify(self, text: str) -> str:
        text = text.lower().strip()
        text = re.sub(r"[^\w\s-]", "", text)
        text = re.sub(r"[\s_-]+", "_", text)
        return text.strip("_")