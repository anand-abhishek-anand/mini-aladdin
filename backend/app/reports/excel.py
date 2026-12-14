"""Excel: an "About" sheet, then one sheet per table with typed, formatted cells."""

from __future__ import annotations

import io
from datetime import datetime

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet

from app.reports.content import Kind, Report, Table

# Lakh and crore grouping. A format has at most two conditions, so a negative number below a
# lakh is right and a larger loss is grouped the western way (-483,358.00).
FORMATS: dict[Kind, str] = {
    "money": r"[>=10000000]##\,##\,##\,##0.00;[>=100000]##\,##\,##0.00;#,##0.00",
    "share": "0.00%",
    "number": "0.####",
    "ratio": "0.00",
    "integer": "#,##0",
    "date": "dd mmm yyyy",
}
_HEAD = Font(bold=True, color="FFFFFF")
_HEAD_FILL = PatternFill("solid", fgColor="0F172A")


def _write(sheet: Worksheet, row: int, column: int, value: object, kind: Kind = "text") -> None:
    cell = sheet.cell(row=row, column=column)
    if isinstance(value, str):
        cell.value = value
        cell.data_type = "s"  # text stays text: "=1+1" in a note must not become a formula
        return
    if isinstance(value, datetime):
        value = value.replace(tzinfo=None)  # Excel has no time zones; the About sheet says IST
        cell.number_format = "dd mmm yyyy hh:mm"
    elif kind in FORMATS:
        cell.number_format = FORMATS[kind]
    cell.value = value


def _table(sheet: Worksheet, table: Table) -> None:
    for c, column in enumerate(table.columns, start=1):
        _write(sheet, 1, c, column.label)
        head = sheet.cell(row=1, column=c)
        head.font, head.fill = _HEAD, _HEAD_FILL
        longest = max((len(str(r[c - 1])) for r in table.rows[:200]), default=0)
        width = 16 if column.kind != "text" else min(48, longest + 2)
        sheet.column_dimensions[get_column_letter(c)].width = max(width, len(column.label) + 2)
        for r, row in enumerate(table.rows, start=2):
            _write(sheet, r, c, row[c - 1], column.kind)
    sheet.freeze_panes = "A2"


def _about(sheet: Worksheet, report: Report) -> None:
    sheet.title = "About"
    sheet.column_dimensions["A"].width = 30
    sheet.column_dimensions["B"].width = 100
    row = 1

    def line(left: str, right: str = "", *, bold: bool = False) -> None:
        nonlocal row
        _write(sheet, row, 1, left)
        sheet.cell(row=row, column=1).font = Font(bold=bold)
        sheet.cell(row=row, column=1).alignment = Alignment(vertical="top")
        if right:
            _write(sheet, row, 2, right)
            sheet.cell(row=row, column=2).alignment = Alignment(wrap_text=True, vertical="top")
        row += 1

    line(report.title, bold=True)
    line("Generated", f"{report.generated_at:%d %b %Y, %H:%M} IST")
    for label, value in report.facts:
        line(label, value)
    line("Please note", report.disclaimer)
    for warning in report.warnings:
        line("Warning", warning)
    for section in report.sections:
        row += 1
        line(section.title, section.intro, bold=True)
        for warning in section.warnings:
            line("Warning", warning)
        for note in section.notes:
            line("", note)


def render(report: Report) -> bytes:
    book = Workbook()
    first = book.active
    assert isinstance(first, Worksheet)
    _about(first, report)
    for table in report.tables():
        _table(book.create_sheet(table.name[:31]), table)  # Excel allows 31 characters
    buffer = io.BytesIO()
    book.save(buffer)
    return buffer.getvalue()
