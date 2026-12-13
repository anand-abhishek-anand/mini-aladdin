"""Documents and passage search. Every read takes the user: there is no unfiltered query here."""

from __future__ import annotations

import math
import uuid
from dataclasses import dataclass

from sqlalchemy import ColumnElement, cast, func, literal, or_, select
from sqlalchemy.dialects.postgresql import REGCONFIG, TSQUERY
from sqlalchemy.orm import Session

from app.models import Document, DocumentChunk

MAX_TERMS = 16


@dataclass(frozen=True)
class Hit:
    chunk: DocumentChunk
    document: Document
    score: float


def visible_to(user_id: uuid.UUID) -> ColumnElement[bool]:
    """The one access rule: your own files, plus the shared notes."""
    return or_(Document.owner_id == user_id, Document.owner_id.is_(None))


def documents(session: Session, user_id: uuid.UUID) -> list[Document]:
    return list(
        session.scalars(
            select(Document)
            .where(visible_to(user_id))
            .order_by(Document.owner_id.is_(None), Document.filename)
        )
    )


def owned(session: Session, user_id: uuid.UUID, document_id: uuid.UUID) -> Document | None:
    return session.scalar(
        select(Document).where(Document.id == document_id, Document.owner_id == user_id)
    )


def count_owned(session: Session, user_id: uuid.UUID) -> int:
    return (
        session.scalar(
            select(func.count()).select_from(Document).where(Document.owner_id == user_id)
        )
        or 0
    )


def by_hash(session: Session, owner_id: uuid.UUID | None, sha256: str) -> Document | None:
    return session.scalar(
        select(Document).where(
            Document.owner_id.is_not_distinct_from(owner_id), Document.sha256 == sha256
        )
    )


def shared_notes(session: Session) -> list[Document]:
    return list(session.scalars(select(Document).where(Document.owner_id.is_(None))))


def search(session: Session, user_id: uuid.UUID, query: str, limit: int) -> list[Hit]:
    """Passages that match any word of the query, best first.

    PostgreSQL stems words ("losses" -> "loss") and drops common ones ("the"). Its ranking does
    not know that "covariance" is a more telling word than "portfolio", so each word is weighted by
    how rare it is (inverse document frequency, as in BM25), and a passage's score is the sum over
    the query's words.
    """
    english = cast(literal("english"), REGCONFIG)
    vector = func.to_tsvector(english, query)
    terms = list(session.scalars(select(func.unnest(func.tsvector_to_array(vector)))))[:MAX_TERMS]
    if not terms:
        return []
    visible = select(DocumentChunk.id).join(Document).where(visible_to(user_id))
    total = session.scalar(select(func.count()).select_from(visible.subquery())) or 0
    scores: dict[int, float] = {}
    for term in terms:
        # Quoted, so a term can never be read as query syntax.
        quoted = "'" + term.replace("\\", "\\\\").replace("'", "''") + "'"
        lexeme = cast(literal(quoted), TSQUERY)
        rows = session.execute(
            # 1: divide by 1 + log(length), so long passages do not win by size alone.
            select(DocumentChunk.id, func.ts_rank(DocumentChunk.search, lexeme, 1))
            .join(Document)
            .where(visible_to(user_id), DocumentChunk.search.op("@@")(lexeme))
        ).all()
        rarity = math.log(1 + (total - len(rows) + 0.5) / (len(rows) + 0.5))
        for chunk_id, rank in rows:
            scores[chunk_id] = scores.get(chunk_id, 0.0) + rarity * float(rank)
    best = sorted(scores, key=lambda i: (-scores[i], i))[:limit]
    found = {
        chunk.id: (chunk, document)
        for chunk, document in session.execute(
            select(DocumentChunk, Document)
            .join(Document)
            .where(DocumentChunk.id.in_(best), visible_to(user_id))
        )
    }
    return [Hit(*found[i], scores[i]) for i in best]
