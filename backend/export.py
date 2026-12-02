"""Brief export: PDF (ReportLab) and XLSX (openpyxl).

Only ACCEPTED rows go into the "changes" table; anything unreviewed,
unanswered or unverified is listed under "Open items" so the agency never
mistakes a draft for an instruction.
"""
from __future__ import annotations

import io
from datetime import datetime

import pymupdf
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Image, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from .models import SessionState

COLUMNS = ["#", "Element", "Current value on artwork", "New value", "Location on artwork", "Reason for change",
           "Source (email line or user answer)"]


def annotated_png(state: SessionState, dpi: int = 110) -> bytes:
    """Artwork with numbered boxes: red = accepted change, green = do-not-change."""
    doc = pymupdf.open(state.artwork_path)
    page = doc[0]
    for d in state.do_not_change:
        if d.bbox:
            page.draw_rect(pymupdf.Rect(d.bbox), color=(0.1, 0.6, 0.3), width=1.2, dashes="[3 2] 0")
    for r in state.rows:
        if r.status != "accepted" or not r.bbox or r.element_id.startswith("sheet."):
            continue
        rect = pymupdf.Rect(r.bbox)
        page.draw_rect(rect, color=(0.86, 0.15, 0.15), width=2)
        tag = pymupdf.Rect(rect.x0, rect.y0 - 11, rect.x0 + 7 + 5 * len(r.id), rect.y0)
        page.draw_rect(tag, color=(0.86, 0.15, 0.15), fill=(0.86, 0.15, 0.15))
        page.insert_text((tag.x0 + 2, tag.y1 - 2.5), r.id, fontsize=8, color=(1, 1, 1))
    return page.get_pixmap(dpi=dpi).tobytes("png")


def open_items(state: SessionState) -> list[str]:
    out = [f"{q.id}{' (blocking)' if q.blocking else ''}: {q.question}" for q in state.questions if not q.answer]
    out += [f"{c.id}: {c.description}" for c in state.conflicts if not c.resolution and c.severity != "info"]
    out += [f"{r.id} not yet reviewed: {r.element} → {r.new_value}" for r in state.rows if r.status in ("pending", "needs_review")]
    out += [f"{r.id} value says TBD: {r.element} → {r.new_value}" for r in state.rows if r.status == "accepted" and "TBD" in r.new_value]
    return out


def build_pdf(state: SessionState) -> bytes:
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=landscape(A4), leftMargin=12 * mm, rightMargin=12 * mm,
                            topMargin=12 * mm, bottomMargin=12 * mm, title="Artwork revision brief")
    ss = getSampleStyleSheet()
    small = ParagraphStyle("small", parent=ss["BodyText"], fontSize=7.5, leading=9.5)
    h1, h2 = ss["Title"], ss["Heading2"]
    story: list = [Paragraph("Artwork revision brief: Dancing Fish Berry Crunch (US)", h1),
                   Paragraph(f"Generated {datetime.now():%d %b %Y %H:%M} by ArtBrief · session {state.id} · "
                             f"{sum(r.status == 'accepted' for r in state.rows)} accepted changes · "
                             f"{len(open_items(state))} open items", small), Spacer(1, 4 * mm)]
    img = Image(io.BytesIO(annotated_png(state)))
    w = 265 * mm
    img.drawWidth, img.drawHeight = w, w * img.imageHeight / img.imageWidth
    if img.drawHeight > 150 * mm:
        img.drawHeight, img.drawWidth = 150 * mm, 150 * mm * img.imageWidth / img.imageHeight
    story += [img, Paragraph("Red boxes = changes (numbered as in the table). Green dashed = do not change.", small), PageBreak()]

    def table(data, widths, header_bg):
        t = Table(data, colWidths=widths, repeatRows=1)
        t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), header_bg), ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                               ("VALIGN", (0, 0), (-1, -1), "TOP"), ("GRID", (0, 0), (-1, -1), 0.3, colors.grey),
                               ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f5f5f7")])]))
        return t

    p = lambda s: Paragraph(str(s).replace("&", "&amp;").replace("<", "&lt;"), small)  # noqa: E731
    accepted = [r for r in state.rows if r.status == "accepted"]
    story.append(Paragraph("1. Changes to make", h2))
    if accepted:
        data = [[p(c) for c in COLUMNS]] + [[p(r.id), p(r.element), p(r.current_value), p(r.new_value), p(r.location),
                                            p(r.reason), p(r.source)] for r in accepted]
        story.append(table(data, [10 * mm, 30 * mm, 45 * mm, 45 * mm, 45 * mm, 50 * mm, 48 * mm], colors.HexColor("#b91c1c")))
    else:
        story.append(p("No rows accepted yet."))
    story += [Spacer(1, 5 * mm), Paragraph("2. Do NOT change", h2)]
    data = [[p("Element"), p("Reason")]] + [[p(d.element), p(d.reason)] for d in state.do_not_change]
    story.append(table(data, [90 * mm, 183 * mm], colors.HexColor("#15803d")))
    items = open_items(state)
    story += [Spacer(1, 5 * mm), Paragraph("3. Open items (resolve before release)", h2)]
    story += [p(f"• {i}") for i in items] or [p("None.")]
    resolved = [c for c in state.conflicts if c.resolution]
    if resolved or any(q.answer for q in state.questions):
        story += [Spacer(1, 5 * mm), Paragraph("4. Decisions recorded", h2)]
        story += [p(f"• {q.id}: {q.question} → {q.answer}") for q in state.questions if q.answer]
        story += [p(f"• {c.id}: {c.description[:160]} → {c.resolution}") for c in resolved]
    doc.build(story)
    return buf.getvalue()


def build_xlsx(state: SessionState) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "Brief"
    hdr = COLUMNS + ["Status", "Origin", "Confidence", "Verification"]
    ws.append(hdr)
    for r in state.rows:
        ws.append([r.id, r.element, r.current_value, r.new_value, r.location, r.reason, r.source, r.status, r.origin,
                   r.confidence, r.verification])
    for i, w in enumerate([6, 28, 40, 40, 40, 45, 45, 12, 9, 11, 15], 1):
        ws.column_dimensions[chr(64 + i)].width = w
    for c in ws[1]:
        c.font, c.fill = Font(bold=True, color="FFFFFF"), PatternFill("solid", fgColor="B91C1C")
    for row in ws.iter_rows(min_row=2):
        for c in row:
            c.alignment = Alignment(wrap_text=True, vertical="top")
        if row[7].value == "rejected":
            for c in row:
                c.font = Font(strike=True, color="999999")
    d = wb.create_sheet("Do not change")
    d.append(["Element", "Element id", "Reason"])
    for x in state.do_not_change:
        d.append([x.element, x.element_id, x.reason])
    o = wb.create_sheet("Open items")
    o.append(["Open item"])
    for i in open_items(state):
        o.append([i])
    for sh in (d, o):
        sh.column_dimensions["A"].width = 60
        sh.column_dimensions["C"].width = 70
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
