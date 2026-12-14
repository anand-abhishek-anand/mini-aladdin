"""AI assistant: questions, conversations, searchable documents and MCP tokens."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, File, Response, UploadFile, status

from app.ai.llm import ChatModel, get_chat_model
from app.api.deps import UPLOAD, AppSettings, CurrentUser, DbSession, Limiter
from app.core.errors import DomainValidationError
from app.core.ratelimit import DAY, Rule
from app.models import Document
from app.providers.registry import ProviderRegistry, get_provider_registry
from app.schemas.assistant import (
    AskRequest,
    AssistantStatus,
    ConversationOut,
    ConversationSummary,
    DocumentOut,
    TokenCreated,
    TokenOut,
    TokenRequest,
)
from app.services.assistant_service import AssistantService
from app.services.document_service import DocumentService
from app.services.token_service import TokenService

router = APIRouter(prefix="/assistant", tags=["AI assistant"])


def get_model(settings: AppSettings) -> ChatModel | None:
    return get_chat_model(settings)


def get_assistant_service(
    db: DbSession,
    settings: AppSettings,
    user: CurrentUser,
    registry: Annotated[ProviderRegistry, Depends(get_provider_registry)],
    model: Annotated[ChatModel | None, Depends(get_model)],
) -> AssistantService:
    return AssistantService(db, settings, registry, user, model)


def get_document_service(
    db: DbSession, settings: AppSettings, user: CurrentUser
) -> DocumentService:
    return DocumentService(db, settings, user)


def get_token_service(db: DbSession, user: CurrentUser) -> TokenService:
    return TokenService(db, user)


Assistant = Annotated[AssistantService, Depends(get_assistant_service)]
Documents = Annotated[DocumentService, Depends(get_document_service)]
Tokens = Annotated[TokenService, Depends(get_token_service)]


@router.get("/status", response_model=AssistantStatus, summary="Is it set up, and what is sent?")
def assistant_status(service: Assistant) -> AssistantStatus:
    return service.status()


@router.post("/ask", response_model=ConversationOut, summary="Ask a question")
def ask(
    body: AskRequest, service: Assistant, settings: AppSettings, limiter: Limiter
) -> ConversationOut:
    if service.model is not None:  # days change at midnight UTC (05:30 in India)
        mine, everyone = (
            settings.assistant_daily_questions_per_user,
            settings.assistant_daily_questions_total,
        )
        limiter.check(Rule("ask-user", mine, DAY, "questions today"), str(service.user.id))
        limiter.check(Rule("ask-all", everyone, DAY, "questions on this site today"))
    return service.ask(body.question, body.conversation_id, body.portfolio_id)


@router.get("/conversations", response_model=list[ConversationSummary], summary="Conversations")
def conversations(service: Assistant) -> list[ConversationSummary]:
    return [ConversationSummary.model_validate(c) for c in service.conversations()]


@router.get("/conversations/{conversation_id}", response_model=ConversationOut)
def conversation(conversation_id: uuid.UUID, service: Assistant) -> ConversationOut:
    return service.conversation(conversation_id)


@router.delete("/conversations/{conversation_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_conversation(conversation_id: uuid.UUID, service: Assistant) -> Response:
    service.delete(conversation_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


def _document(row: Document) -> DocumentOut:
    return DocumentOut(
        id=row.id,
        title=row.title,
        filename=row.filename,
        media_type=row.media_type,
        size_bytes=row.size_bytes,
        pages=row.pages,
        chunk_count=row.chunk_count,
        created_at=row.created_at,
        shared=row.owner_id is None,
    )


@router.get("/documents", response_model=list[DocumentOut], summary="Your files + shared notes")
def documents(service: Documents) -> list[DocumentOut]:
    return [_document(d) for d in service.documents()]


@router.post(
    "/documents",
    dependencies=[UPLOAD],
    response_model=DocumentOut,
    status_code=status.HTTP_201_CREATED,
    summary="Upload a PDF, text or Markdown file (visible to you only)",
)
def upload_document(
    service: Documents, settings: AppSettings, file: Annotated[UploadFile, File()]
) -> DocumentOut:
    if not file.filename:
        raise DomainValidationError("The file has no name", code="UNSUPPORTED_FILE")
    # One byte more than allowed is enough to know it is too large.
    data = file.file.read(settings.upload_max_bytes + 1)
    return _document(service.upload(file.filename, data))


@router.delete("/documents/{document_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_document(document_id: uuid.UUID, service: Documents) -> Response:
    service.delete(document_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/tokens", response_model=list[TokenOut], summary="Active MCP tokens")
def tokens(service: Tokens) -> list[TokenOut]:
    return [TokenOut.model_validate(t) for t in service.active()]


@router.post(
    "/tokens",
    response_model=TokenCreated,
    status_code=status.HTTP_201_CREATED,
    summary="Create an MCP token (shown once)",
)
def create_token(body: TokenRequest, service: Tokens, response: Response) -> TokenCreated:
    row, raw = service.create(body.name, body.days)
    response.headers["Cache-Control"] = "no-store"
    return TokenCreated(**TokenOut.model_validate(row).model_dump(), token=raw)


@router.delete("/tokens/{token_id}", status_code=status.HTTP_204_NO_CONTENT)
def revoke_token(token_id: uuid.UUID, service: Tokens) -> Response:
    service.revoke(token_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
