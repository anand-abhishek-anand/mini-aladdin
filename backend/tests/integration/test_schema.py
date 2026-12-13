"""Migration and constraint tests: the database itself must reject invalid data."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import Engine, inspect, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import (
    Base,
    CashLedgerEntry,
    DailyPrice,
    Holding,
    Portfolio,
    Transaction,
    User,
)
from app.models.enums import CashEntryType, PortfolioStatus, TransactionType
from tests.factories import make_instrument, make_portfolio, make_user

EXPECTED_TABLES = {
    "documents",
    "document_chunks",
    "conversations",
    "chat_messages",
    "api_tokens",
    "users",
    "portfolios",
    "instruments",
    "daily_prices",
    "benchmarks",
    "transactions",
    "holdings",
    "portfolio_snapshots",
    "cash_ledger_entries",
    "risk_analysis_results",
    "ml_models",
    "optimization_results",
    "audit_logs",
}


def _expect_integrity_error(session: Session) -> None:
    with pytest.raises(IntegrityError):
        session.flush()
    session.rollback()


# --- migrations ---------------------------------------------------------------------------


def test_migration_creates_all_tables(engine: Engine) -> None:
    tables = set(inspect(engine).get_table_names())
    assert tables >= EXPECTED_TABLES


def test_models_and_migrations_are_in_sync(engine: Engine) -> None:
    """Fails if someone changes a model without generating a migration."""
    with engine.connect() as connection:
        diff = compare_metadata(MigrationContext.configure(connection), Base.metadata)
    assert diff == []


# --- users & portfolios -------------------------------------------------------------------


def test_user_defaults_and_timestamps(db_session: Session) -> None:
    user = make_user(db_session)
    db_session.refresh(user)
    assert user.is_active is True
    assert user.role.value == "USER"
    assert user.created_at.tzinfo is not None


def test_duplicate_email_rejected(db_session: Session) -> None:
    make_user(db_session, "dup@example.com")
    db_session.add(User(email="dup@example.com", password_hash="x", full_name="Other"))
    _expect_integrity_error(db_session)


def test_email_must_be_lower_case(db_session: Session) -> None:
    db_session.add(User(email="Mixed@Example.com", password_hash="x", full_name="M"))
    _expect_integrity_error(db_session)


def test_portfolio_name_unique_per_owner_only(db_session: Session) -> None:
    alice = make_user(db_session, "alice@example.com")
    bob = make_user(db_session, "bob@example.com")
    make_portfolio(db_session, alice, "Growth")
    make_portfolio(db_session, bob, "Growth")  # same name, different owner: allowed
    db_session.add(Portfolio(owner_id=alice.id, name="Growth"))
    _expect_integrity_error(db_session)


def test_portfolio_defaults(db_session: Session) -> None:
    portfolio = make_portfolio(db_session, make_user(db_session))
    db_session.refresh(portfolio)
    assert portfolio.status is PortfolioStatus.ACTIVE
    assert portfolio.base_currency == "INR"


# --- market data --------------------------------------------------------------------------


def _price(instrument_id: int, **overrides: object) -> DailyPrice:
    values: dict[str, object] = {
        "instrument_id": instrument_id,
        "trade_date": date(2024, 1, 2),
        "open": Decimal("2580.00"),
        "high": Decimal("2610.50"),
        "low": Decimal("2571.25"),
        "close": Decimal("2602.35"),
        "adj_close": Decimal("2602.35"),
        "volume": 5_400_000,
        "source": "yfinance",
    }
    values.update(overrides)
    return DailyPrice(**values)


def test_price_round_trips_with_exact_decimals(db_session: Session) -> None:
    instrument = make_instrument(db_session)
    db_session.add(_price(instrument.id))
    db_session.flush()
    stored = db_session.scalars(select(DailyPrice)).one()
    assert stored.close == Decimal("2602.3500")  # Decimal, not a float approximation
    assert stored.is_synthetic is False


def test_duplicate_price_same_source_rejected_other_source_allowed(db_session: Session) -> None:
    instrument = make_instrument(db_session)
    db_session.add(_price(instrument.id))
    db_session.add(_price(instrument.id, source="demo", is_synthetic=True))
    db_session.flush()
    db_session.add(_price(instrument.id))
    _expect_integrity_error(db_session)


@pytest.mark.parametrize(
    "overrides",
    [
        {"high": Decimal("2500"), "low": Decimal("2600")},  # high < low
        {"close": Decimal("0")},  # non-positive price
        {"volume": -1},
    ],
)
def test_invalid_prices_rejected(db_session: Session, overrides: dict[str, object]) -> None:
    instrument = make_instrument(db_session)
    db_session.add(_price(instrument.id, **overrides))
    _expect_integrity_error(db_session)


# --- ledger -------------------------------------------------------------------------------


def _txn(portfolio: Portfolio, **overrides: object) -> Transaction:
    values: dict[str, object] = {
        "portfolio_id": portfolio.id,
        "txn_type": TransactionType.DEPOSIT,
        "trade_date": date(2024, 1, 2),
        "gross_amount": Decimal("500000"),
        "net_cash_amount": Decimal("500000"),
    }
    values.update(overrides)
    return Transaction(**values)


def test_deposit_and_buy_are_accepted(db_session: Session) -> None:
    portfolio = make_portfolio(db_session, make_user(db_session))
    instrument = make_instrument(db_session)
    deposit = _txn(portfolio)
    buy = _txn(
        portfolio,
        txn_type=TransactionType.BUY,
        instrument_id=instrument.id,
        quantity=Decimal("50"),
        price=Decimal("2602.35"),
        gross_amount=Decimal("130117.50"),
        fees=Decimal("20"),
        taxes=Decimal("145.30"),
        net_cash_amount=Decimal("-130282.80"),
    )
    db_session.add_all([deposit, buy])
    db_session.flush()
    db_session.add(
        CashLedgerEntry(
            portfolio_id=portfolio.id,
            transaction_id=deposit.id,
            entry_date=date(2024, 1, 2),
            entry_type=CashEntryType.DEPOSIT,
            amount=Decimal("500000"),
        )
    )
    db_session.flush()


def test_deposit_with_instrument_rejected(db_session: Session) -> None:
    portfolio = make_portfolio(db_session, make_user(db_session))
    db_session.add(_txn(portfolio, instrument_id=make_instrument(db_session).id))
    _expect_integrity_error(db_session)


def test_buy_without_instrument_rejected(db_session: Session) -> None:
    portfolio = make_portfolio(db_session, make_user(db_session))
    db_session.add(
        _txn(portfolio, txn_type=TransactionType.BUY, quantity=Decimal(1), price=Decimal(10))
    )
    _expect_integrity_error(db_session)


def test_buy_with_zero_quantity_rejected(db_session: Session) -> None:
    portfolio = make_portfolio(db_session, make_user(db_session))
    db_session.add(
        _txn(
            portfolio,
            txn_type=TransactionType.BUY,
            instrument_id=make_instrument(db_session).id,
            quantity=Decimal(0),
            price=Decimal(10),
        )
    )
    _expect_integrity_error(db_session)


def test_negative_fees_rejected(db_session: Session) -> None:
    portfolio = make_portfolio(db_session, make_user(db_session))
    db_session.add(_txn(portfolio, fees=Decimal("-1")))
    _expect_integrity_error(db_session)


def test_unknown_transaction_type_rejected_by_database(db_session: Session) -> None:
    """The CHECK constraint protects the ledger even from raw SQL that bypasses Python."""
    portfolio = make_portfolio(db_session, make_user(db_session))
    with pytest.raises(IntegrityError):
        db_session.execute(
            text(
                "INSERT INTO transactions (id, portfolio_id, txn_type, trade_date, gross_amount,"
                " net_cash_amount) VALUES (gen_random_uuid(), :p, 'GIFT', '2024-01-02', 1, 1)"
            ),
            {"p": portfolio.id},
        )
    db_session.rollback()


def test_transaction_can_be_reversed_only_once(db_session: Session) -> None:
    portfolio = make_portfolio(db_session, make_user(db_session))
    original = _txn(portfolio)
    db_session.add(original)
    db_session.flush()
    db_session.add(
        _txn(portfolio, reverses_transaction_id=original.id, net_cash_amount=Decimal("-500000"))
    )
    db_session.flush()
    db_session.add(
        _txn(portfolio, reverses_transaction_id=original.id, net_cash_amount=Decimal("-500000"))
    )
    _expect_integrity_error(db_session)


def test_zero_cash_entry_rejected(db_session: Session) -> None:
    portfolio = make_portfolio(db_session, make_user(db_session))
    deposit = _txn(portfolio)
    db_session.add(deposit)
    db_session.flush()
    db_session.add(
        CashLedgerEntry(
            portfolio_id=portfolio.id,
            transaction_id=deposit.id,
            entry_date=date(2024, 1, 2),
            entry_type=CashEntryType.DEPOSIT,
            amount=Decimal(0),
        )
    )
    _expect_integrity_error(db_session)


def test_holding_quantity_cannot_be_negative(db_session: Session) -> None:
    portfolio = make_portfolio(db_session, make_user(db_session))
    instrument = make_instrument(db_session)
    db_session.add(
        Holding(
            portfolio_id=portfolio.id,
            instrument_id=instrument.id,
            quantity=Decimal("-5"),
            average_cost=Decimal(100),
            total_cost=Decimal(0),
        )
    )
    _expect_integrity_error(db_session)


def test_user_with_portfolios_cannot_be_hard_deleted(db_session: Session) -> None:
    """ON DELETE RESTRICT: the ledger must outlive accidental user deletion."""
    user = make_user(db_session)
    make_portfolio(db_session, user)
    with pytest.raises(IntegrityError):
        db_session.execute(text("DELETE FROM users WHERE id = :id"), {"id": user.id})
    db_session.rollback()
