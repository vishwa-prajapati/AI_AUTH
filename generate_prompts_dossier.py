"""
AIuthor Prompts Dossier PDF Generator
Exports the full prompts dossier as a standalone PDF for submission.
"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))

from core.config import get_settings
from prompts import AGENT_PROMPTS, TONALITY_SPECS, AI_TELL_BLACKLIST
from models import Tonality


def generate_prompts_dossier_pdf():
    try:
        from reportlab.lib.pagesizes import letter
        from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
        from reportlab.lib.units import inch
        from reportlab.lib import colors
        from reportlab.platypus import (
            SimpleDocTemplate, Paragraph, Spacer, HRFlowable,
            PageBreak, Table, TableStyle
        )
        from reportlab.lib.enums import TA_LEFT, TA_CENTER
    except ImportError:
        print("reportlab not installed. Generating text version instead.")
        _generate_text_dossier()
        return

    out_path = get_settings().output_dir / "prompts_dossier.pdf"
    out_path.parent.mkdir(parents=True, exist_ok=True)

    doc = SimpleDocTemplate(
        str(out_path), pagesize=letter,
        rightMargin=1*inch, leftMargin=1*inch,
        topMargin=1*inch, bottomMargin=1*inch,
        title="AIuthor Prompts Dossier",
    )

    styles = getSampleStyleSheet()
    title_style = ParagraphStyle("DocTitle", parent=styles["Title"], fontSize=24, spaceAfter=6, textColor=colors.HexColor("#1a1a2e"))
    h1_style = ParagraphStyle("H1", parent=styles["Heading1"], fontSize=18, spaceBefore=16, spaceAfter=8, textColor=colors.HexColor("#16213e"))
    h2_style = ParagraphStyle("H2", parent=styles["Heading2"], fontSize=14, spaceBefore=12, spaceAfter=6, textColor=colors.HexColor("#0f3460"))
    h3_style = ParagraphStyle("H3", parent=styles["Heading3"], fontSize=11, spaceBefore=8, spaceAfter=4, textColor=colors.HexColor("#533483"))
    body_style = ParagraphStyle("Body", parent=styles["Normal"], fontSize=10, leading=15, spaceAfter=6)
    code_style = ParagraphStyle("Code", parent=styles["Code"], fontSize=8, leading=12, spaceAfter=8,
                                 backColor=colors.HexColor("#f4f4f4"), leftIndent=20)
    label_style = ParagraphStyle("Label", parent=styles["Normal"], fontSize=9, textColor=colors.HexColor("#555555"), spaceAfter=4)

    story = []

    # Cover
    story.append(Spacer(1, 0.5*inch))
    story.append(Paragraph("AIuthor", title_style))
    story.append(Paragraph("Prompts Dossier", h1_style))
    story.append(Paragraph("Complete Agent Prompt Documentation", body_style))
    story.append(Paragraph("Gateway Digital Assessment Submission", label_style))
    story.append(HRFlowable(width="100%", thickness=2, color=colors.HexColor("#1a1a2e")))
    story.append(Spacer(1, 0.3*inch))

    # Table of contents (manual)
    story.append(Paragraph("Contents", h2_style))
    toc_items = [
        "1. Agent Overview & Model Routing",
        "2. AI-Tell Blacklist (Humanizer's Law)",
        "3. Tonality Specifications (5 Presets)",
    ] + [f"4.{i+1}. Agent: {name.replace('_',' ').title()}" for i, name in enumerate(AGENT_PROMPTS.keys())]
    for item in toc_items:
        story.append(Paragraph(item, body_style))
    story.append(PageBreak())

    # Agent Overview
    story.append(Paragraph("1. Agent Overview & Model Routing", h1_style))
    story.append(HRFlowable(width="100%", thickness=1, color=colors.HexColor("#cccccc")))
    overview_data = [["Agent", "Model Size", "Purpose (brief)"]]
    model_map = {
        "planner": ("Large 70B", "Structured book outline from user brief"),
        "researcher": ("Large 70B", "Grounded research per chapter"),
        "writer": ("Large 70B", "Full prose chapter generation"),
        "humanizer": ("Large 70B", "AI-tell removal, voice transformation"),
        "editor": ("Large 70B", "Line editing and quality pass"),
        "fact_checker": ("Small 8B", "Claim verification, abstention"),
        "memory_keeper": ("Small 8B", "Structured entity extraction"),
        "assembler": ("Large 70B", "Front/back matter generation"),
        "evaluator": ("Small 8B", "Automated rubric scoring"),
        "tonality_calibrator": ("Small 8B", "Fingerprint + preference pairs"),
    }
    for agent, (model, purpose) in model_map.items():
        overview_data.append([agent.replace("_", " ").title(), model, purpose])

    tbl = Table(overview_data, colWidths=[1.8*inch, 1.2*inch, 3.5*inch])
    tbl.setStyle(TableStyle([
        ("BACKGROUND", (0,0), (-1,0), colors.HexColor("#1a1a2e")),
        ("TEXTCOLOR", (0,0), (-1,0), colors.white),
        ("FONTSIZE", (0,0), (-1,-1), 9),
        ("ROWBACKGROUNDS", (0,1), (-1,-1), [colors.white, colors.HexColor("#f8f8f8")]),
        ("GRID", (0,0), (-1,-1), 0.5, colors.HexColor("#dddddd")),
        ("PADDING", (0,0), (-1,-1), 6),
        ("VALIGN", (0,0), (-1,-1), "TOP"),
    ]))
    story.append(tbl)
    story.append(Spacer(1, 0.2*inch))
    story.append(Paragraph(
        "<b>Routing rationale:</b> Large model (70B) handles all creative generation and editing. "
        "Small model (8B) handles classification, extraction, and scoring — saving ~85% cost on those tasks.",
        body_style
    ))
    story.append(PageBreak())

    # AI-Tell Blacklist
    story.append(Paragraph("2. AI-Tell Blacklist (Humanizer's Law)", h1_style))
    story.append(HRFlowable(width="100%", thickness=1, color=colors.HexColor("#cccccc")))
    story.append(Paragraph(
        f"The Humanizer agent enforces {len(AI_TELL_BLACKLIST)} forbidden phrases. "
        "These are scanned after every humanization pass and flagged in the eval report.",
        body_style
    ))
    # Split into 3 columns
    chunk_size = len(AI_TELL_BLACKLIST) // 3 + 1
    col1 = AI_TELL_BLACKLIST[:chunk_size]
    col2 = AI_TELL_BLACKLIST[chunk_size:chunk_size*2]
    col3 = AI_TELL_BLACKLIST[chunk_size*2:]
    max_len = max(len(col1), len(col2), len(col3))
    tell_data = []
    for i in range(max_len):
        row = [
            col1[i] if i < len(col1) else "",
            col2[i] if i < len(col2) else "",
            col3[i] if i < len(col3) else "",
        ]
        tell_data.append(row)
    tell_tbl = Table(tell_data, colWidths=[2.1*inch, 2.1*inch, 2.1*inch])
    tell_tbl.setStyle(TableStyle([
        ("FONTSIZE", (0,0), (-1,-1), 8),
        ("ROWBACKGROUNDS", (0,0), (-1,-1), [colors.white, colors.HexColor("#fff8f0")]),
        ("GRID", (0,0), (-1,-1), 0.3, colors.HexColor("#eeeeee")),
        ("PADDING", (0,0), (-1,-1), 4),
    ]))
    story.append(tell_tbl)
    story.append(PageBreak())

    # Tonality Specs
    story.append(Paragraph("3. Tonality Specifications (5 Presets)", h1_style))
    story.append(HRFlowable(width="100%", thickness=1, color=colors.HexColor("#cccccc")))
    story.append(Paragraph(
        "Tonality cascades through ALL surfaces: prose, preface, foreword, glossary, about-author, back-cover. "
        "Each preset has distinct voice, hooks, metaphor type, sentence pattern, and forbidden constructs.",
        body_style
    ))
    story.append(Spacer(1, 0.15*inch))
    for tonality, spec in TONALITY_SPECS.items():
        story.append(Paragraph(f"3.{list(TONALITY_SPECS.keys()).index(tonality)+1}. {tonality.value.upper()}", h2_style))
        for key, val in spec.items():
            story.append(Paragraph(f"<b>{key.replace('_',' ').title()}:</b> {val}", body_style))
        story.append(Spacer(1, 0.1*inch))
    story.append(PageBreak())

    # Individual Agent Prompts
    story.append(Paragraph("4. Individual Agent Prompts", h1_style))
    story.append(HRFlowable(width="100%", thickness=1, color=colors.HexColor("#cccccc")))

    for i, (agent_name, data) in enumerate(AGENT_PROMPTS.items()):
        story.append(Paragraph(f"4.{i+1}. Agent: {agent_name.replace('_',' ').title()}", h2_style))
        story.append(HRFlowable(width="100%", thickness=0.5, color=colors.HexColor("#e0e0e0")))

        story.append(Paragraph(f"<b>Purpose:</b> {data.get('purpose','')}", body_style))
        story.append(Paragraph(f"<b>Model:</b> {model_map.get(agent_name, ('?',''))[0]}", body_style))

        if data.get('inputs'):
            story.append(Paragraph("<b>Inputs:</b> " + ", ".join(data['inputs']), body_style))
        if data.get('outputs'):
            story.append(Paragraph("<b>Outputs:</b> " + ", ".join(data['outputs']), body_style))
        if data.get('rationale'):
            story.append(Paragraph(f"<b>Rationale:</b> {data['rationale']}", body_style))

        if data.get('failure_modes'):
            story.append(Paragraph("<b>Known Failure Modes:</b>", h3_style))
            for fm in data['failure_modes']:
                story.append(Paragraph(f"• {fm}", body_style))

        story.append(Paragraph("<b>System Prompt:</b>", h3_style))
        # Split prompt into chunks for PDF rendering
        prompt_text = data.get('system', '')
        for line in prompt_text.split('\n'):
            safe = line.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')
            if safe.strip():
                story.append(Paragraph(safe, code_style))

        if i < len(AGENT_PROMPTS) - 1:
            story.append(PageBreak())

    doc.build(story)
    print(f"Prompts dossier PDF: {out_path}")
    return str(out_path)


def _generate_text_dossier():
    """Fallback text version."""
    out_path = get_settings().output_dir / "prompts_dossier.txt"
    lines = ["AIuthor — PROMPTS DOSSIER", "=" * 60, ""]

    for agent_name, data in AGENT_PROMPTS.items():
        lines += [
            f"AGENT: {agent_name.upper()}", "-" * 40,
            f"Purpose: {data.get('purpose','')}",
            f"Inputs: {', '.join(data.get('inputs',[]))}",
            f"Outputs: {', '.join(data.get('outputs',[]))}",
            f"Rationale: {data.get('rationale','')}",
            "", "Failure Modes:",
        ]
        for fm in data.get('failure_modes', []):
            lines.append(f"  - {fm}")
        lines += ["", "SYSTEM PROMPT:", data.get('system', ''), "", "=" * 60, ""]

    with open(out_path, "w") as f:
        f.write("\n".join(lines))
    print(f"Prompts dossier (text): {out_path}")


if __name__ == "__main__":
    generate_prompts_dossier_pdf()