"""Shared helpers for portfolio-level API tests."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import DailyPrice, Instrument

D = Decimal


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
