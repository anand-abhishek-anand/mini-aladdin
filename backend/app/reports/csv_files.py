"""CSV: one clean table per file, zipped, with a README for everything that is not a table.

Cells a person can type (a portfolio name, a note) are made safe for spreadsheets: Excel runs a
cell that starts with = + - @ as a formula, even from a CSV ("CSV injection").
"""

from __future__ import annotations

import csv
import io
import zipfile
from datetime import date, datetime
from decimal import Decimal

from app.reports.content import Cell, Report, Table

_FORMULA_STARTS = ("=", "+", "-", "@", "\t", "\r")


def safe_text(value: str) -> str:
    """A leading apostrophe makes a spreadsheet show the text instead of running it."""
    return f"'{value}" if value.startswith(_FORMULA_STARTS) else value


def _cell(value: Cell) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return safe_text(value)
    if isinstance(value, date | datetime):
        return value.isoformat()
    if isinstance(value, Decimal):
        return format(value, "f")  # never 1E+6
    return repr(value)  # full precision: rounding is for reading, not for data


def table_csv(table: Table) -> bytes:
    buffer = io.StringIO()
    out = csv.writer(buffer)
    out.writerow([c.label for c in table.columns])
    out.writerows([_cell(v) for v in row] for row in table.rows)
    return buffer.getvalue().encode("utf-8-sig")  # the mark tells Excel it is UTF-8


def readme(report: Report) -> str:
    lines = [report.title, f"Generated {report.generated_at:%d %b %Y, %H:%M} IST", ""]
    lines += [f"{label}: {value}" for label, value in report.facts]
    lines += ["", report.disclaimer]
    if report.warnings:
        lines += ["", "WARNINGS", *(f"- {w}" for w in report.warnings)]
    for section in report.sections:
        lines += ["", section.title.upper()]
        if section.intro:
            lines.append(section.intro)
        lines += [f"- Warning: {w}" for w in section.warnings]
        lines += [f"- {n}" for n in section.notes]
        lines += [f"  File: {t.name}.csv" for t in section.tables]
    lines += ["", "Shares and returns are fractions: 0.05 means 5%. Empty means not available."]
    return "\r\n".join(lines) + "\r\n"


def render(report: Report) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("README.txt", readme(report).encode("utf-8-sig"))
        for table in report.tables():
            archive.writestr(f"{table.name}.csv", table_csv(table))
    return buffer.getvalue()
