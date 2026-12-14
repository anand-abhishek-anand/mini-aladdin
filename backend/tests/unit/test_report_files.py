"""The three file formats draw one report: same numbers, no formulas, no markup."""

from __future__ import annotations

import csv
import io
import zipfile
from dataclasses import replace
from datetime import UTC, date, datetime
from decimal import Decimal

import pytest
from openpyxl import load_workbook
from pypdf import PdfReader

from app.reports import csv_files, excel, pdf
from app.reports.content import Chart, Column, Line, Report, Section, Table, indian, show

D = Decimal
NASTY = '=HYPERLINK("http://evil.example","x")'
MARKUP = 'A & B <img src="http://evil.example/x.png"/> <b>bold'


def report(rows: int = 2) -> Report:
    days = [date(2024, 1, d) for d in range(1, 6)]
    return Report(
        title=MARKUP,
        generated_at=datetime(2024, 6, 1, 9, 30, tzinfo=UTC),
        facts=[("Prices", "yfinance")],
        warnings=["Prices are SYNTHETIC"],
        disclaimer="Educational prototype.",
        sections=[
            Section(
                "holdings",
                "Holdings",
                tables=[
                    Table(
                        "Holdings",
                        [
                            Column("Symbol"),
                            Column("Value", "money"),
                            Column("Weight", "share"),
                            Column("Price date", "date"),
                        ],
                        [
                            [NASTY, D("-483358.10"), 0.123456789, date(2024, 5, 31)],
                            *[["TCS.NS", None, 0.5, date(2024, 5, 30)]] * (rows - 1),
                        ],
                    ),
                    Table("Hidden", [Column("Only data")], [["long-list-cell"]], data_only=True),
                ],
                charts=[
                    Chart("Growth", days, [Line("Portfolio", [0.0, 0.1, None, 0.2, 0.3])], "share")
                ],
                notes=["Average-cost method."],
            )
        ],
    )


@pytest.mark.parametrize(
    ("amount", "expected"),
    [
        ("0", "0.00"),
        ("999.5", "999.50"),
        ("1234", "1,234.00"),
        ("483358", "4,83,358.00"),
        ("12345678.9", "1,23,45,678.90"),
        ("-100000", "-1,00,000.00"),
        ("-0.001", "0.00"),
    ],
)
def test_indian_grouping(amount: str, expected: str) -> None:
    assert indian(D(amount)) == expected


def test_cells_as_text() -> None:
    assert show(None, "money") == "—"  # missing is never zero
    assert show(D("-483358.1"), "money") == "\N{MINUS SIGN}₹4,83,358.10"
    assert show(0.12345, "share") == "12.35%"
    assert show(D("10.5000"), "number") == "10.5"
    assert show(-0.00001, "number") == "0"


def test_csv_zip_keeps_values_and_disarms_formulas() -> None:
    with zipfile.ZipFile(io.BytesIO(csv_files.render(report()))) as archive:
        assert sorted(archive.namelist()) == ["Hidden.csv", "Holdings.csv", "README.txt"]
        rows = list(csv.reader(io.StringIO(archive.read("Holdings.csv").decode("utf-8-sig"))))
        about = archive.read("README.txt").decode("utf-8-sig")
    assert rows[1] == ["'" + NASTY, "-483358.10", "0.123456789", "2024-05-31"]
    assert rows[2][1] == ""
    assert "Average-cost method." in about and "SYNTHETIC" in about and "01 Jun 2024" in about


@pytest.mark.parametrize("start", ["=1+1", "+1", "-1", "@SUM(A1)", "\t=1", "\r=1"])
def test_every_formula_start_is_disarmed(start: str) -> None:
    assert csv_files.safe_text(start) == "'" + start
    assert csv_files.safe_text("TCS.NS") == "TCS.NS"


def test_excel_has_typed_cells_and_no_formulas() -> None:
    book = load_workbook(io.BytesIO(excel.render(report())))
    assert book.sheetnames == ["About", "Holdings", "Hidden"]
    sheet = book["Holdings"]
    assert (sheet["A2"].value, sheet["A2"].data_type) == (NASTY, "s")
    assert sheet["B2"].value == pytest.approx(-483358.10) and sheet["B2"].data_type == "n"
    assert sheet["C2"].number_format == "0.00%"
    assert sheet["D2"].value == datetime(2024, 5, 31)
    assert sheet["B3"].value is None
    cells = [c for s in book for row in s.iter_rows() for c in row]
    assert not [c for c in cells if c.data_type == "f"]


def test_pdf_prints_markup_as_text_and_leaves_long_lists_out() -> None:
    document = PdfReader(io.BytesIO(pdf.render(report())))
    text = " ".join("\n".join(p.extract_text() for p in document.pages).split())
    assert '<img src="http://evil.example/x.png"/>' in text  # shown, not fetched
    assert "\N{MINUS SIGN}₹4,83,358.10" in text and "12.35%" in text and "—" in text
    assert "Growth" in text and "Page 1" in text and "SYNTHETIC" in text
    assert "long-list-cell" not in text


def test_pdf_repeats_the_header_of_a_table_over_several_pages() -> None:
    document = PdfReader(io.BytesIO(pdf.render(report(rows=150))))
    assert len(document.pages) >= 3
    assert all("Symbol" in p.extract_text() for p in document.pages[1:3])


def test_numbers_and_words_are_never_cut_by_a_narrow_column() -> None:
    pdf._register_fonts()
    labels = ["Symbol", "Sector", *(f"Unrealised profit {i}" for i in range(6))]
    row = ["RELIANCE.NS", "Fast Moving Consumer Goods " * 4, *["-₹12,34,567.00"] * 6]
    widths = pdf._widths(labels, [row], 7)
    assert widths is not None and sum(widths) == pytest.approx(pdf.WIDTH)
    number = pdf.pdfmetrics.stringWidth(row[2], pdf.REGULAR, 7)
    assert all(w >= number + 6 for w in widths[2:])  # 6: the padding of a cell


def test_a_table_with_huge_amounts_is_set_smaller_instead_of_cut() -> None:
    columns = [Column("Symbol"), *(Column(f"Amount {i}", "money") for i in range(8))]
    table = Table("Wide", columns, [["RELIANCE.NS", *[D("123456789.00")] * 8]])
    base = report()
    wide = replace(base, sections=[Section("wide", "Wide", tables=[table])])
    text = PdfReader(io.BytesIO(pdf.render(wide))).pages[0].extract_text()
    assert text.count("₹12,34,56,789.00") == 8


def test_pdf_starts_the_first_section_on_the_first_page() -> None:
    base = report()
    table_first = replace(base, sections=[replace(base.sections[0], charts=[], intro="Intro.")])
    first = PdfReader(io.BytesIO(pdf.render(table_first))).pages[0].extract_text()
    assert "Intro." in first and "TCS.NS" in first


@pytest.mark.parametrize(
    ("low", "high"), [(0.0, 0.37), (-0.02, 0.013), (81_000, 4_83_358), (-5.0, 5.0), (1.0, 1.0001)]
)
def test_axis_has_a_few_ticks_inside_the_range(low: float, high: float) -> None:
    ticks = pdf._ticks(low, high)
    assert 2 <= len(ticks) <= 6 and low <= ticks[0] and ticks[-1] <= high
