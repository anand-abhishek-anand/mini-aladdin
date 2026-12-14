"""PDF: A4 pages with tables and line charts (ReportLab, drawn on the server without a browser).

Every text goes through `escape`. ReportLab paragraphs understand markup, including
`<img src="...">`, which would let a portfolio name make the server open a file or a web address.
"""

from __future__ import annotations

import io
from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape

from reportlab.graphics.shapes import Drawing, PolyLine, String
from reportlab.graphics.shapes import Line as Rule
from reportlab.lib.colors import HexColor
from reportlab.lib.enums import TA_LEFT, TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas
from reportlab.platypus import (
    Flowable,
    LongTable,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    TableStyle,
)

from app.reports.content import Chart, Report, Section, Table, show

REGULAR, BOLD = "DejaVu", "DejaVu-Bold"  # the PDF built-in fonts have no ₹ sign
INK, MUTED, GRID, WARN = (HexColor(c) for c in ("#0f172a", "#64748b", "#cbd5e1", "#92400e"))
SERIES = [HexColor(c) for c in ("#257de0", "#f47230", "#94a3b8")]  # as on the web pages
MARGIN = 16 * mm
WIDTH = A4[0] - 2 * MARGIN


@lru_cache
def _register_fonts() -> None:
    folder = Path(__file__).parent / "fonts"
    pdfmetrics.registerFont(TTFont(REGULAR, folder / "DejaVuSans.ttf"))
    pdfmetrics.registerFont(TTFont(BOLD, folder / "DejaVuSans-Bold.ttf"))


def _style(size: float, font: str = REGULAR, **more: Any) -> ParagraphStyle:
    options = {"textColor": INK, "leading": size * 1.4} | more
    return ParagraphStyle(f"{font}{size}", fontName=font, fontSize=size, **options)


BODY = _style(8.5, spaceAfter=3)
INTRO = _style(8.5, spaceAfter=3, keepWithNext=1)
SMALL = _style(7, textColor=MUTED, spaceAfter=2)
WARNING = _style(8, textColor=WARN, spaceAfter=3)
TITLE = _style(17, BOLD, spaceAfter=3)
# keepWithNext: a heading never sits alone at the foot of a page.
SECTION = _style(12, BOLD, spaceBefore=12, spaceAfter=4, keepWithNext=1)
TABLE_TITLE = _style(8.5, BOLD, spaceBefore=6, spaceAfter=2, keepWithNext=1)
CELL_SIZES = (7.0, 6.5, 6.0, 5.5, 5.0)  # a table too wide for the page is set smaller, never cut


def _text(text: str, style: ParagraphStyle) -> Paragraph:
    return Paragraph(escape(text), style)


def _widths(labels: list[str], rows: list[list[str]], size: float) -> list[float] | None:
    """Column widths in which no number or word is cut: only text with spaces wraps.

    None when even that does not fit on the page at this size.
    """

    def measure(split: bool) -> list[float]:
        def widest(text: str, font: str) -> float:
            parts = text.split() if split else [text]
            return max((pdfmetrics.stringWidth(p, font, size) for p in parts), default=0.0)

        return [
            max([widest(label, BOLD), *(widest(row[i], REGULAR) for row in rows)]) + 8
            for i, label in enumerate(labels)
        ]

    full, least = measure(split=False), measure(split=True)
    if sum(full) <= WIDTH:
        stretch = min(WIDTH / sum(full), 1.6)
        return [w * stretch for w in full]
    if sum(least) >= WIDTH:
        return None
    share = (WIDTH - sum(least)) / (sum(full) - sum(least))
    return [low + (high - low) * share for low, high in zip(least, full, strict=True)]


def _table(table: Table) -> list[Flowable]:
    labels = [c.label for c in table.columns]
    shown = [
        [show(v, c.kind) for v, c in zip(row, table.columns, strict=True)] for row in table.rows
    ]
    size, widths = CELL_SIZES[-1], None
    for size in CELL_SIZES:
        widths = _widths(labels, shown, size)
        if widths:
            break
    align = [TA_LEFT if c.kind in ("text", "date") else TA_RIGHT for c in table.columns]
    data = [
        [
            _text(text, _style(size, font, alignment=side))
            for text, side in zip(row, align, strict=True)
        ]
        for font, rows in ((BOLD, [labels]), (REGULAR, shown))
        for row in rows
    ]
    grid = LongTable(
        data, colWidths=widths or [WIDTH / len(labels)] * len(labels), repeatRows=1, hAlign="LEFT"
    )
    grid.setStyle(
        TableStyle(
            [
                ("LINEBELOW", (0, 0), (-1, 0), 0.8, MUTED),
                ("LINEBELOW", (0, 1), (-1, -1), 0.25, GRID),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("TOPPADDING", (0, 0), (-1, -1), 2),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
                ("LEFTPADDING", (0, 0), (-1, -1), 3),
                ("RIGHTPADDING", (0, 0), (-1, -1), 3),
            ]
        )
    )
    title: list[Flowable] = [_text(table.title, TABLE_TITLE)] if table.title else []
    return [*title, grid, Spacer(1, 4)]


def _ticks(low: float, high: float) -> list[float]:
    """About four round values (1, 2, 2.5 or 5 times a power of ten) across the range."""
    span = (high - low) or abs(high) or 1.0
    power = 10.0 ** len(str(int(span))) / 10 if span >= 1 else 1.0
    while power > span:
        power /= 10
    step = next(
        m * power for m in (0.1, 0.2, 0.25, 0.5, 1, 2, 2.5, 5, 10) if span / (m * power) <= 5
    )
    first = int(low // step)
    return [k * step for k in range(first, int(high // step) + 2) if low <= k * step <= high]


def _chart(chart: Chart) -> Flowable | None:
    values = [v for line in chart.lines for v in line.values if v is not None]
    if len(chart.dates) < 2 or not values:
        return None
    height, left, bottom, top = 46 * mm, 22 * mm, 7 * mm, 11 * mm
    low, high = min(values), max(values)
    pad = (high - low) * 0.05 or abs(high) * 0.05 or 1
    low, high = low - pad, high + pad
    drawing = Drawing(WIDTH, height)
    plot_w, plot_h = WIDTH - left - 2 * mm, height - bottom - top

    def y(v: float) -> float:
        return float(bottom + (v - low) / (high - low) * plot_h)

    first, days = chart.dates[0], (chart.dates[-1] - chart.dates[0]).days

    def x(d: date) -> float:
        return float(left + (d - first).days / days * plot_w)

    def label(at: float, up: float, text: str, anchor: str = "start", **more: Any) -> None:
        options = {"fontName": REGULAR, "fontSize": 6.5, "fillColor": MUTED} | more
        drawing.add(String(at, up, text, textAnchor=anchor, **options))

    for tick in _ticks(low, high):
        drawing.add(Rule(left, y(tick), left + plot_w, y(tick), strokeColor=GRID, strokeWidth=0.4))
        text = show(tick, chart.kind)
        label(left - 4, y(tick) - 2, text.removesuffix(".00").replace(".00%", "%"), "end")
    for at, anchor in ((0, "start"), (len(chart.dates) // 2, "middle"), (-1, "end")):
        label(x(chart.dates[at]), 2, f"{chart.dates[at]:%b %Y}", anchor)
    at = left
    for line, colour in zip(chart.lines, SERIES, strict=False):
        points: list[float] = []
        for day, value in zip(chart.dates, line.values, strict=True):
            if value is not None:
                points += [x(day), y(value)]
                continue
            if len(points) >= 4:  # a gap stays a gap
                drawing.add(PolyLine(points, strokeColor=colour, strokeWidth=1.1))
            points = []
        if len(points) >= 4:
            drawing.add(PolyLine(points, strokeColor=colour, strokeWidth=1.1))
        drawing.add(Rule(at, height - 18, at + 10, height - 18, strokeColor=colour, strokeWidth=2))
        label(at + 13, height - 20.5, line.label)
        at += 22 + pdfmetrics.stringWidth(line.label, REGULAR, 6.5)
    label(0, height - 8, chart.title, fontName=BOLD, fontSize=8.5, fillColor=INK)
    return drawing


def _section(section: Section) -> list[Flowable]:
    out: list[Flowable] = [_text(section.title, SECTION)]
    if section.intro:
        out.append(_text(section.intro, INTRO))
    out += [_text(f"Note: {w}", WARNING) for w in section.warnings]
    for chart in section.charts:
        drawing = _chart(chart)
        if drawing is not None:
            out += [drawing, Spacer(1, 8)]
    for table in section.tables:
        if not table.data_only and table.rows:
            out += _table(table)
    if section.notes:
        out.append(Spacer(1, 5))
        out += [_text(f"• {n}", SMALL) for n in section.notes]
    return out


def render(report: Report) -> bytes:
    _register_fonts()
    stamp = f"{report.generated_at:%d %b %Y, %H:%M} IST"

    def footer(canvas: Canvas, document: Any) -> None:
        canvas.saveState()
        canvas.setFont(REGULAR, 6.5)
        canvas.setFillColor(MUTED)
        canvas.drawString(MARGIN, 9 * mm, f"Mini-Aladdin · {stamp} · Educational, not advice")
        canvas.drawRightString(A4[0] - MARGIN, 9 * mm, f"Page {document.page}")
        canvas.restoreState()

    story: list[Flowable] = [_text(report.title, TITLE), _text(f"Generated {stamp}", SMALL)]
    story += [_text(f"{label}: {value}", SMALL) for label, value in report.facts]
    story += [Spacer(1, 4), _text(report.disclaimer, BODY)]
    story += [_text(f"Note: {w}", WARNING) for w in report.warnings]
    for section in report.sections:
        story += _section(section)

    buffer = io.BytesIO()
    SimpleDocTemplate(
        buffer,
        pagesize=A4,
        leftMargin=MARGIN,
        rightMargin=MARGIN,
        topMargin=14 * mm,
        bottomMargin=16 * mm,
        title=report.title,
        author="Mini-Aladdin",
        lang="en-IN",
    ).build(story, onFirstPage=footer, onLaterPages=footer)
    return buffer.getvalue()
