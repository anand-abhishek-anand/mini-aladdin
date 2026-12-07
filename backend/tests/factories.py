"""Small helpers that create valid rows, so each test only spells out what it is testing."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from sqlalchemy.orm import Session

from app.core.security import hash_password
from app.models import Instrument, Portfolio, User
from app.models.enums import Exchange, InstrumentType


def make_user(session: Session, email: str = "asha@example.com") -> User:
    user = User(email=email, password_hash=hash_password("S3cure-pass!"), full_name="Asha Rao")
    session.add(user)
    session.flush()
    return user


def make_portfolio(session: Session, owner: User, name: str = "Core India") -> Portfolio:
    portfolio = Portfolio(owner_id=owner.id, name=name, inception_date=date(2024, 1, 1))
    session.add(portfolio)
    session.flush()
    return portfolio


def make_instrument(session: Session, symbol: str = "RELIANCE.NS") -> Instrument:
    instrument = Instrument(
        symbol=symbol,
        exchange=Exchange.NSE,
        name="Reliance Industries Ltd",
        instrument_type=InstrumentType.EQUITY,
        sector="Energy",
    )
    session.add(instrument)
    session.flush()
    return instrument


ONE = Decimal("1")
