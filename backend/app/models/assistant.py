"""Assistant tables: searchable documents, conversations, and tokens for outside AI apps."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import BigInteger, Computed, ForeignKey, Identity, Index, String, Text
from sqlalchemy.dialects.postgresql import JSON, TSVECTOR
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, CreatedAtMixin, TimestampMixin, enum_column
from app.models.enums import MessageRole


class Document(CreatedAtMixin, Base):
    """A searchable text. `owner_id` NULL = a project teaching note, readable by every user."""

    __tablename__ = "documents"
    __table_args__ = (
        # NULLS NOT DISTINCT: one shared copy of each note as well.
        Index(
            "uq_documents_owner_sha256",
            "owner_id",
            "sha256",
            unique=True,
            postgresql_nulls_not_distinct=True,
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    owner_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    title: Mapped[str] = mapped_column(String(200))
    filename: Mapped[str] = mapped_column(String(255))
    media_type: Mapped[str] = mapped_column(String(100))
    sha256: Mapped[str] = mapped_column(String(64))
    size_bytes: Mapped[int]
    pages: Mapped[int | None]
    chunk_count: Mapped[int]


class DocumentChunk(Base):
    """One passage. PostgreSQL keeps `search` (its stemmed words) up to date by itself."""

    __tablename__ = "document_chunks"
    __table_args__ = (Index("ix_document_chunks_search", "search", postgresql_using="gin"),)

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    document_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("documents.id", ondelete="CASCADE"), index=True
    )
    position: Mapped[int]
    page: Mapped[int | None]
    heading: Mapped[str] = mapped_column(String(300), default="")
    text: Mapped[str] = mapped_column(Text)
    search: Mapped[Any] = mapped_column(
        TSVECTOR,
        # A heading word counts more than a body word (A > B in ts_rank).
        Computed(
            "setweight(to_tsvector('english'::regconfig, coalesce(heading, '')), 'A') || "
            "setweight(to_tsvector('english'::regconfig, text), 'B')",
            persisted=True,
        ),
        deferred=True,
    )


class Conversation(TimestampMixin, Base):
    __tablename__ = "conversations"
    __table_args__ = (Index("ix_conversations_user_updated", "user_id", "updated_at"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    # The portfolio that "my portfolio" means in this conversation.
    portfolio_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("portfolios.id", ondelete="SET NULL")
    )
    title: Mapped[str] = mapped_column(String(120))


class ChatMessage(CreatedAtMixin, Base):
    __tablename__ = "chat_messages"

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    conversation_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("conversations.id", ondelete="CASCADE"), index=True
    )
    role: Mapped[MessageRole] = mapped_column(enum_column(MessageRole, "chat_message_role", 16))
    content: Mapped[str] = mapped_column(Text)
    # Answers only: tool results used, cited passages, and the outcome of the number check.
    # JSON, not JSONB: JSONB reorders keys, and these results are shown in the order written.
    details: Mapped[dict[str, Any] | None] = mapped_column(JSON(none_as_null=True))


class ApiToken(CreatedAtMixin, Base):
    """A long-lived key that lets an outside AI app use the assistant's tools (MCP only).

    Like refresh tokens, only the SHA-256 hash is stored; the token itself is shown once.
    """

    __tablename__ = "api_tokens"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(String(80))
    prefix: Mapped[str] = mapped_column(String(16))  # to recognise it in a list
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    expires_at: Mapped[datetime]
    last_used_at: Mapped[datetime | None]
    revoked_at: Mapped[datetime | None]
