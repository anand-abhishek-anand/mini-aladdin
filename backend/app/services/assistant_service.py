"""Conversations with the assistant: run the workflow, store what was asked and answered."""

from __future__ import annotations

import json
import re
import uuid
from collections.abc import Callable, Sequence
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.agents import assistant
from app.ai.llm import ChatModel, ModelTurn, ToolCall, ToolSpec, ToolTurn, Turn, UserTurn
from app.ai.tools.registry import TOOLS, ToolContext, run_tool
from app.core.config import Settings
from app.core.errors import NotFoundError, ServiceUnavailableError
from app.engines.market_data.calendar import IST
from app.models import ChatMessage, Conversation, User
from app.models.enums import MessageRole
from app.providers.registry import ProviderRegistry
from app.schemas.assistant import (
    AnswerDetails,
    AssistantStatus,
    ConversationOut,
    MessageOut,
    SourceOut,
    ToolUse,
)
from app.services.portfolio_service import PortfolioService

EARLIER_QUESTIONS = 4
NO_KEY = "The assistant needs a Google Gemini key: set GEMINI_API_KEY in .env and restart."
DATA_NOTICE = (
    "Your question, the figures needed to answer it (symbols, weights, rupee amounts, portfolio "
    "names) and matching passages from your documents are sent to Google Gemini. Your account name "
    "and email are removed first. On the free tier Google may use this text to improve its "
    "products, and people may read it, so do not upload confidential files."
)


class AssistantService:
    def __init__(
        self,
        session: Session,
        settings: Settings,
        registry: ProviderRegistry,
        user: User,
        model: ChatModel | None,
        *,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self.session = session
        self.settings = settings
        self.registry = registry
        self.user = user
        self.model = model
        self.now = now

    def status(self) -> AssistantStatus:
        return AssistantStatus(
            available=self.model is not None,
            model=self.settings.gemini_model,
            message=None if self.model else NO_KEY,
            data_notice=DATA_NOTICE,
        )

    def ask(
        self, question: str, conversation_id: uuid.UUID | None, portfolio_id: uuid.UUID | None
    ) -> ConversationOut:
        if self.model is None:
            raise ServiceUnavailableError(NO_KEY, code="ASSISTANT_NOT_CONFIGURED")
        if portfolio_id is not None:  # 404 when it is not the user's
            PortfolioService(self.session, self.settings, self.registry, self.user).get(
                portfolio_id
            )
        conversation = self._owned(conversation_id) if conversation_id else None
        earlier = self._earlier(conversation) if conversation else []
        context = ToolContext(
            self.session, self.settings, self.registry, self.user, portfolio_id=portfolio_id
        )
        today = self.now().astimezone(IST).date()
        outcome = assistant.answer(
            WithoutIdentity(self.model, self.user),
            lambda name, arguments: run_tool(context, name, arguments),
            question,
            today=f"{today.isoformat()}",
            earlier=earlier,
            max_rounds=self.settings.assistant_max_tool_rounds,
        )
        # Stored only now: a failed call leaves no half conversation, and can simply be retried.
        if conversation is None:
            conversation = Conversation(
                id=uuid.uuid4(), user_id=self.user.id, title=_title(question)
            )
            self.session.add(conversation)
        conversation.portfolio_id = portfolio_id
        conversation.updated_at = self.now()
        self.session.flush()
        self.session.add(
            ChatMessage(conversation_id=conversation.id, role=MessageRole.USER, content=question)
        )
        self.session.flush()  # keeps the order: question first
        self.session.add(
            ChatMessage(
                conversation_id=conversation.id,
                role=MessageRole.ASSISTANT,
                content=outcome.text,
                details=_details(outcome, self.model.name).model_dump(mode="json"),
            )
        )
        self.session.commit()
        return self.conversation(conversation.id)

    def conversations(self) -> list[Conversation]:
        return list(
            self.session.scalars(
                select(Conversation)
                .where(Conversation.user_id == self.user.id)
                .order_by(Conversation.updated_at.desc())
                .limit(100)
            )
        )

    def conversation(self, conversation_id: uuid.UUID) -> ConversationOut:
        row = self._owned(conversation_id)
        return ConversationOut(
            id=row.id,
            title=row.title,
            portfolio_id=row.portfolio_id,
            updated_at=row.updated_at,
            messages=[MessageOut.model_validate(m) for m in self._messages(row.id)],
        )

    def delete(self, conversation_id: uuid.UUID) -> None:
        self.session.delete(self._owned(conversation_id))
        self.session.commit()

    def _owned(self, conversation_id: uuid.UUID) -> Conversation:
        row = self.session.get(Conversation, conversation_id)
        if row is None or row.user_id != self.user.id:
            raise NotFoundError("Conversation not found", code="CONVERSATION_NOT_FOUND")
        return row

    def _messages(self, conversation_id: uuid.UUID) -> list[ChatMessage]:
        return list(
            self.session.scalars(
                select(ChatMessage)
                .where(ChatMessage.conversation_id == conversation_id)
                .order_by(ChatMessage.id)
            )
        )

    def _earlier(self, conversation: Conversation) -> list[str]:
        """Questions only. Old answers may quote a document, and the planner must not see one."""
        questions = [
            m.content for m in self._messages(conversation.id) if m.role is MessageRole.USER
        ]
        return questions[-EARLIER_QUESTIONS:]


class WithoutIdentity:
    """Replaces the user's name and email in everything sent, and puts them back in replies."""

    def __init__(self, model: ChatModel, user: User) -> None:
        self.name = model.name
        self._model = model
        self._swaps = [(user.email, "[user-email]")]
        if len(user.full_name.strip()) >= 3:
            self._swaps.append((user.full_name.strip(), "[user-name]"))

    def generate(
        self, system: str, turns: Sequence[Turn], tools: Sequence[ToolSpec] = ()
    ) -> ModelTurn:
        reply = self._model.generate(system, [self._outgoing(t) for t in turns], tools)
        return self._model_turn(reply, self._restore)

    def _outgoing(self, turn: Turn) -> Turn:
        if isinstance(turn, UserTurn):
            return UserTurn(self._hide(turn.text))
        if isinstance(turn, ToolTurn):
            return ToolTurn(
                [(self._call(c, self._hide), self._json(r, self._hide)) for c, r in turn.results]
            )
        return self._model_turn(turn, self._hide)

    def _model_turn(self, turn: ModelTurn, change: Callable[[str], str]) -> ModelTurn:
        calls = [self._call(c, change) for c in turn.calls]
        return replace(turn, text=change(turn.text), calls=calls)

    def _call(self, call: ToolCall, change: Callable[[str], str]) -> ToolCall:
        return replace(call, arguments=self._json(call.arguments, change))

    def _hide(self, text: str) -> str:
        for secret, mark in self._swaps:
            text = _replace_ignoring_case(text, secret, mark)
        return text

    def _restore(self, text: str) -> str:
        for secret, mark in self._swaps:
            text = text.replace(mark, secret)
        return text

    @staticmethod
    def _json(value: dict[str, Any], change: Callable[[str], str]) -> dict[str, Any]:
        def walk(v: Any) -> Any:
            if isinstance(v, str):
                return change(v)
            if isinstance(v, dict):
                return {change(k): walk(x) for k, x in v.items()}
            return [walk(x) for x in v] if isinstance(v, list) else v

        result: dict[str, Any] = walk(json.loads(json.dumps(value)))
        return result


def _replace_ignoring_case(text: str, old: str, new: str) -> str:
    return re.sub(re.escape(old), lambda _: new, text, flags=re.IGNORECASE)


def _title(question: str) -> str:
    line = " ".join(question.split())
    return line if len(line) <= 80 else line[:79].rstrip() + "…"


def _details(outcome: assistant.Answer, model: str) -> AnswerDetails:
    # A replaced answer cites nothing, so its sources are not listed either.
    cited = set(outcome.check.cited) if outcome.verified else set()
    return AnswerDetails(
        verified=outcome.verified,
        numbers_checked=outcome.check.checked,
        unsupported=outcome.check.unsupported,
        tools=[
            ToolUse(
                name=u.call.name,
                title=TOOLS[u.call.name].title if u.call.name in TOOLS else u.call.name,
                arguments=u.call.arguments,
                ok=u.result.ok,
                summary=u.result.summary,
                data=u.result.data,
                link=u.result.link,
            )
            for u in outcome.tools
        ],
        sources=[
            SourceOut(
                number=n,
                document_id=p.document_id,
                title=p.title,
                heading=p.heading,
                page=p.page,
                text=p.text,
                shared=p.shared,
            )
            for n, p in enumerate(outcome.passages, start=1)
            if n in cited
        ],
        model=model,
    )
