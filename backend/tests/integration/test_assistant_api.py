"""Assistant end to end with a scripted model: real tools on a real ledger, documents, stored
conversations, MCP over HTTP, and the walls between users."""

from __future__ import annotations

import json
from collections.abc import Iterator, Sequence
from contextlib import nullcontext
from datetime import UTC, date, datetime, timedelta
from typing import Any

import numpy as np
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.ai.llm import ModelTurn, ToolCall, ToolSpec, ToolTurn, Turn
from app.ai.mcp.server import list_tools
from app.ai.tools.registry import TOOLS
from app.api.v1.assistant import get_model
from app.core.config import get_settings
from app.models import ApiToken, AuditLog, Document, Transaction, User
from app.services.document_service import load_teaching_notes
from app.services.reference_data import seed_reference_data
from tests.auth_helpers import signup
from tests.integration.test_analytics_api import weekdays
from tests.integration.test_optimization_api import store
from tests.portfolio_helpers import Book
from tests.unit.test_assistant_engine import DONE, Script, call

API = "/api/v1/assistant"
RIL, TCS, NIFTY = "RELIANCE.NS", "TCS.NS", "^NSEI"
DAYS = weekdays(date(2023, 1, 2), 420)


class Echo(Script):
    """Writes its answer from the tool results it was given, like an obedient model."""

    def __init__(self, *plan: ModelTurn, template: str) -> None:
        super().__init__(*plan)
        self.template = template
        self.results: list[dict[str, Any]] = []

    def generate(
        self, system: str, turns: Sequence[Turn], tools: Sequence[ToolSpec] = ()
    ) -> ModelTurn:
        self.seen.append((system, list(turns), list(tools)))
        if isinstance(turns[-1], ToolTurn):
            self.results += [r for _, r in turns[-1].results]
        if tools:
            return self.replies.pop(0)
        return ModelTurn(self.template.format(*self.results))


@pytest.fixture
def app(client: TestClient, db_session: Session) -> Iterator[FastAPI]:
    app = client.app
    assert isinstance(app, FastAPI)
    app.state.mcp.sessions = lambda: nullcontext(db_session)
    app.dependency_overrides[get_model] = lambda: None
    yield app


def use(app: FastAPI, model: Script) -> Script:
    app.dependency_overrides[get_model] = lambda: model
    return model


@pytest.fixture
def asha(client: TestClient, app: FastAPI) -> dict[str, str]:
    return signup(client, "asha@example.com")


@pytest.fixture
def ravi(client: TestClient, app: FastAPI) -> dict[str, str]:
    return signup(client, "ravi@example.com")


@pytest.fixture
def book(client: TestClient, db_session: Session, asha: dict[str, str]) -> Book:
    seed_reference_data(db_session)
    rng = np.random.default_rng(9)
    factor = rng.normal(0.0006, 0.008, len(DAYS))
    store(db_session, NIFTY, DAYS, 20000 * np.cumprod(1 + factor))
    for symbol in (RIL, TCS):
        moves = factor + rng.normal(0, 0.012, len(DAYS))
        store(db_session, symbol, DAYS, 1000 * np.cumprod(1 + moves))
    db_session.flush()
    b = Book(client, asha)
    b.ok(txn_type="DEPOSIT", trade_date=DAYS[0], amount=250_000)
    for symbol in (RIL, TCS):
        b.ok(txn_type="BUY", trade_date=DAYS[0], symbol=symbol, quantity=100, price=1000)
    return b


def ask(client: TestClient, headers: dict[str, str], question: str, **body: Any) -> Any:
    return client.post(f"{API}/ask", json={"question": question, **body}, headers=headers)


def code(response: Any) -> str:
    return str(response.json()["error"]["code"])


# ---------------------------------------------------------------- answers
def test_without_a_key_the_assistant_is_off_and_says_how_to_turn_it_on(
    client: TestClient, asha: dict[str, str]
) -> None:
    status = client.get(f"{API}/status", headers=asha).json()
    assert status["available"] is False and "GEMINI_API_KEY" in status["message"]
    assert "Google" in status["data_notice"]
    response = ask(client, asha, "What is my VaR?")
    assert response.status_code == 503 and code(response) == "ASSISTANT_NOT_CONFIGURED"


def test_var_answer_comes_from_the_risk_engine_and_is_stored(
    client: TestClient, app: FastAPI, book: Book
) -> None:
    model = use(
        app,
        Echo(
            call("calculate_value_at_risk", confidence_percent=99),
            DONE,
            template="Your VaR is {0[methods][historical][var]}.",
        ),
    )
    response = ask(client, book.headers, "What is my 99% VaR?", portfolio_id=book.id)
    assert response.status_code == 200, response.text
    body = response.json()
    question, answer = body["messages"]
    assert question["content"] == "What is my 99% VaR?" and question["details"] is None
    details = answer["details"]
    assert details["verified"] and details["numbers_checked"] == 1
    tool = details["tools"][0]
    assert next(iter(tool["data"])) == "portfolio"  # stored in the order the tool wrote
    assert tool["ok"] and tool["link"] == f"/portfolios/{book.id}/risk"
    # The same number the Risk page stored.
    stored = client.get(f"{book.base}/risk/var/latest", headers=book.headers).json()
    amount = float(stored["methods"][0]["estimates"][0]["var_amount"])
    shown = float(tool["data"]["methods"]["historical"]["var"].replace("₹", "").replace(",", ""))
    assert shown == pytest.approx(amount, abs=0.51)

    # A follow-up: the planner sees the earlier question, never the earlier answer.
    model.replies = [DONE]
    model.template = "Nothing to add."
    model.seen.clear()
    ask(client, book.headers, "And why?", conversation_id=body["id"], portfolio_id=book.id)
    assert "What is my 99% VaR?" in repr(model.seen[0][1])
    assert answer["content"] not in repr(model.seen[0][1])
    listed = client.get(f"{API}/conversations", headers=book.headers).json()
    assert len(listed) == 1 and listed[0]["title"] == "What is my 99% VaR?"


def test_every_portfolio_tool_runs_on_a_real_book(
    client: TestClient, app: FastAPI, book: Book, db_session: Session
) -> None:
    before = db_session.scalar(select(func.count()).select_from(Transaction))
    plan = ModelTurn(
        "",
        [
            ToolCall("get_portfolio_summary", {}),
            ToolCall("get_performance", {}),
            ToolCall("run_stress_test", {"market_move_percent": -10}),
            ToolCall("compare_weightings", {"max_weight_percent": 60}),
        ],
    )
    second = ModelTurn(
        "",
        [
            ToolCall("list_portfolios", {}),
            ToolCall("run_stress_test", {}),
            ToolCall("get_forecast", {"symbol": "TCS"}),
            ToolCall("drop_tables", {}),
        ],
    )
    use(app, Echo(plan, second, DONE, template="Done."))
    body = ask(client, book.headers, "Tell me everything").json()
    tools = {t["name"]: t for t in body["messages"][1]["details"]["tools"]}
    summary = tools["get_portfolio_summary"]["data"]
    assert summary["cash"] == "₹50,000" and len(summary["holdings"]) == 2
    assert tools["get_performance"]["data"]["trading_days"] > 300
    assert tools["compare_weightings"]["ok"] and tools["run_stress_test"]["ok"]
    assert tools["get_forecast"]["ok"] is False  # no model deployed: explained, not a crash
    assert "No model is deployed" in tools["get_forecast"]["summary"]
    assert tools["drop_tables"]["ok"] is False
    assert db_session.scalar(select(func.count()).select_from(Transaction)) == before


def test_an_invented_number_never_reaches_the_user(
    client: TestClient, app: FastAPI, book: Book
) -> None:
    use(app, Echo(call("get_portfolio_summary"), DONE, template="You have ₹99,99,999."))
    message = ask(client, book.headers, "How much do I have?").json()["messages"][1]
    assert message["details"]["verified"] is False
    assert message["details"]["unsupported"] == ["₹99,99,999"]
    assert "99,99,999" not in message["content"] and "₹50,000 is cash" in message["content"]


def test_name_and_email_are_not_sent(
    client: TestClient, app: FastAPI, asha: dict[str, str], db_session: Session
) -> None:
    user = db_session.scalar(select(User).where(User.email == "asha@example.com"))
    assert user is not None
    user.full_name = "Asha Verma"
    db_session.flush()
    seed_reference_data(db_session)
    made = client.post("/api/v1/portfolios", json={"name": "Asha Verma savings"}, headers=asha)
    assert made.status_code == 201, made.text
    model = use(
        app,
        Echo(
            call("list_portfolios"),
            call("get_portfolio_summary", portfolio="[user-name] savings"),
            DONE,
            template="Hello [user-name].",
        ),
    )
    question = "I am asha verma (ASHA@example.com). My portfolios?"
    body = ask(client, asha, question).json()
    sent = repr(model.seen).lower()
    assert "verma" not in sent and "asha@example.com" not in sent
    # Put back on our side: in the answer and in the tool's arguments.
    assert body["messages"][1]["content"] == "Hello Asha Verma."
    used = body["messages"][1]["details"]["tools"][1]
    assert used["arguments"] == {"portfolio": "Asha Verma savings"}
    assert "no portfolio called" not in used["summary"]
    assert "[user-name] savings" in repr(model.seen)


# ---------------------------------------------------------------- between users
def test_users_cannot_reach_each_other(
    client: TestClient, app: FastAPI, book: Book, ravi: dict[str, str]
) -> None:
    use(app, Echo(call("get_portfolio_summary", portfolio=book.id), DONE, template="No."))
    foreign = ask(client, ravi, "Show it", portfolio_id=book.id)
    assert foreign.status_code == 404
    tool = ask(client, ravi, "Show it").json()["messages"][1]["details"]["tools"][0]
    assert tool["ok"] is False and "Core India" not in json.dumps(tool)

    use(app, Echo(DONE, template="Hello."))
    mine = ask(client, book.headers, "Hello there").json()["id"]
    url = f"{API}/conversations/{mine}"
    assert client.get(url, headers=ravi).status_code == 404
    assert client.delete(url, headers=ravi).status_code == 404
    assert ask(client, ravi, "Continue", conversation_id=mine).status_code == 404
    assert client.get(f"{API}/conversations", headers=ravi).json()[0]["id"] != mine
    assert client.delete(url, headers=book.headers).status_code == 204
    assert client.get(url, headers=book.headers).status_code == 404
    assert client.get(f"{API}/conversations").status_code == 401


def upload(client: TestClient, headers: dict[str, str], name: str, data: bytes) -> Any:
    return client.post(f"{API}/documents", files={"file": (name, data)}, headers=headers)


def test_documents_are_searched_cited_and_private(
    client: TestClient,
    app: FastAPI,
    asha: dict[str, str],
    ravi: dict[str, str],
    db_session: Session,
) -> None:
    text = b"# Annual report\n\n## Debt\n\nBorrowings were cut by 12% to Rs 340 crore.\n"
    created = upload(client, asha, "..\\secret/report.md", text)
    assert created.status_code == 201, created.text
    document = created.json()
    assert document["filename"] == "report.md" and document["title"] == "Annual report"
    assert document["shared"] is False

    search = call("search_documents", query="debt borrowings")
    use(app, Echo(search, DONE, template="Borrowings fell 12% to ₹340 crore [1]."))
    details = ask(client, asha, "How much debt?").json()["messages"][1]["details"]
    assert details["verified"]
    assert details["sources"][0]["heading"] == "Debt" and details["sources"][0]["number"] == 1
    assert "Borrowings" not in json.dumps(details["tools"])

    # Ravi finds nothing, cannot delete it, and can upload the same file himself.
    use(app, Echo(search, DONE, template="Nothing was found."))
    other = ask(client, ravi, "How much debt?").json()["messages"][1]["details"]
    assert other["tools"][0]["data"] == {"passages_found": 0}
    url = f"{API}/documents/{document['id']}"
    assert client.delete(url, headers=ravi).status_code == 404
    assert client.get(f"{API}/documents", headers=ravi).json() == []
    assert upload(client, ravi, "report.md", text).status_code == 201

    assert code(upload(client, asha, "copy.md", text)) == "DUPLICATE_FILE"
    assert code(upload(client, asha, "run.exe", b"MZ")) == "UNSUPPORTED_FILE"
    assert code(upload(client, asha, "fake.pdf", b"MZ")) == "UNREADABLE_FILE"
    big = b"a" * (get_settings().upload_max_bytes + 1)
    assert code(upload(client, asha, "big.txt", big)) == "FILE_TOO_LARGE"
    assert client.delete(url, headers=asha).status_code == 204
    actions = set(db_session.scalars(select(AuditLog.action)))
    assert {"document.upload", "document.delete"} <= actions


def test_teaching_notes_are_shared_and_follow_the_folder(
    client: TestClient, asha: dict[str, str], db_session: Session, tmp_path: Any
) -> None:
    (tmp_path / "01.md").write_text("# One\n\nCovariance of two stocks.", encoding="utf-8")
    (tmp_path / "02.md").write_text("# Two\n\nThe stocks in a portfolio.", encoding="utf-8")
    assert load_teaching_notes(db_session, tmp_path)["added"] == 2
    assert load_teaching_notes(db_session, tmp_path) == {"added": 0, "removed": 0, "unchanged": 2}
    listed = client.get(f"{API}/documents", headers=asha).json()
    assert [d["shared"] for d in listed] == [True, True]
    url = f"{API}/documents/{listed[0]['id']}"
    assert client.delete(url, headers=asha).status_code == 404  # nobody's to delete
    (tmp_path / "01.md").write_text("# One\n\nChanged.", encoding="utf-8")
    assert load_teaching_notes(db_session, tmp_path) == {"added": 1, "removed": 1, "unchanged": 1}
    assert db_session.scalar(select(func.count()).select_from(Document)) == 2


def test_search_prefers_telling_words_and_survives_odd_input(
    client: TestClient, asha: dict[str, str], db_session: Session, tmp_path: Any
) -> None:
    from app.repositories.document_repository import search

    for i in range(6):
        (tmp_path / f"{i}.md").write_text(f"# N{i}\n\nstocks stocks, note {i}", encoding="utf-8")
    (tmp_path / "x.md").write_text("# Shrinkage\n\nLedoit and Wolf on stocks.", encoding="utf-8")
    load_teaching_notes(db_session, tmp_path)
    user = db_session.scalar(select(User))
    assert user is not None
    hits = search(db_session, user.id, "why does shrinkage help stocks?", 3)
    assert hits[0].document.title == "Shrinkage"
    for odd in ("the of and", "!!! & | <-> :*", "it's a 'quote' \\ back\\slash"):
        assert isinstance(search(db_session, user.id, odd, 3), list)


# ---------------------------------------------------------------- MCP
def mcp(
    client: TestClient, token: str | None, method: str, host: str = "localhost:8000", **params: Any
) -> Any:
    headers = {
        "Accept": "application/json, text/event-stream",
        "Host": host,
        "MCP-Protocol-Version": "2025-06-18",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    body = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}
    return client.post("/api/v1/mcp", json=body, headers=headers)


def new_token(client: TestClient, headers: dict[str, str]) -> dict[str, Any]:
    response = client.post(f"{API}/tokens", json={"name": "Laptop"}, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()  # type: ignore[no-any-return]


def test_mcp_over_http_lists_typed_tools_and_runs_them_as_the_token_owner(
    client: TestClient, book: Book, ravi: dict[str, str], db_session: Session
) -> None:
    token = new_token(client, book.headers)["token"]
    listed = mcp(client, token, "tools/list")
    assert listed.status_code == 200, listed.text
    tools = {t["name"]: t for t in listed.json()["result"]["tools"]}
    assert set(tools) == set(TOOLS)
    for tool in tools.values():
        assert tool["inputSchema"]["type"] == "object" and tool["description"]

    result = mcp(client, token, "tools/call", name="get_portfolio_summary", arguments={})
    data = result.json()["result"]
    assert not data.get("isError") and data["structuredContent"]["cash"] == "₹50,000"
    assert json.loads(data["content"][0]["text"]) == data["structuredContent"]

    # Another user's token cannot name Asha's portfolio, not even by id.
    theirs = new_token(client, ravi)["token"]
    arguments = {"portfolio": book.id}
    denied = mcp(
        client, theirs, "tools/call", name="get_portfolio_summary", arguments=arguments
    ).json()["result"]
    assert denied["isError"] and "Core India" not in json.dumps(denied)
    bad = mcp(
        client,
        token,
        "tools/call",
        name="calculate_value_at_risk",
        arguments={"confidence_percent": 5},
    ).json()["result"]
    assert bad["isError"] and "confidence_percent" in bad["content"][0]["text"]
    used = db_session.scalars(select(AuditLog).where(AuditLog.action == "mcp.tool")).all()
    assert len(used) == 3


def test_mcp_tokens_open_mcp_only_and_stop_when_revoked_or_expired(
    client: TestClient, asha: dict[str, str], ravi: dict[str, str], db_session: Session
) -> None:
    created = new_token(client, asha)
    token = created["token"]
    stored = db_session.scalar(select(ApiToken))
    assert stored is not None and token not in (stored.token_hash, stored.prefix)
    assert "token" not in client.get(f"{API}/tokens", headers=asha).json()[0]

    assert mcp(client, None, "tools/list").status_code == 401
    assert mcp(client, "mat_wrong", "tools/list").status_code == 401
    session_token = asha["Authorization"].removeprefix("Bearer ")
    assert mcp(client, session_token, "tools/list").status_code == 401
    as_login = {"Authorization": f"Bearer {token}"}
    assert client.get("/api/v1/portfolios", headers=as_login).status_code == 401

    url = f"{API}/tokens/{created['id']}"
    assert client.delete(url, headers=ravi).status_code == 404
    assert mcp(client, token, "tools/list").status_code == 200
    assert client.delete(url, headers=asha).status_code == 204
    assert mcp(client, token, "tools/list").status_code == 401

    second = new_token(client, asha)["token"]
    row = db_session.scalar(select(ApiToken).where(ApiToken.revoked_at.is_(None)))
    assert row is not None
    row.expires_at = datetime.now(UTC) - timedelta(seconds=1)
    db_session.flush()
    assert mcp(client, second, "tools/list").status_code == 401


def test_one_person_cannot_use_up_the_questions_of_everyone(
    client: TestClient,
    app: FastAPI,
    asha: dict[str, str],
    ravi: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(get_settings(), "assistant_daily_questions_per_user", 2)
    monkeypatch.setattr(get_settings(), "assistant_daily_questions_total", 3)
    codes = []
    for person in (asha, asha, asha, ravi, ravi):
        use(app, Echo(DONE, template="Hello."))
        codes.append(ask(client, person, "Hello?").status_code)
    # Asha's third is refused. Ravi has one left; then the whole site's three are gone.
    assert codes == [200, 200, 429, 200, 429]


def test_mcp_is_limited_even_without_a_token(client: TestClient, app: FastAPI) -> None:
    codes = [mcp(client, None, "tools/list").status_code for _ in range(241)]
    assert set(codes[:240]) == {401} and codes[240] == 429


def test_mcp_refuses_unknown_hosts(client: TestClient, asha: dict[str, str]) -> None:
    token = new_token(client, asha)["token"]
    assert mcp(client, token, "tools/list", host="localhost").status_code == 200  # behind nginx
    headers = {"Authorization": f"Bearer {token}", "Host": "evil.example"}
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}
    assert client.post("/api/v1/mcp", json=body, headers=headers).status_code in (403, 421)


def test_saving_tools_are_not_advertised_as_read_only() -> None:
    hints = {t.name: t.annotations for t in list_tools()}
    saving = {n for n, a in hints.items() if a is not None and not a.read_only_hint}
    assert saving == {"calculate_value_at_risk", "run_stress_test", "compare_weightings"}
