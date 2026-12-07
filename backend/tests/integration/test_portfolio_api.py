"""Portfolio + ledger API: real auth, real PostgreSQL, hand-computed numbers.

The worked example is the same one as tests/unit/test_ledger_engine.py, now driven through
HTTP so that persistence, projections and serialisation are covered too.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import date
from decimal import Decimal
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import CashLedgerEntry, DailyPrice, Holding, Instrument
from app.services.reference_data import seed_reference_data
from tests.auth_helpers import signup

D = Decimal
RIL = "RELIANCE.NS"


@pytest.fixture
def seeded(db_session: Session) -> Session:
    seed_reference_data(db_session)
    return db_session


@pytest.fixture
def asha(client: TestClient, seeded: Session) -> dict[str, str]:
    return signup(client, "asha@example.com")


@pytest.fixture
def ravi(client: TestClient, seeded: Session) -> dict[str, str]:
    return signup(client, "ravi@example.com")


def add_close(
    session: Session, symbol: str, day: date, close: str, source: str = "yfinance"
) -> None:
    instrument = session.scalar(select(Instrument).where(Instrument.symbol == symbol))
    assert instrument is not None
    price = D(close)
    session.add(
        DailyPrice(
            instrument_id=instrument.id,
            trade_date=day,
            open=price,
            high=price,
            low=price,
            close=price,
            adj_close=price,
            volume=1000,
            source=source,
        )
    )
    session.flush()


class Book:
    """Tiny client for one user's portfolio."""

    def __init__(self, client: TestClient, headers: dict[str, str], name: str = "Core India"):
        self.client = client
        self.headers = headers
        response = client.post("/api/v1/portfolios", json={"name": name}, headers=headers)
        assert response.status_code == 201, response.text
        self.id = response.json()["id"]
        self.base = f"/api/v1/portfolios/{self.id}"

    def txn(self, **body: Any) -> Any:
        payload = {
            k: str(v) if isinstance(v, (int, float, Decimal, date)) else v for k, v in body.items()
        }
        return self.client.post(f"{self.base}/transactions", json=payload, headers=self.headers)

    def ok(self, **body: Any) -> dict[str, Any]:
        response = self.txn(**body)
        assert response.status_code == 201, response.text
        return response.json()  # type: ignore[no-any-return]

    def get(self, path: str = "", **params: Any) -> Any:
        return self.client.get(f"{self.base}{path}", headers=self.headers, params=params)

    def reverse(self, txn_id: str, reason: str = "entered by mistake") -> Any:
        return self.client.post(
            f"{self.base}/transactions/{txn_id}/reverse",
            json={"reason": reason},
            headers=self.headers,
        )

    def summary(self) -> dict[str, Any]:
        response = self.get("/summary")
        assert response.status_code == 200, response.text
        return response.json()  # type: ignore[no-any-return]


@pytest.fixture
def book(client: TestClient, asha: dict[str, str]) -> Book:
    return Book(client, asha)


def run_worked_example(book: Book) -> dict[str, dict[str, Any]]:
    ids = {
        "deposit": book.ok(txn_type="DEPOSIT", trade_date=date(2024, 1, 1), amount=100000),
        "buy1": book.ok(
            txn_type="BUY",
            trade_date=date(2024, 1, 2),
            symbol=RIL,
            quantity=10,
            price=2500,
            fees=20,
        ),
        "buy2": book.ok(
            txn_type="BUY",
            trade_date=date(2024, 1, 3),
            symbol=RIL,
            quantity=10,
            price=2600,
            fees=20,
        ),
        "sell": book.ok(
            txn_type="SELL",
            trade_date=date(2024, 2, 1),
            symbol=RIL,
            quantity=5,
            price=2800,
            fees=15,
            taxes=14,
        ),
        "div": book.ok(
            txn_type="DIVIDEND", trade_date=date(2024, 3, 1), symbol=RIL, amount=150, taxes=15
        ),
        "split": book.ok(
            txn_type="SPLIT_ADJUSTMENT", trade_date=date(2024, 4, 1), symbol=RIL, split_ratio=2
        ),
        "withdraw": book.ok(txn_type="WITHDRAWAL", trade_date=date(2024, 5, 1), amount=10000),
    }
    return {k: v["transaction"] for k, v in ids.items()}


# --- the worked example end to end ------------------------------------------------------------


def test_worked_example_summary_matches_hand_calculation(book: Book, seeded: Session) -> None:
    add_close(seeded, RIL, date(2024, 5, 2), "1300")
    run_worked_example(book)
    s = book.summary()

    assert D(s["cash"]) == D("53066")
    assert D(s["net_contributions"]) == D("90000")
    assert D(s["invested_cost"]) == D("38280")
    assert D(s["market_value"]) == D("39000")
    assert D(s["unrealized_pnl"]) == D("720")
    assert D(s["realized_pnl"]) == D("1211")
    assert D(s["dividends"]) == D("135")
    assert D(s["fees_and_taxes"]) == D("84")
    assert D(s["total_value"]) == D("92066")  # 53066 cash + 39000 shares
    # Total P&L = value - money put in = 1211 realized + 720 unrealized + 135 dividends
    assert D(s["total_pnl"]) == D("2066") == D("1211") + D("720") + D("135")
    assert s["price_source"] == "yfinance" and s["prices_synthetic"] is False

    [holding] = s["holdings"]
    assert holding["symbol"] == RIL
    assert D(holding["quantity"]) == 30 and D(holding["average_cost"]) == D("1276")
    assert D(holding["weight"]) == 1
    assert holding["price_date"] == "2024-05-02"


def test_money_is_serialised_as_strings(book: Book) -> None:
    txn = book.ok(txn_type="DEPOSIT", trade_date=date(2024, 1, 1), amount="1000.10")["transaction"]
    assert txn["gross_amount"] == "1000.1000" and isinstance(txn["net_cash_amount"], str)
    stored = book.get("/transactions").json()["items"][0]
    assert stored["gross_amount"] == txn["gross_amount"]  # same text before and after a reload


def test_cash_equals_sum_of_entries_and_reconciles(book: Book, seeded: Session) -> None:
    txns = run_worked_example(book)
    book.reverse(txns["withdraw"]["id"])
    total = seeded.scalar(select(func.sum(CashLedgerEntry.amount)))
    assert total == D(book.summary()["cash"]) == D("63066")
    report = book.get("/reconcile").json()
    assert report["ok"] is True and report["differences"] == []
    entries = book.get("/cash-ledger").json()
    assert {e["entry_type"] for e in entries} >= {
        "DEPOSIT",
        "TRADE_PRINCIPAL",
        "FEE",
        "TAX",
        "REVERSAL",
    }


def test_holdings_projection_is_stored(book: Book, seeded: Session) -> None:
    run_worked_example(book)
    holding = seeded.scalar(select(Holding))
    assert holding is not None
    assert holding.quantity == D("30") and holding.total_cost == D("38280")
    assert holding.realized_pnl == D("1211") and holding.dividends_received == D("135")


# --- rejections ---------------------------------------------------------------------------------


def test_insufficient_cash_and_holdings(book: Book) -> None:
    book.ok(txn_type="DEPOSIT", trade_date=date(2024, 1, 1), amount=1000)
    broke = book.txn(
        txn_type="BUY", trade_date=date(2024, 1, 2), symbol=RIL, quantity=1, price=999, fees=2
    )
    assert broke.status_code == 422 and broke.json()["error"]["code"] == "INSUFFICIENT_CASH"
    assert broke.json()["error"]["details"]["trade_date"] == "2024-01-02"

    book.ok(txn_type="BUY", trade_date=date(2024, 1, 2), symbol=RIL, quantity=1, price=900)
    oversell = book.txn(
        txn_type="SELL", trade_date=date(2024, 1, 3), symbol=RIL, quantity=2, price=900
    )
    assert oversell.json()["error"]["code"] == "INSUFFICIENT_HOLDINGS"
    # Rejected requests leave no trace in the ledger.
    assert book.get("/transactions").json()["total"] == 2


def test_backdated_withdrawal_that_breaks_history_is_rejected(book: Book) -> None:
    book.ok(txn_type="DEPOSIT", trade_date=date(2024, 1, 1), amount=1000)
    book.ok(txn_type="BUY", trade_date=date(2024, 3, 1), symbol=RIL, quantity=1, price=800)
    # Today there is 200 cash, but on 2024-02-01 there was 1000: fine.
    assert (
        book.txn(txn_type="WITHDRAWAL", trade_date=date(2024, 2, 1), amount=150).status_code == 201
    )
    # Withdrawing 500 on 2024-02-01 leaves 500, and the 800 buy on 2024-03-01 then fails.
    late = book.txn(txn_type="WITHDRAWAL", trade_date=date(2024, 2, 1), amount=500)
    assert late.status_code == 422 and late.json()["error"]["details"]["trade_date"] == "2024-03-01"


@pytest.mark.parametrize(
    ("body", "fragment"),
    [
        (
            {"txn_type": "BUY", "trade_date": "2024-01-02", "symbol": RIL, "quantity": "1"},
            "needs: price",
        ),
        (
            {"txn_type": "DEPOSIT", "trade_date": "2024-01-02", "amount": "5", "symbol": RIL},
            "does not take: symbol",
        ),
        (
            {
                "txn_type": "SPLIT_ADJUSTMENT",
                "trade_date": "2024-01-02",
                "symbol": RIL,
                "split_ratio": "1",
            },
            "ratio of 1",
        ),
        (
            {
                "txn_type": "BUY",
                "trade_date": "2024-01-02",
                "symbol": RIL,
                "quantity": "-1",
                "price": "5",
            },
            "greater than 0",
        ),
        ({"txn_type": "DEPOSIT", "trade_date": "2024-01-02", "amount": "1.001"}, "decimal places"),
    ],
)
def test_request_validation(book: Book, body: dict[str, str], fragment: str) -> None:
    response = book.client.post(f"{book.base}/transactions", json=body, headers=book.headers)
    assert response.status_code == 422
    assert fragment in str(response.json()["error"]["details"])


def test_future_date_unknown_symbol_and_archived(book: Book) -> None:
    future = book.txn(txn_type="DEPOSIT", trade_date=date(2099, 1, 1), amount=1)
    assert future.json()["error"]["code"] == "FUTURE_TRADE_DATE"
    book.ok(txn_type="DEPOSIT", trade_date=date(2024, 1, 1), amount=1000)
    unknown = book.txn(
        txn_type="BUY", trade_date=date(2024, 1, 2), symbol="NOPE.NS", quantity=1, price=1
    )
    assert unknown.status_code == 404 and unknown.json()["error"]["code"] == "INSTRUMENT_NOT_FOUND"

    assert (
        book.client.post(f"{book.base}/archive", headers=book.headers).json()["status"]
        == "ARCHIVED"
    )
    blocked = book.txn(txn_type="DEPOSIT", trade_date=date(2024, 1, 2), amount=1)
    assert blocked.json()["error"]["code"] == "PORTFOLIO_ARCHIVED"


def test_price_typo_warning(book: Book, seeded: Session) -> None:
    add_close(seeded, RIL, date(2024, 1, 2), "1341.50")
    book.ok(txn_type="DEPOSIT", trade_date=date(2024, 1, 1), amount=100000)
    fine = book.ok(
        txn_type="BUY", trade_date=date(2024, 1, 2), symbol=RIL, quantity=1, price="1340"
    )
    assert fine["warnings"] == []
    typo = book.ok(
        txn_type="BUY", trade_date=date(2024, 1, 2), symbol=RIL, quantity=1, price="13415"
    )
    assert "away from the 2024-01-02 close" in typo["warnings"][0]
    unchecked = book.ok(
        txn_type="BUY", trade_date=date(2024, 1, 3), symbol=RIL, quantity=1, price="1340"
    )
    assert "could not be sanity-checked" in unchecked["warnings"][0]


# --- reversals --------------------------------------------------------------------------------


def test_reversal_restores_previous_state(book: Book) -> None:
    book.ok(txn_type="DEPOSIT", trade_date=date(2024, 1, 1), amount=10000)
    before = book.summary()
    buy = book.ok(
        txn_type="BUY", trade_date=date(2024, 1, 2), symbol=RIL, quantity=2, price=1000, fees=10
    )
    assert D(book.summary()["cash"]) == D("7990")

    reversal = book.reverse(buy["transaction"]["id"])
    assert reversal.status_code == 201
    assert reversal.json()["reverses_transaction_id"] == buy["transaction"]["id"]
    assert D(reversal.json()["net_cash_amount"]) == D("2010")

    after = book.summary()
    assert (
        after["cash"] == before["cash"]
        and after["holdings"] == []
        and after["closed_positions"] == []
    )
    rows = {t["id"]: t for t in book.get("/transactions").json()["items"]}
    assert rows[buy["transaction"]["id"]]["status"] == "REVERSED"  # kept, not deleted
    assert len(rows) == 3


def test_reversal_rules(book: Book) -> None:
    deposit = book.ok(txn_type="DEPOSIT", trade_date=date(2024, 1, 1), amount=1000)["transaction"]
    book.ok(txn_type="BUY", trade_date=date(2024, 1, 2), symbol=RIL, quantity=1, price=900)

    breaks = book.reverse(deposit["id"])  # the buy would then have no cash
    assert breaks.status_code == 422 and breaks.json()["error"]["code"] == "INSUFFICIENT_CASH"
    assert "later transaction" in breaks.json()["error"]["message"]

    extra = book.ok(txn_type="DEPOSIT", trade_date=date(2024, 1, 5), amount=50)["transaction"]
    reversal = book.reverse(extra["id"]).json()
    assert book.reverse(extra["id"]).json()["error"]["code"] == "ALREADY_REVERSED"
    assert book.reverse(reversal["id"]).json()["error"]["code"] == "CANNOT_REVERSE_REVERSAL"
    assert book.reverse("00000000-0000-0000-0000-000000000000").status_code == 404


# --- ownership: user B must not see or touch user A's portfolio ---------------------------------

OWNED_ENDPOINTS: list[tuple[str, str, Callable[[str], Any] | None]] = [
    ("GET", "", None),
    ("PATCH", "", lambda _: {"name": "hijacked"}),
    ("POST", "/archive", None),
    ("DELETE", "", None),
    ("GET", "/summary", None),
    ("GET", "/transactions", None),
    (
        "POST",
        "/transactions",
        lambda _: {"txn_type": "DEPOSIT", "trade_date": "2024-01-01", "amount": "1"},
    ),
    ("POST", "/transactions/{txn}/reverse", lambda _: {"reason": "not mine"}),
    ("GET", "/cash-ledger", None),
    ("GET", "/reconcile", None),
]


@pytest.mark.parametrize(("method", "path", "body"), OWNED_ENDPOINTS)
def test_other_users_get_404_everywhere(
    book: Book,
    ravi: dict[str, str],
    method: str,
    path: str,
    body: Callable[[str], Any] | None,
) -> None:
    txn = book.ok(txn_type="DEPOSIT", trade_date=date(2024, 1, 1), amount=100)["transaction"]
    url = book.base + path.format(txn=txn["id"])
    response = book.client.request(
        method, url, headers=ravi, json=body(txn["id"]) if body else None
    )
    assert response.status_code == 404, f"{method} {path}: {response.status_code}"
    assert response.json()["error"]["code"] == "PORTFOLIO_NOT_FOUND"
    # Same answer as for a portfolio that does not exist at all: nothing is leaked.
    assert book.get().json()["name"] == "Core India"  # and nothing changed for the owner
    assert book.get("/transactions").json()["total"] == 1


def test_lists_are_per_user(client: TestClient, asha: dict[str, str], ravi: dict[str, str]) -> None:
    Book(client, asha, "Asha's")
    Book(client, ravi, "Ravi's")
    assert [p["name"] for p in client.get("/api/v1/portfolios", headers=asha).json()] == ["Asha's"]
    assert [p["name"] for p in client.get("/api/v1/portfolios", headers=ravi).json()] == ["Ravi's"]


# --- portfolio management -------------------------------------------------------------------------


def test_portfolio_crud(client: TestClient, asha: dict[str, str]) -> None:
    book = Book(client, asha)
    assert book.get().json()["benchmark_code"] == "NIFTY50"
    dup = client.post("/api/v1/portfolios", json={"name": "core india"}, headers=asha)
    assert dup.status_code == 409 and dup.json()["error"]["code"] == "NAME_TAKEN"
    renamed = client.patch(
        book.base, json={"name": "Long term", "benchmark_code": "SENSEX"}, headers=asha
    )
    assert renamed.json()["name"] == "Long term" and renamed.json()["benchmark_code"] == "SENSEX"
    bad = client.patch(book.base, json={"benchmark_code": "DOW"}, headers=asha)
    assert bad.json()["error"]["code"] == "UNKNOWN_BENCHMARK"

    book.ok(txn_type="DEPOSIT", trade_date=date(2024, 1, 1), amount=1)
    blocked = client.delete(book.base, headers=asha)
    assert (
        blocked.status_code == 409
        and blocked.json()["error"]["code"] == "PORTFOLIO_HAS_TRANSACTIONS"
    )

    empty = Book(client, asha, "Scratch")
    assert client.delete(empty.base, headers=asha).status_code == 204
    assert client.get(empty.base, headers=asha).status_code == 404


def test_summary_without_prices_does_not_guess(book: Book) -> None:
    book.ok(txn_type="DEPOSIT", trade_date=date(2024, 1, 1), amount=5000)
    book.ok(txn_type="BUY", trade_date=date(2024, 1, 2), symbol=RIL, quantity=2, price=1000)
    s = book.summary()
    assert s["missing_prices"] == [RIL]
    assert s["market_value"] is None and s["total_value"] is None and s["total_pnl"] is None
    assert D(s["cash"]) == D("3000") and D(s["invested_cost"]) == D("2000")


def test_demo_price_source_is_flagged(book: Book, seeded: Session) -> None:
    add_close(seeded, RIL, date(2024, 1, 3), "1100", source="demo")
    book.ok(txn_type="DEPOSIT", trade_date=date(2024, 1, 1), amount=5000)
    book.ok(txn_type="BUY", trade_date=date(2024, 1, 2), symbol=RIL, quantity=2, price=1000)
    s = book.get("/summary", price_source="demo").json()
    assert s["prices_synthetic"] is True and D(s["market_value"]) == D("2200")


def test_transaction_filters_and_paging(book: Book) -> None:
    run_worked_example(book)
    page = book.get("/transactions", limit=2).json()
    assert page["total"] == 7 and len(page["items"]) == 2
    assert page["items"][0]["txn_type"] == "WITHDRAWAL"  # newest first
    buys = book.get("/transactions", txn_type="BUY").json()
    assert buys["total"] == 2
    assert book.get("/transactions", symbol=RIL).json()["total"] == 5
    assert book.get("/transactions", symbol="NOPE.NS").json()["total"] == 0
