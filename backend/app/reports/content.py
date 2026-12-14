"""What a report says, independent of the file format.

`report_service` fills a `Report`; `pdf`, `excel` and `csv_files` only draw it. The formats cannot
disagree, because none of them calculates anything.

Cells hold real values (Decimal, float, date), never formatted text. The column's `kind` says how
to show them, so a spreadsheet gets numbers it can add up and the PDF gets "₹4,83,358.00".
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from typing import Literal

# share: fraction shown as a percentage. date and datetime are told apart by the value.
Kind = Literal["text", "money", "share", "number", "ratio", "integer", "date"]
Cell = str | int | float | Decimal | date | datetime | None


@dataclass(frozen=True)
class Column:
    label: str
    kind: Kind = "text"


@dataclass(frozen=True)
class Table:
    name: str  # unique in a report: the sheet name and the CSV file name
    columns: list[Column]
    rows: list[list[Cell]]
    title: str = ""
    data_only: bool = False  # long lists: in Excel and CSV, not in the PDF


@dataclass(frozen=True)
class Line:
    label: str
    values: Sequence[float | None]


@dataclass(frozen=True)
class Chart:
    title: str
    dates: list[date]
    lines: list[Line]
    kind: Literal["money", "share"]


@dataclass(frozen=True)
class Section:
    key: str
    title: str
    intro: str = ""
    tables: list[Table] = field(default_factory=list)
    charts: list[Chart] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)  # method, assumptions, limitations
    warnings: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class Report:
    title: str
    generated_at: datetime  # IST
    facts: list[tuple[str, str]]  # "Prices": "yfinance"...
    sections: list[Section]
    warnings: list[str]
    disclaimer: str

    def tables(self) -> list[Table]:
        return [t for s in self.sections for t in s.tables]


def indian(amount: Decimal, decimals: int = 2) -> str:
    """12,34,567.89: the last three digits, then groups of two."""
    text = f"{abs(amount):.{decimals}f}"
    whole, _, fraction = text.partition(".")
    head, tail = whole[:-3], whole[-3:]
    groups: list[str] = []
    while len(head) > 2:
        groups.insert(0, head[-2:])
        head = head[:-2]
    if head:
        groups.insert(0, head)
    number = ",".join([*groups, tail]) + (f".{fraction}" if fraction else "")
    negative = amount < 0 and any(c in "123456789" for c in number)  # never "-0.00"
    return f"-{number}" if negative else number


def show(value: Cell, kind: Kind) -> str:
    """A cell as text for the PDF. Missing is a dash, never a zero."""
    text = _show(value, kind)
    # A real minus sign: in small print a hyphen is easy to miss, and it turns a loss into a gain.
    return text if kind in ("text", "date") else text.replace("-", "\N{MINUS SIGN}")


def _show(value: Cell, kind: Kind) -> str:
    if value is None:
        return "—"
    if isinstance(value, datetime):
        return value.strftime("%d %b %Y, %H:%M")
    if isinstance(value, date):
        return value.strftime("%d %b %Y")
    if kind == "text" or isinstance(value, str):
        return str(value)
    if kind == "money":
        amount = indian(Decimal(str(value)))
        return f"-₹{amount[1:]}" if amount.startswith("-") else f"₹{amount}"
    if kind == "share":
        return f"{float(value) * 100:.2f}%"
    if kind == "ratio":
        return f"{float(value):.2f}"
    if kind == "integer":
        return indian(Decimal(str(value)), 0)
    plain = f"{Decimal(str(value)):.4f}".rstrip("0").rstrip(".")
    return "0" if plain == "-0" else plain
