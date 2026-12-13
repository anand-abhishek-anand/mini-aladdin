"""Request and response models for the assistant, its documents and MCP tokens."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator


class AssistantStatus(BaseModel):
    available: bool
    provider: str = "Google Gemini"
    model: str
    message: str | None
    data_notice: str


class AskRequest(BaseModel):
    question: str = Field(min_length=2, max_length=1_000)
    conversation_id: uuid.UUID | None = None  # none = start a new one
    portfolio_id: uuid.UUID | None = None  # what "my portfolio" means

    @field_validator("question")
    @classmethod
    def _not_blank(cls, value: str) -> str:
        if len(value.strip()) < 2:
            raise ValueError("write a question")
        return value.strip()


class ToolUse(BaseModel):
    name: str
    title: str
    arguments: dict[str, Any]
    ok: bool
    summary: str
    data: dict[str, Any]
    link: str | None


class SourceOut(BaseModel):
    number: int  # cited as [number]
    document_id: str
    title: str
    heading: str
    page: int | None
    text: str
    shared: bool


class AnswerDetails(BaseModel):
    verified: bool  # False: the model's wording was replaced by the tools' own sentences
    numbers_checked: int
    unsupported: list[str]
    tools: list[ToolUse]
    sources: list[SourceOut]
    model: str


class MessageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    role: str
    content: str
    created_at: datetime
    details: AnswerDetails | None


class ConversationSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    title: str
    portfolio_id: uuid.UUID | None
    updated_at: datetime


class ConversationOut(ConversationSummary):
    messages: list[MessageOut]


class DocumentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    title: str
    filename: str
    media_type: str
    size_bytes: int
    pages: int | None
    chunk_count: int
    created_at: datetime
    shared: bool


class TokenRequest(BaseModel):
    name: str = Field(min_length=1, max_length=80, pattern=r"\S")
    days: int = Field(default=90, ge=1, le=365)


class TokenOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    prefix: str
    created_at: datetime
    expires_at: datetime
    last_used_at: datetime | None


class TokenCreated(TokenOut):
    token: str  # shown once
