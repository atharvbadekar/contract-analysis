import csv
from datetime import datetime, timezone
import io
import json
from typing import Any
from xml.sax.saxutils import escape

from docx import Document as DocxDocument
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Pt, RGBColor
from reportlab.lib import colors
from reportlab.lib.pagesizes import LETTER
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle


NAVY = colors.HexColor("#0F172A")
VIOLET = colors.HexColor("#7C3AED")
TEAL = colors.HexColor("#14B8A6")
SLATE = colors.HexColor("#475569")
LIGHT_BG = colors.HexColor("#F8FAFC")
BORDER_GRAY = colors.HexColor("#CBD5E1")


def _safe(val: Any, default: str = "N/A") -> str:
    if val is None or val == "":
        return default
    return escape(str(val))


def _page_footer(canvas, doc):
    canvas.saveState()
    canvas.setFont("Helvetica", 8)
    canvas.setFillColor(SLATE)
    canvas.drawString(0.75 * inch, 0.45 * inch, "AEGIS AI — Cloud Contract Intelligence | Decision-Support Report")
    canvas.drawRightString(LETTER[0] - 0.75 * inch, 0.45 * inch, f"Page {doc.page}")
    canvas.restoreState()


def generate_pdf_report(bundle: dict[str, Any], report_type: str = "executive") -> bytes:
    """Generate a white-background, navy/violet/teal accented PDF report strictly from persisted findings."""
    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=LETTER,
        leftMargin=0.7 * inch,
        rightMargin=0.7 * inch,
        topMargin=0.75 * inch,
        bottomMargin=0.7 * inch,
        title="AEGIS AI Contract Intelligence Report",
    )

    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "AegisTitle", parent=styles["Title"], fontName="Helvetica-Bold", fontSize=24, textColor=NAVY, spaceAfter=6
    )
    subtitle_style = ParagraphStyle(
        "AegisSub", parent=styles["Normal"], fontName="Helvetica", fontSize=12, textColor=VIOLET, spaceAfter=18
    )
    h1_style = ParagraphStyle(
        "AegisH1", parent=styles["Heading1"], fontName="Helvetica-Bold", fontSize=14, textColor=NAVY, spaceBefore=14, spaceAfter=6
    )
    h2_style = ParagraphStyle(
        "AegisH2", parent=styles["Heading2"], fontName="Helvetica-Bold", fontSize=11, textColor=VIOLET, spaceBefore=10, spaceAfter=4
    )
    body_style = ParagraphStyle(
        "AegisBody", parent=styles["Normal"], fontName="Helvetica", fontSize=9.5, leading=13.5, textColor=NAVY, spaceAfter=6
    )
    cell_style = ParagraphStyle(
        "AegisCell", parent=styles["Normal"], fontName="Helvetica", fontSize=8.5, leading=11.5, textColor=NAVY
    )
    cell_bold = ParagraphStyle(
        "AegisCellBold", parent=styles["Normal"], fontName="Helvetica-Bold", fontSize=8.5, leading=11.5, textColor=colors.white
    )

    contract = bundle.get("contract") or {}
    version = bundle.get("version") or {}
    run = bundle.get("run") or {}
    playbook = bundle.get("playbook") or {}
    entities = bundle.get("entities") or []
    clauses = bundle.get("clauses") or []
    risks = bundle.get("risks") or []
    obligations = bundle.get("obligations") or []
    missing = bundle.get("missing_provisions") or []
    contradictions = bundle.get("contradictions") or []
    spans_by_id = {str(s["id"]): s for s in (bundle.get("evidence_spans") or [])}

    story: list[Any] = []
    report_label = "Detailed Contract Audit Report" if report_type == "detailed_audit" else "Executive Business Report"

    # 1-6. Cover Page
    story.append(Spacer(1, 0.8 * inch))
    story.append(Paragraph("AEGIS AI — Cloud Contract Intelligence", subtitle_style))
    story.append(Paragraph(report_label, title_style))
    story.append(Paragraph("Understand Every Clause. Verify Every Insight.", body_style))
    story.append(Spacer(1, 0.25 * inch))

    meta_rows = [
        [Paragraph("Field", cell_bold), Paragraph("Persisted Value", cell_bold)],
        [Paragraph("Contract Title", cell_style), Paragraph(_safe(contract.get("title")), cell_style)],
        [Paragraph("Original Filename", cell_style), Paragraph(_safe(contract.get("original_filename")), cell_style)],
        [Paragraph("Contract Type", cell_style), Paragraph(_safe(run.get("predicted_contract_type") or contract.get("contract_type")), cell_style)],
        [Paragraph("Reviewing Party", cell_style), Paragraph(_safe(run.get("reviewing_party") or contract.get("reviewing_party")), cell_style)],
        [Paragraph("Business Playbook", cell_style), Paragraph(_safe(playbook.get("name"), "Standard Illustrative Policy"), cell_style)],
        [Paragraph("Analysis Date (UTC)", cell_style), Paragraph(_safe(run.get("created_at") or datetime.now(timezone.utc).isoformat()), cell_style)],
        [Paragraph("Analysis Mode", cell_style), Paragraph(_safe(run.get("analysis_mode")), cell_style)],
        [Paragraph("SHA-256 Checksum", cell_style), Paragraph(_safe(version.get("sha256_checksum")), cell_style)],
    ]
    meta_table = Table(meta_rows, colWidths=[2.0 * inch, 4.9 * inch])
    meta_table.setStyle(
        TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), NAVY),
            ("BACKGROUND", (0, 1), (-1, -1), LIGHT_BG),
            ("GRID", (0, 0), (-1, -1), 0.5, BORDER_GRAY),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("PADDING", (0, 0), (-1, -1), 6),
        ])
    )
    story.append(meta_table)
    story.append(Spacer(1, 0.3 * inch))
    story.append(
        Paragraph(
            "<b>Decision-Support Disclaimer:</b> This report is generated solely from persisted findings extracted by AEGIS AI. "
            "It provides structured contract review support and is not formal legal advice or a guarantee of legal enforceability.",
            body_style,
        )
    )
    story.append(PageBreak())

    # 7-9. Executive Summary, Coverage & Risk Overview
    story.append(Paragraph("1. Executive Summary", h1_style))
    story.append(Paragraph(_safe(run.get("executive_summary"), "Summary not yet generated."), body_style))
    if run.get("plain_english_summary"):
        story.append(Paragraph("Plain-English Overview", h2_style))
        story.append(Paragraph(_safe(run.get("plain_english_summary")), body_style))
    if report_type == "detailed_audit" and run.get("detailed_legal_review"):
        story.append(Paragraph("Detailed Review Narrative", h2_style))
        story.append(Paragraph(_safe(run.get("detailed_legal_review")), body_style))

    breakdown = run.get("risk_score_breakdown") or {}
    story.append(Paragraph("2. Analysis Coverage & Risk Overview", h1_style))
    sev_counts = breakdown.get("severity_counts") or {}
    cov_rows = [
        [Paragraph("Metric", cell_bold), Paragraph("Value", cell_bold)],
        [Paragraph("Business Risk Indicator", cell_style), Paragraph(f"{_safe(run.get('risk_score'), 'Unscored')} ({_safe(breakdown.get('indicator_label'), 'N/A')})", cell_style)],
        [Paragraph("Analysis Coverage", cell_style), Paragraph(f"{run.get('coverage_percent', 0)}%", cell_style)],
        [Paragraph("Severity Counts", cell_style), Paragraph(f"Critical: {sev_counts.get('Critical', 0)} | High: {sev_counts.get('High', 0)} | Medium: {sev_counts.get('Medium', 0)} | Low: {sev_counts.get('Low', 0)}", cell_style)],
        [Paragraph("Verification Summary", cell_style), Paragraph(f"Verified: {breakdown.get('verified_findings', 0)} | Uncertain: {breakdown.get('uncertain_findings', 0)} | Pending Review: {breakdown.get('pending_review_findings', 0)}", cell_style)],
    ]
    cov_table = Table(cov_rows, colWidths=[2.2 * inch, 4.7 * inch])
    cov_table.setStyle(
        TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), VIOLET),
            ("GRID", (0, 0), (-1, -1), 0.5, BORDER_GRAY),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("PADDING", (0, 0), (-1, -1), 6),
        ])
    )
    story.append(cov_table)

    # 10. Detailed Risk Findings
    story.append(Paragraph("3. Risk Findings & Review Recommendations", h1_style))
    if not risks:
        story.append(Paragraph("No persisted risk findings recorded.", body_style))
    else:
        r_rows = [[Paragraph("Severity", cell_bold), Paragraph("Risk & Impact", cell_bold), Paragraph("Verification & Recommendation", cell_bold)]]
        for r in risks:
            ev_quotes = [spans_by_id[str(sid)]["quote"] for sid in (r.get("evidence_span_ids") or []) if str(sid) in spans_by_id]
            ev_snippet = f"<br/><i>Evidence:</i> \"{_safe(ev_quotes[0][:240])}\"" if ev_quotes else ""
            col2 = f"<b>{_safe(r.get('risk_title'))}</b> ({_safe(r.get('affected_party'))})<br/>{_safe(r.get('plain_english_explanation'))}{ev_snippet}"
            col3 = f"<b>Status:</b> {_safe(r.get('verification_status'))}<br/><b>Review Q:</b> {_safe(r.get('suggested_review_question'))}<br/><b>Negotiation:</b> {_safe(r.get('negotiation_recommendation'))}"
            r_rows.append([Paragraph(_safe(r.get("severity")), cell_style), Paragraph(col2, cell_style), Paragraph(col3, cell_style)])
        r_table = Table(r_rows, colWidths=[0.9 * inch, 3.3 * inch, 2.7 * inch], repeatRows=1)
        r_table.setStyle(
            TableStyle([
                ("BACKGROUND", (0, 0), (-1, 0), NAVY),
                ("GRID", (0, 0), (-1, -1), 0.5, BORDER_GRAY),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("PADDING", (0, 0), (-1, -1), 5),
            ])
        )
        story.append(r_table)

    # 11 & 16. Commercial Terms & Clause Analysis
    story.append(Paragraph("4. Commercial Terms & Key Entities", h1_style))
    present_entities = [e for e in entities if e.get("status") != "not_found"]
    if present_entities:
        e_rows = [[Paragraph("Entity", cell_bold), Paragraph("Value", cell_bold), Paragraph("Validation", cell_bold)]]
        for e in present_entities[:25]:
            e_rows.append([
                Paragraph(_safe(e.get("entity_type")), cell_style),
                Paragraph(_safe(e.get("entity_value")), cell_style),
                Paragraph(_safe(e.get("validation_notes") or e.get("status")), cell_style),
            ])
        e_table = Table(e_rows, colWidths=[1.7 * inch, 2.8 * inch, 2.4 * inch], repeatRows=1)
        e_table.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), TEAL), ("GRID", (0, 0), (-1, -1), 0.5, BORDER_GRAY), ("PADDING", (0, 0), (-1, -1), 5)]))
        story.append(e_table)
    else:
        story.append(Paragraph("No persisted entity values extracted.", body_style))

    story.append(Paragraph("5. Clause Analysis (CUAD 41 & Extended Categories)", h1_style))
    filtered_clauses = clauses if report_type == "detailed_audit" else [c for c in clauses if c.get("presence_status") in ("present", "ambiguous", "conflicting")]
    if filtered_clauses:
        c_rows = [[Paragraph("Category", cell_bold), Paragraph("Status", cell_bold), Paragraph("Fact & Evidence", cell_bold)]]
        for c in filtered_clauses:
            ev_quotes = [spans_by_id[str(sid)]["quote"] for sid in (c.get("evidence_span_ids") or []) if str(sid) in spans_by_id]
            ev_txt = f"<br/><i>Quote:</i> \"{_safe(ev_quotes[0][:220])}\"" if ev_quotes else ""
            c_rows.append([
                Paragraph(f"{_safe(c.get('category_name'))} ({_safe(c.get('taxonomy'))})", cell_style),
                Paragraph(f"{_safe(c.get('presence_status'))}<br/>[{_safe(c.get('verification_status'))}]", cell_style),
                Paragraph(f"{_safe(c.get('contractual_fact'), '—')}{ev_txt}", cell_style),
            ])
        c_table = Table(c_rows, colWidths=[1.9 * inch, 1.3 * inch, 3.7 * inch], repeatRows=1)
        c_table.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), NAVY), ("GRID", (0, 0), (-1, -1), 0.5, BORDER_GRAY), ("VALIGN", (0, 0), (-1, -1), "TOP"), ("PADDING", (0, 0), (-1, -1), 5)]))
        story.append(c_table)

    # 12-13. Obligations & Deadlines
    story.append(Paragraph("6. Contractual Obligations & Deadlines", h1_style))
    if obligations:
        o_rows = [[Paragraph("Party", cell_bold), Paragraph("Required Action", cell_bold), Paragraph("Deadline / Trigger", cell_bold)]]
        for o in obligations:
            dl = _safe(o.get("deadline_text"), "Not specified")
            if o.get("due_date"):
                dl += f" (Due: {o['due_date']})"
            o_rows.append([
                Paragraph(_safe(o.get("responsible_party")), cell_style),
                Paragraph(_safe(o.get("required_action")), cell_style),
                Paragraph(dl, cell_style),
            ])
        o_table = Table(o_rows, colWidths=[1.5 * inch, 3.4 * inch, 2.0 * inch], repeatRows=1)
        o_table.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), VIOLET), ("GRID", (0, 0), (-1, -1), 0.5, BORDER_GRAY), ("VALIGN", (0, 0), (-1, -1), "TOP"), ("PADDING", (0, 0), (-1, -1), 5)]))
        story.append(o_table)
    else:
        story.append(Paragraph("No obligations extracted.", body_style))

    # 14-15. Missing Provisions & Contradictions
    story.append(Paragraph("7. Missing Expected Provisions & Potential Contradictions", h1_style))
    if missing:
        for m in missing:
            if m.get("status") != "found":
                story.append(Paragraph(f"• <b>{_safe(m.get('provision_name'))}</b> [{_safe(m.get('status'))}]: {_safe(m.get('practical_relevance'))}", body_style))
    if contradictions:
        for ct in contradictions:
            story.append(Paragraph(f"• <b>{_safe(ct.get('topic'))}</b> [{_safe(ct.get('conflict_status'))}]: {_safe(ct.get('description'))}", body_style))

    # 18-23. Human Review Checklist, Model Config, Limitations & Disclaimer
    story.append(Paragraph("8. Human Review Checklist, Model Configuration & Limitations", h1_style))
    story.append(Paragraph(
        f"<b>Models Used:</b> Primary={_safe(run.get('primary_model'))}, Fast={_safe(run.get('fast_model'))}, "
        f"Verifier={_safe(run.get('verifier_model'))} (Independent family: {'Yes' if run.get('independent_verifier_used') else 'No — cross-prompted verification'}).",
        body_style,
    ))
    story.append(Paragraph(
        "<b>Human Review Checklist:</b> Confirm all items flagged as 'human_review_required', 'insufficient_evidence', or 'conflicting_evidence'; "
        "verify relative deadlines against actual notice/invoice dates; confirm governing jurisdiction requirements with qualified legal counsel.",
        body_style,
    ))
    story.append(Paragraph(
        f"<b>Limitations & Checksum:</b> Document SHA-256={_safe(version.get('sha256_checksum'))}. Extraction quality={_safe(version.get('extraction_quality'))}. "
        "This prototype uses remote cloud LLM inference without local OCR or external legal authority databases and is intended for research and decision support only.",
        body_style,
    ))

    doc.build(story, onFirstPage=_page_footer, onLaterPages=_page_footer)
    return buf.getvalue()


def generate_docx_report(bundle: dict[str, Any], report_type: str = "executive") -> bytes:
    """Generate a clean DOCX audit/executive report strictly from persisted findings."""
    doc = DocxDocument()
    contract = bundle.get("contract") or {}
    version = bundle.get("version") or {}
    run = bundle.get("run") or {}
    playbook = bundle.get("playbook") or {}
    risks = bundle.get("risks") or []
    clauses = bundle.get("clauses") or []
    obligations = bundle.get("obligations") or []
    missing = bundle.get("missing_provisions") or []
    contradictions = bundle.get("contradictions") or []
    spans_by_id = {str(s["id"]): s for s in (bundle.get("evidence_spans") or [])}

    title_p = doc.add_heading("AEGIS AI — Cloud Contract Intelligence", level=0)
    title_p.alignment = WD_ALIGN_PARAGRAPH.LEFT
    sub = doc.add_paragraph("Detailed Contract Audit Report" if report_type == "detailed_audit" else "Executive Business Report")
    sub.runs[0].font.color.rgb = RGBColor(0x7C, 0x3A, 0xED)
    sub.runs[0].font.size = Pt(14)

    doc.add_heading("Contract Metadata", level=1)
    meta_items = [
        ("Title", contract.get("title")),
        ("Filename", contract.get("original_filename")),
        ("Contract Type", run.get("predicted_contract_type") or contract.get("contract_type")),
        ("Reviewing Party", run.get("reviewing_party") or contract.get("reviewing_party")),
        ("Playbook", playbook.get("name", "Default Illustrative Policy")),
        ("Risk Indicator", str(run.get("risk_score") if run.get("risk_score") is not None else "Unscored")),
        ("Coverage", f"{run.get('coverage_percent', 0)}%"),
        ("SHA-256 Checksum", version.get("sha256_checksum")),
    ]
    tbl = doc.add_table(rows=1, cols=2)
    tbl.style = "Table Grid"
    tbl.rows[0].cells[0].text = "Field"
    tbl.rows[0].cells[1].text = "Value"
    for k, v in meta_items:
        row = tbl.add_row().cells
        row[0].text = str(k)
        row[1].text = str(v or "N/A")

    doc.add_heading("Executive Summary", level=1)
    doc.add_paragraph(run.get("executive_summary") or "Summary unavailable.")
    if run.get("plain_english_summary"):
        doc.add_heading("Plain-English Summary", level=2)
        doc.add_paragraph(run["plain_english_summary"])

    doc.add_heading("Risk Findings", level=1)
    for r in risks:
        p = doc.add_paragraph()
        run_b = p.add_run(f"[{r.get('severity')}] {r.get('risk_title')} ({r.get('verification_status')})")
        run_b.bold = True
        doc.add_paragraph(f"Explanation: {r.get('plain_english_explanation')}")
        doc.add_paragraph(f"Business Impact: {r.get('business_impact')}")
        if r.get("negotiation_recommendation"):
            doc.add_paragraph(f"Negotiation Option: {r['negotiation_recommendation']}")
        for sid in r.get("evidence_span_ids") or []:
            sp = spans_by_id.get(str(sid))
            if sp:
                doc.add_paragraph(f"Source Quote: \"{sp['quote']}\"", style="Intense Quote")

    doc.add_heading("Clause Analysis", level=1)
    for c in clauses:
        if report_type == "executive" and c.get("presence_status") not in ("present", "ambiguous", "conflicting"):
            continue
        p = doc.add_paragraph()
        rb = p.add_run(f"{c.get('category_name')} [{c.get('taxonomy')}] — {c.get('presence_status')} ({c.get('verification_status')})")
        rb.bold = True
        if c.get("contractual_fact"):
            doc.add_paragraph(c["contractual_fact"])

    doc.add_heading("Obligations & Deadlines", level=1)
    for o in obligations:
        doc.add_paragraph(f"• {o.get('responsible_party')}: {o.get('required_action')} | Deadline: {o.get('deadline_text') or 'N/A'}")

    doc.add_heading("Missing Provisions & Potential Contradictions", level=1)
    for m in missing:
        if m.get("status") != "found":
            doc.add_paragraph(f"• Missing/Review ({m.get('status')}): {m.get('provision_name')} — {m.get('practical_relevance')}")
    for ct in contradictions:
        doc.add_paragraph(f"• Potential Conflict ({ct.get('conflict_status')}): {ct.get('topic')} — {ct.get('description')}")

    doc.add_heading("Disclaimer & Limitations", level=1)
    doc.add_paragraph(
        f"Models: Primary={run.get('primary_model')}, Fast={run.get('fast_model')}, Verifier={run.get('verifier_model')}. "
        "This document is a decision-support summary generated from persisted AI and deterministic checks and does not constitute legal advice."
    )

    out = io.BytesIO()
    doc.save(out)
    return out.getvalue()


def generate_csv_export(bundle: dict[str, Any]) -> bytes:
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["finding_type", "category_or_title", "status_or_severity", "summary", "verification_status", "evidence_quote"])
    spans_by_id = {str(s["id"]): s for s in (bundle.get("evidence_spans") or [])}

    for c in bundle.get("clauses") or []:
        q = "; ".join(spans_by_id[str(s)]["quote"] for s in (c.get("evidence_span_ids") or []) if str(s) in spans_by_id)
        writer.writerow(["clause", c.get("category_name"), c.get("presence_status"), c.get("contractual_fact") or "", c.get("verification_status"), q])
    for r in bundle.get("risks") or []:
        q = "; ".join(spans_by_id[str(s)]["quote"] for s in (r.get("evidence_span_ids") or []) if str(s) in spans_by_id)
        writer.writerow(["risk", r.get("risk_title"), r.get("severity"), r.get("plain_english_explanation") or "", r.get("verification_status"), q])
    for o in bundle.get("obligations") or []:
        q = "; ".join(spans_by_id[str(s)]["quote"] for s in (o.get("evidence_span_ids") or []) if str(s) in spans_by_id)
        writer.writerow(["obligation", o.get("responsible_party"), o.get("deadline_text") or "unspecified", o.get("required_action") or "", o.get("verification_status"), q])

    return buf.getvalue().encode("utf-8")


def generate_json_export(bundle: dict[str, Any]) -> bytes:
    return json.dumps(bundle, indent=2, default=str, ensure_ascii=False).encode("utf-8")
