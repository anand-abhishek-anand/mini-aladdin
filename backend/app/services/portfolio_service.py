"""Portfolio use-cases: create/manage portfolios, record and reverse transactions, summarise.

Write path for every ledger change:
    lock portfolio row → validate request → replay the *whole* ledger with the change
    → (reject if any date goes invalid) → insert rows → rebuild holdings → audit → commit
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.errors import ConflictError, DomainValidationError, NotFoundError
from app.core.logging import request_id_ctx
from app.engines.market_data.calendar import IST
from app.engines.portfolio.ledger import (
    ZERO,
    LedgerEvent,
    LedgerState,
    LedgerViolationError,
    cash_entries,
    net_cash_effect,
    replay,
    value_position,
)
from app.models import (
    AuditLog,
    Benchmark,
    CashLedgerEntry,
    Instrument,
    Portfolio,
    Transaction,
    User,
)
from app.models.enums import (
    CashEntryType,
    PortfolioStatus,
    TransactionStatus,
    TransactionType,
)
from app.providers.registry import ProviderRegistry
from app.repositories import market_repository as market_repo
from app.repositories import portfolio_repository as repo
from app.schemas.portfolio import (
    HoldingOut,
    PortfolioCreate,
    PortfolioSummary,
    PortfolioUpdate,
    ReconcileReport,
    TransactionCreate,
)

logger = logging.getLogger(__name__)

MONEY_STEP = Decimal("0.0001")
PRICE_STEP = Decimal("0.0001")
QTY_STEP = Decimal("0.000001")
PCT_STEP = Decimal("0.000001")
CASH_TYPES = {TransactionType.DEPOSIT, TransactionType.WITHDRAWAL}
TRADE_TYPES = {TransactionType.BUY, TransactionType.SELL}
# A candidate transaction has no sequence yet; anything larger than every stored value sorts
# it after existing same-day entries, which is where the database will put it.
_NEXT_SEQUENCE = 2**62


def next_weekday(day: date) -> date:
    """T+1 settlement (India since January 2023), ignoring exchange holidays."""
    step = 3 if day.weekday() == 4 else 2 if day.weekday() == 5 else 1
    return day + timedelta(days=step)


@dataclass(frozen=True)
class RecordedTransaction:
    transaction: Transaction
    warnings: list[str]


def _violation_error(err: LedgerViolationError, prefix: str = "") -> DomainValidationError:
    return DomainValidationError(
        f"{prefix}{err.message}",
        code=err.code,
        details={
            "trade_date": err.event.trade_date.isoformat(),
            "transaction_id": str(err.event.id),
        },
    )


class PortfolioService:
    def __init__(
        self,
        session: Session,
        settings: Settings,
        registry: ProviderRegistry,
        user: User,
        *,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self.session = session
        self.settings = settings
        self.registry = registry
        self.user = user
        self.now = now

    def today_ist(self) -> date:
        return self.now().astimezone(IST).date()

    # --- portfolios -------------------------------------------------------------------------

    def get(self, portfolio_id: uuid.UUID, *, lock: bool = False) -> Portfolio:
        portfolio = repo.get_owned_portfolio(self.session, portfolio_id, self.user.id, lock=lock)
        if portfolio is None:
            # 404, not 403: other users' portfolios must be indistinguishable from missing ones.
            raise NotFoundError("Portfolio not found", code="PORTFOLIO_NOT_FOUND")
        return portfolio

    def list_owned(self, *, include_archived: bool = False) -> list[tuple[Portfolio, int]]:
        return repo.list_portfolios(self.session, self.user.id, include_archived=include_archived)

    def create(self, body: PortfolioCreate) -> Portfolio:
        name = body.name.strip()
        if repo.portfolio_name_taken(self.session, self.user.id, name):
            raise ConflictError(f"You already have a portfolio called {name!r}", code="NAME_TAKEN")
        limit = self.settings.max_portfolios_per_user
        if repo.portfolio_count(self.session, self.user.id) >= limit:
            raise DomainValidationError(
                f"You can have {limit} portfolios. Delete one first.", code="TOO_MANY_PORTFOLIOS"
            )
        portfolio = Portfolio(
            owner_id=self.user.id,
            name=name,
            description=body.description,
            benchmark=self._benchmark(body.benchmark_code),
        )
        self.session.add(portfolio)
        self.session.flush()
        self._audit("portfolio.create", portfolio.id, {"name": name})
        self.session.commit()
        return self.get(portfolio.id)

    def update(self, portfolio_id: uuid.UUID, body: PortfolioUpdate) -> Portfolio:
        portfolio = self.get(portfolio_id, lock=True)
        changes = body.model_dump(exclude_unset=True)
        if "name" in changes and changes["name"] is not None:
            name = changes["name"].strip()
            if repo.portfolio_name_taken(self.session, self.user.id, name, exclude=portfolio.id):
                raise ConflictError(
                    f"You already have a portfolio called {name!r}", code="NAME_TAKEN"
                )
            portfolio.name = name
        if "description" in changes:
            portfolio.description = changes["description"]
        if "benchmark_code" in changes:
            # Assign the relationship, not just the foreign key: the already-loaded
            # `portfolio.benchmark` would otherwise still show the old one until a reload.
            portfolio.benchmark = self._benchmark(changes["benchmark_code"])
        self._audit("portfolio.update", portfolio.id, {k: str(v) for k, v in changes.items()})
        self.session.commit()
        return self.get(portfolio.id)

    def archive(self, portfolio_id: uuid.UUID) -> Portfolio:
        portfolio = self.get(portfolio_id, lock=True)
        if portfolio.status is not PortfolioStatus.ARCHIVED:
            portfolio.status = PortfolioStatus.ARCHIVED
            portfolio.archived_at = self.now()
            self._audit("portfolio.archive", portfolio.id, {})
            self.session.commit()
        return self.get(portfolio.id)

    def delete(self, portfolio_id: uuid.UUID) -> None:
        portfolio = self.get(portfolio_id, lock=True)
        if repo.transaction_count(self.session, portfolio.id):
            raise ConflictError(
                "A portfolio with transactions cannot be deleted (the ledger is permanent). "
                "Archive it instead.",
                code="PORTFOLIO_HAS_TRANSACTIONS",
            )
        self._audit("portfolio.delete", portfolio.id, {"name": portfolio.name})
        self.session.delete(portfolio)
        self.session.commit()

    def _benchmark(self, code: str | None) -> Benchmark | None:
        if not code:
            return None
        benchmark = repo.get_benchmark_by_code(self.session, code)
        if benchmark is None:
            raise DomainValidationError(f"Unknown benchmark {code!r}", code="UNKNOWN_BENCHMARK")
        return benchmark

    # --- transactions -----------------------------------------------------------------------

    def record(self, portfolio_id: uuid.UUID, body: TransactionCreate) -> RecordedTransaction:
        portfolio = self.get(portfolio_id, lock=True)
        if portfolio.status is PortfolioStatus.ARCHIVED:
            raise DomainValidationError("This portfolio is archived", code="PORTFOLIO_ARCHIVED")
        limit = self.settings.max_transactions_per_portfolio
        if repo.transaction_count(self.session, portfolio.id) >= limit:
            raise DomainValidationError(
                f"A portfolio can hold {limit} transactions", code="TOO_MANY_TRANSACTIONS"
            )
        if body.trade_date > self.today_ist():
            raise DomainValidationError(
                "Trade date cannot be in the future", code="FUTURE_TRADE_DATE"
            )

        instrument = self._instrument(body.symbol) if body.symbol else None
        if instrument is not None and not instrument.is_active:
            raise DomainValidationError(
                f"{instrument.symbol} is inactive", code="INACTIVE_INSTRUMENT"
            )

        # Quantize to the column scale *before* use, so the replay, the stored row and the API
        # response all hold exactly the same number.
        quantity = body.quantity.quantize(QTY_STEP) if body.quantity is not None else None
        price = body.price.quantize(PRICE_STEP) if body.price is not None else None
        split_ratio = body.split_ratio.quantize(QTY_STEP) if body.split_ratio is not None else None
        fees = (body.fees or ZERO).quantize(MONEY_STEP)
        taxes = (body.taxes or ZERO).quantize(MONEY_STEP)
        if body.txn_type in TRADE_TYPES:
            assert quantity is not None and price is not None
            gross = (quantity * price).quantize(MONEY_STEP)
        elif body.txn_type is TransactionType.SPLIT_ADJUSTMENT:
            gross = ZERO.quantize(MONEY_STEP)
        else:
            assert body.amount is not None
            gross = body.amount.quantize(MONEY_STEP)

        candidate = LedgerEvent(
            id=uuid.uuid4(),
            sequence=_NEXT_SEQUENCE,
            trade_date=body.trade_date,
            txn_type=body.txn_type,
            instrument_id=instrument.id if instrument else None,
            quantity=quantity,
            price=price,
            gross_amount=gross,
            fees=fees,
            taxes=taxes,
            split_ratio=split_ratio,
        )
        events = [*repo.ledger_events(self.session, portfolio.id), candidate]
        try:
            state = replay(events)
        except LedgerViolationError as err:
            raise _violation_error(err) from err

        txn = Transaction(
            id=candidate.id,
            portfolio_id=portfolio.id,
            instrument_id=candidate.instrument_id,
            txn_type=body.txn_type,
            trade_date=body.trade_date,
            settlement_date=next_weekday(body.trade_date) if body.txn_type in TRADE_TYPES else None,
            quantity=quantity,
            price=price,
            gross_amount=gross,
            fees=fees,
            taxes=taxes,
            net_cash_amount=net_cash_effect(body.txn_type, gross, fees, taxes),
            split_ratio=split_ratio,
            notes=body.notes,
            created_by_id=self.user.id,
        )
        self.session.add(txn)
        self.session.flush()
        for kind, amount in cash_entries(body.txn_type, gross, fees, taxes):
            self.session.add(
                CashLedgerEntry(
                    portfolio_id=portfolio.id,
                    transaction_id=txn.id,
                    entry_date=body.trade_date,
                    entry_type=kind,
                    amount=amount,
                    description=self._describe(body.txn_type, kind, instrument),
                )
            )
        if portfolio.inception_date is None or body.trade_date < portfolio.inception_date:
            portfolio.inception_date = body.trade_date
        repo.replace_holdings(self.session, portfolio.id, state)
        warnings = self._price_warnings(body, instrument)
        self._audit(
            "transaction.create",
            portfolio.id,
            {"transaction_id": str(txn.id), "type": body.txn_type.value, "symbol": body.symbol},
        )
        self.session.commit()
        self.session.refresh(txn, ["instrument"])
        return RecordedTransaction(txn, warnings)

    def reverse(self, portfolio_id: uuid.UUID, txn_id: uuid.UUID, reason: str) -> Transaction:
        """Cancel a transaction by adding an equal-and-opposite one. Nothing is deleted."""
        portfolio = self.get(portfolio_id, lock=True)
        original = repo.get_transaction(self.session, portfolio.id, txn_id)
        if original is None:
            raise NotFoundError("Transaction not found", code="TRANSACTION_NOT_FOUND")
        if original.reverses_transaction_id is not None:
            raise DomainValidationError(
                "This entry is itself a reversal and cannot be reversed",
                code="CANNOT_REVERSE_REVERSAL",
            )
        if original.status is TransactionStatus.REVERSED:
            raise ConflictError("Transaction is already reversed", code="ALREADY_REVERSED")

        try:
            state = replay(repo.ledger_events(self.session, portfolio.id, exclude=original.id))
        except LedgerViolationError as err:
            raise _violation_error(err, "Reversing this would break a later transaction: ") from err

        reversal = Transaction(
            portfolio_id=portfolio.id,
            instrument_id=original.instrument_id,
            txn_type=original.txn_type,
            trade_date=original.trade_date,
            settlement_date=original.settlement_date,
            quantity=original.quantity,
            price=original.price,
            gross_amount=original.gross_amount,
            fees=original.fees,
            taxes=original.taxes,
            net_cash_amount=-original.net_cash_amount,
            split_ratio=original.split_ratio,
            notes=f"Reversal: {reason}",
            reverses_transaction_id=original.id,
            created_by_id=self.user.id,
        )
        self.session.add(reversal)
        self.session.flush()
        for entry in repo.cash_entries_for(self.session, original.id):
            self.session.add(
                CashLedgerEntry(
                    portfolio_id=portfolio.id,
                    transaction_id=reversal.id,
                    entry_date=entry.entry_date,
                    entry_type=CashEntryType.REVERSAL,
                    amount=-entry.amount,
                    description=f"Reversal of {entry.entry_type.value.lower()}",
                )
            )
        original.status = TransactionStatus.REVERSED
        repo.replace_holdings(self.session, portfolio.id, state)
        self._audit(
            "transaction.reverse",
            portfolio.id,
            {"transaction_id": str(original.id), "reversal_id": str(reversal.id), "reason": reason},
        )
        self.session.commit()
        self.session.refresh(reversal, ["instrument"])
        return reversal

    def _instrument(self, symbol: str) -> Instrument:
        instrument = market_repo.get_instrument_by_symbol(self.session, symbol)
        if instrument is None:
            raise NotFoundError(
                f"Unknown instrument {symbol!r}. Register it under Market data first.",
                code="INSTRUMENT_NOT_FOUND",
            )
        return instrument

    @staticmethod
    def _describe(txn_type: TransactionType, kind: CashEntryType, inst: Instrument | None) -> str:
        what = f"{txn_type.value.lower()} {inst.symbol}" if inst else txn_type.value.lower()
        return f"{kind.value.lower().replace('_', ' ')}: {what}"

    def _price_warnings(self, body: TransactionCreate, instrument: Instrument | None) -> list[str]:
        """Typo guard: compare the trade price with the stored close for that day."""
        if body.txn_type not in TRADE_TYPES or instrument is None or body.price is None:
            return []
        source = self.registry.get(None).name
        close = repo.close_on(self.session, instrument.id, source, body.trade_date)
        if close is None or close <= 0:
            return [
                f"No stored {source} close for {instrument.symbol} on {body.trade_date}; "
                "the price could not be sanity-checked."
            ]
        deviation = abs(body.price / close - 1)
        if deviation > Decimal(str(self.settings.trade_price_warning_threshold)):
            return [
                f"Price {body.price} is {deviation:.0%} away from the {body.trade_date} close of "
                f"{close} ({source}). Check for a typo; the transaction was still recorded."
            ]
        return []

    # --- reads ------------------------------------------------------------------------------

    def summary(self, portfolio_id: uuid.UUID, price_source: str | None = None) -> PortfolioSummary:
        portfolio = self.get(portfolio_id)
        provider = self.registry.get(price_source)
        state = self._replay(portfolio.id)
        instruments = repo.instruments_by_id(self.session, list(state.positions))
        marks = repo.latest_marks(
            self.session, [i for i, p in state.positions.items() if p.is_open], provider.name
        )

        open_rows: list[HoldingOut] = []
        closed_rows: list[HoldingOut] = []
        missing: list[str] = []
        for iid, position in state.positions.items():
            inst = instruments[iid]
            mark = marks.get(iid)
            value = value_position(position, mark)
            row = HoldingOut(
                symbol=inst.symbol,
                name=inst.name,
                sector=inst.sector,
                quantity=position.quantity,
                average_cost=position.average_cost.quantize(PCT_STEP),
                total_cost=position.total_cost.quantize(MONEY_STEP),
                realized_pnl=position.realized_pnl.quantize(MONEY_STEP),
                dividends=position.dividends.quantize(MONEY_STEP),
                last_transaction_date=position.last_transaction_date,
                last_price=mark.price if mark else None,
                price_date=mark.price_date if mark else None,
                market_value=_q(value.market_value),
                unrealized_pnl=_q(value.unrealized_pnl),
                unrealized_pct=_q(value.unrealized_pct, PCT_STEP),
                weight=None,
            )
            if position.is_open:
                open_rows.append(row)
                if mark is None:
                    missing.append(inst.symbol)
            else:
                closed_rows.append(row)

        complete = not missing
        market_value = sum((r.market_value or ZERO for r in open_rows), ZERO) if complete else None
        if market_value:
            for row in open_rows:
                assert row.market_value is not None
                row.weight = (row.market_value / market_value).quantize(PCT_STEP)
        open_rows.sort(key=lambda r: r.market_value or r.total_cost, reverse=True)
        closed_rows.sort(key=lambda r: r.symbol)

        cash = state.cash
        invested = state.cost_of_open_positions
        total_value = cash + market_value if market_value is not None else None
        price_dates = [r.price_date for r in open_rows if r.price_date]
        return PortfolioSummary(
            portfolio_id=portfolio.id,
            price_source=provider.name,
            prices_synthetic=provider.info.is_synthetic,
            oldest_price_date=min(price_dates) if price_dates else None,
            cash=cash.quantize(MONEY_STEP),
            net_contributions=state.net_contributions.quantize(MONEY_STEP),
            invested_cost=invested.quantize(MONEY_STEP),
            market_value=_q(market_value),
            total_value=_q(total_value),
            unrealized_pnl=_q(market_value - invested if market_value is not None else None),
            realized_pnl=state.realized_pnl.quantize(MONEY_STEP),
            dividends=state.dividends.quantize(MONEY_STEP),
            fees_and_taxes=state.fees_and_taxes.quantize(MONEY_STEP),
            total_pnl=_q(
                total_value - state.net_contributions if total_value is not None else None
            ),
            missing_prices=sorted(missing),
            holdings=open_rows,
            closed_positions=closed_rows,
        )

    def reconcile(self, portfolio_id: uuid.UUID) -> ReconcileReport:
        """Prove the projections still match the ledger (they are derived data)."""
        portfolio = self.get(portfolio_id)
        state = self._replay(portfolio.id)
        from_entries = repo.cash_balance(self.session, portfolio.id)
        differences: list[str] = []
        if from_entries != state.cash:
            differences.append(f"cash: entries {from_entries} != replay {state.cash}")
        stored = {h.instrument_id: h for h in repo.list_holdings(self.session, portfolio.id)}
        for iid, position in state.positions.items():
            holding = stored.pop(iid, None)
            if holding is None:
                differences.append(f"instrument {iid}: missing holding row")
                continue
            for name, stored_value, replayed in (
                ("quantity", holding.quantity, position.quantity),
                ("total_cost", holding.total_cost, position.total_cost),
                ("realized_pnl", holding.realized_pnl, position.realized_pnl),
            ):
                if abs(stored_value - replayed) > MONEY_STEP:
                    differences.append(
                        f"{holding.instrument.symbol} {name}: {stored_value} != {replayed}"
                    )
        differences += [
            f"{h.instrument.symbol}: holding row with no ledger activity" for h in stored.values()
        ]
        if differences:
            logger.error("portfolio %s failed reconciliation: %s", portfolio.id, differences)
        return ReconcileReport(
            ok=not differences,
            cash_from_entries=from_entries,
            cash_from_replay=state.cash,
            holdings_checked=len(state.positions),
            differences=differences,
        )

    def _replay(self, portfolio_id: uuid.UUID) -> LedgerState:
        try:
            return replay(repo.ledger_events(self.session, portfolio_id))
        except (
            LedgerViolationError
        ) as err:  # pragma: no cover - writes validate, so this means corruption
            logger.exception("stored ledger for %s is invalid", portfolio_id)
            raise _violation_error(err, "Stored ledger is inconsistent: ") from err

    def _audit(self, action: str, portfolio_id: uuid.UUID, details: dict[str, object]) -> None:
        self.session.add(
            AuditLog(
                user_id=self.user.id,
                action=action,
                entity_type="portfolio",
                entity_id=str(portfolio_id),
                details={k: v for k, v in details.items() if v is not None},
                request_id=request_id_ctx.get(),
            )
        )


def _q(value: Decimal | None, step: Decimal = MONEY_STEP) -> Decimal | None:
    return value.quantize(step) if value is not None else None
