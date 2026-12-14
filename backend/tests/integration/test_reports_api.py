"""Reports, ledger download and dashboard, end to end on stored prices."""

from __future__ import annotations

import csv
import io
import zipfile
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from pypdf import PdfReader
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.models import AuditLog, Transaction
from app.reports.content import show
from app.services.reference_data import seed_reference_data
from tests.auth_helpers import signup
from tests.integration.test_analytics_api import RIL, TCS, Market, weekdays
from tests.portfolio_helpers import Book

D = Decimal


@pytest.fixture
def market(db_session: Session) -> Market:
    seed_reference_data(db_session)
    return Market(db_session, weekdays(date(2024, 1, 1), 320))


@pytest.fixture
def asha(client: TestClient, market: Market) -> dict[str, str]:
    return signup(client, "asha@example.com")


@pytest.fixture
def book(client: TestClient, asha: dict[str, str], market: Market) -> Book:
    book = Book(client, asha, "Core “India” / 2024")
    day = market.days[0]
    book.ok(txn_type="DEPOSIT", trade_date=day, amount=200_000, notes="=1+1")
    book.ok(txn_type="BUY", trade_date=day, symbol=RIL, quantity=100, price=market.ril[0])
    book.ok(txn_type="BUY", trade_date=day, symbol=TCS, quantity=20, price=market.tcs[0])
    return book


def run_everything(book: Book) -> None:
    for path, body in (
        ("/risk/var", {"seed": 7}),
        ("/risk/stress", {}),
        ("/optimization", {"window_days": 252}),
    ):
        response = book.client.post(f"{book.base}{path}", json=body, headers=book.headers)
        assert response.status_code == 200, (path, response.text)


def tables(book: Book) -> dict[str, list[list[str]]]:
    response = book.get("/report", format="csv")
    assert response.status_code == 200, response.text
    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        return {
            name: list(csv.reader(io.StringIO(archive.read(name).decode("utf-8-sig"))))
            for name in archive.namelist()
        }


def pdf_text(content: bytes) -> str:
    pages = PdfReader(io.BytesIO(content)).pages
    return " ".join("\n".join(p.extract_text() for p in pages).split())


def test_report_matches_the_other_endpoints(book: Book) -> None:
    run_everything(book)
    summary = book.summary()
    var = book.get("/risk/var/latest").json()
    files = tables(book)

    figures = dict(files["Summary.csv"][1:])
    assert D(figures["Total value"]) == D(summary["total_value"])
    assert D(figures["Total profit"]) == D(summary["total_pnl"])
    holdings = {row[0]: row for row in files["Holdings.csv"][1:]}
    assert {h["symbol"] for h in summary["holdings"]} == set(holdings) == {RIL, TCS}
    for h in summary["holdings"]:
        assert D(holdings[h["symbol"]][6]) == D(h["market_value"])
    metrics = {m["label"]: m["value"] for m in book.get("/analytics/performance").json()["metrics"]}
    written = {r[0]: r[1] for n in ("Returns and risk", "Ratios") for r in files[f"{n}.csv"][1:]}
    assert metrics.keys() == written.keys()
    for label, value in metrics.items():  # full precision, and a loss is a number, not '-1%
        assert written[label] == "" if value is None else float(written[label]) == value
    first = var["methods"][0]["estimates"][0]
    assert D(files["Value at Risk.csv"][1][2]) == D(first["var_amount"])
    assert len(files["Daily values.csv"]) == 1 + 320
    assert len(files["Stress test.csv"]) > 1 and len(files["Weightings.csv"]) > 2

    # The same total in Excel and, formatted, in the PDF.
    excel = book.get("/report", format="xlsx")
    sheet = load_workbook(io.BytesIO(excel.content))["Summary"]
    assert sheet["B2"].value == pytest.approx(float(summary["total_value"]))
    text = pdf_text(book.get("/report", format="pdf").content)
    assert show(D(summary["total_value"]), "money") in text
    assert show(D(first["var_amount"]), "money") in text
    assert "Generated" in text and "Not investment, tax or legal advice" in text


def test_missing_and_outdated_runs_are_said_out_loud(book: Book, db_session: Session) -> None:
    text = pdf_text(book.get("/report").content)
    assert "you have not run a Value at Risk calculation" in text
    assert "you have not run an optimisation" in text

    run_everything(book)
    parts = {s["key"]: s for s in book.get("/report/contents").json()["sections"]}
    assert all(s["included"] for s in parts.values())
    assert not any(s["outdated"] for s in parts.values())
    assert "earlier portfolio" not in pdf_text(book.get("/report").content)

    db_session.execute(update(Transaction).values(created_at=datetime.now(UTC) + timedelta(days=1)))
    parts = {s["key"]: s for s in book.get("/report/contents").json()["sections"]}
    assert {k for k, s in parts.items() if s["outdated"]} == {"var", "stress", "optimization"}
    assert "earlier portfolio" in pdf_text(book.get("/report").content)


def test_empty_portfolio_still_gives_a_report(client: TestClient, asha: dict[str, str]) -> None:
    empty = Book(client, asha, "Empty")
    for fmt in ("pdf", "xlsx", "csv"):
        response = empty.get("/report", format=fmt)
        assert response.status_code == 200, response.text
    assert "Not available" in pdf_text(empty.get("/report").content)
    parts = empty.get("/report/contents").json()["sections"]
    assert not any(s["included"] for s in parts)


def test_download_headers_names_and_audit(book: Book, db_session: Session) -> None:
    response = book.get("/report", format="pdf")
    assert response.headers["content-type"] == "application/pdf"
    assert response.headers["cache-control"] == "no-store"
    name = response.headers["content-disposition"]
    assert name.startswith('attachment; filename="core-india-2024-report-') and name.endswith(
        '.pdf"'
    )
    assert book.get("/report", format="docx").status_code == 422
    entry = db_session.scalars(select(AuditLog).where(AuditLog.action == "report.download")).one()
    assert entry.entity_id == book.id and entry.details == {"format": "pdf"}


def test_ledger_download_is_complete_and_safe(book: Book, market: Market) -> None:
    wrong = book.ok(
        txn_type="BUY", trade_date=market.days[5], symbol=RIL, quantity=1, price=market.ril[5]
    )
    assert book.reverse(wrong["transaction"]["id"]).status_code == 201
    response = book.get("/transactions/export")
    assert response.status_code == 200 and response.headers["content-type"].startswith("text/csv")
    rows = list(csv.DictReader(io.StringIO(response.content.decode("utf-8-sig"))))
    assert len(rows) == 5  # nothing hidden: the mistake and its reversal are both there
    assert rows[0]["Type"] == "DEPOSIT" and rows[0]["Notes"] == "'=1+1"
    assert rows[-1]["Reverses id"] == wrong["transaction"]["id"]
    cash = sum((D(r["Cash effect"]) for r in rows), D(0))
    assert cash == D(book.summary()["cash"])


def test_only_the_owner_gets_files(client: TestClient, book: Book) -> None:
    other = signup(client, "ravi@example.com")
    for path in ("/report", "/report/contents", "/transactions/export"):
        assert client.get(f"{book.base}{path}", headers=other).status_code == 404
        client.cookies.clear()
        assert client.get(f"{book.base}{path}").status_code == 401
    assert client.get("/api/v1/dashboard").status_code == 401
    assert client.get("/api/v1/dashboard", headers=other).json()["portfolios"] == []


def dashboard(book: Book) -> dict[str, Any]:
    response = book.client.get("/api/v1/dashboard", headers=book.headers)
    assert response.status_code == 200, response.text
    return response.json()  # type: ignore[no-any-return]


def test_dashboard_adds_portfolios_and_shows_each(
    client: TestClient, book: Book, market: Market
) -> None:
    second = Book(client, book.headers, "Second")
    second.ok(txn_type="DEPOSIT", trade_date=market.days[0], amount=5_000)
    Book(client, book.headers, "Unused")
    run_everything(book)

    result = dashboard(book)
    cards = {c["name"]: c for c in result["portfolios"]}
    one, two = book.summary(), second.summary()
    totals = result["totals"]
    assert D(totals["total_value"]) == D(one["total_value"]) + D(two["total_value"])
    assert D(totals["total_pnl"]) == D(one["total_pnl"]) + D(two["total_pnl"])
    assert totals["unvalued"] == []

    card = cards["Core “India” / 2024"]
    metrics = {m["key"]: m["value"] for m in book.get("/analytics/performance").json()["metrics"]}
    assert card["return_since_start"] == metrics["twr"]
    assert card["trend"][-1] == pytest.approx(float(one["total_value"]))
    assert card["var"]["confidence"] == 0.95 and not card["var"]["outdated"]
    assert any("Prices are old" in w for w in card["warnings"])  # the data ends in 2025
    assert cards["Unused"]["var"] is None and cards["Unused"]["warnings"] == []


def test_dashboard_gives_no_total_when_one_portfolio_has_no_price(
    client: TestClient, book: Book, market: Market
) -> None:
    other = Book(client, book.headers, "Unpriced")
    other.ok(txn_type="DEPOSIT", trade_date=market.days[0], amount=5_000)
    other.ok(txn_type="BUY", trade_date=market.days[0], symbol="INFY.NS", quantity=1, price=1500)
    result = dashboard(book)
    assert result["totals"]["total_value"] is None and result["totals"]["total_pnl"] is None
    assert result["totals"]["unvalued"] == ["Unpriced"]
    card = next(c for c in result["portfolios"] if c["name"] == "Unpriced")
    assert "No price for INFY.NS" in card["warnings"]
