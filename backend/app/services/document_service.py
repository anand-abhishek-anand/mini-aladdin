"""Upload, list, delete and search documents; load the project's teaching notes."""

from __future__ import annotations

import hashlib
import logging
import uuid
from pathlib import Path, PurePosixPath

from sqlalchemy.orm import Session

from app.ai.rag import text as rag
from app.core.config import Settings
from app.core.errors import ConflictError, DomainValidationError, NotFoundError
from app.core.logging import request_id_ctx
from app.models import AuditLog, Document, DocumentChunk, User
from app.repositories import document_repository as repo

logger = logging.getLogger(__name__)


class DocumentService:
    def __init__(self, session: Session, settings: Settings, user: User) -> None:
        self.session = session
        self.settings = settings
        self.user = user

    def documents(self) -> list[Document]:
        return repo.documents(self.session, self.user.id)

    def upload(self, filename: str, data: bytes) -> Document:
        # The name is only a label: the file itself is never written to disk.
        name = PurePosixPath(filename.replace("\\", "/")).name.strip()[:255]
        extension = PurePosixPath(name).suffix.lower()
        if extension not in rag.MEDIA_TYPES:
            raise DomainValidationError(
                "Upload a PDF, a text file (.txt) or Markdown (.md)", code="UNSUPPORTED_FILE"
            )
        if len(data) > self.settings.upload_max_bytes:
            limit = self.settings.upload_max_bytes / 1e6
            raise DomainValidationError(
                f"The file is larger than {limit:g} MB", code="FILE_TOO_LARGE"
            )
        if repo.count_owned(self.session, self.user.id) >= self.settings.upload_max_documents:
            raise DomainValidationError(
                f"You can keep {self.settings.upload_max_documents} documents. Delete one first.",
                code="TOO_MANY_DOCUMENTS",
            )
        digest = hashlib.sha256(data).hexdigest()
        existing = repo.by_hash(self.session, self.user.id, digest)
        if existing is not None:
            raise ConflictError(f"Already uploaded as {existing.filename}", code="DUPLICATE_FILE")
        try:
            document = _store(
                self.session,
                self.user.id,
                name,
                data,
                max_pages=self.settings.upload_max_pages,
                timeout=self.settings.upload_read_seconds,
            )
        except rag.UnreadableDocumentError as exc:
            raise DomainValidationError(f"{exc}.", code="UNREADABLE_FILE") from exc
        self._audit("document.upload", document)
        self.session.commit()
        return document

    def delete(self, document_id: uuid.UUID) -> None:
        document = repo.owned(self.session, self.user.id, document_id)
        if document is None:  # including shared notes and other users' files
            raise NotFoundError("Document not found", code="DOCUMENT_NOT_FOUND")
        self._audit("document.delete", document)
        self.session.delete(document)
        self.session.commit()

    def search(self, query: str, limit: int = 5) -> list[repo.Hit]:
        return repo.search(self.session, self.user.id, query, limit)

    def _audit(self, action: str, document: Document) -> None:
        self.session.add(
            AuditLog(
                user_id=self.user.id,
                action=action,
                entity_type="document",
                entity_id=str(document.id),
                details={"filename": document.filename, "size_bytes": document.size_bytes},
                request_id=request_id_ctx.get(),
            )
        )


def _store(
    session: Session,
    owner_id: uuid.UUID | None,
    filename: str,
    data: bytes,
    *,
    max_pages: int,
    timeout: float = 30,
) -> Document:
    extension = PurePosixPath(filename).suffix.lower()
    extracted = rag.extract(data, extension, max_pages=max_pages, timeout=timeout)
    document = Document(
        id=uuid.uuid4(),
        owner_id=owner_id,
        title=(extracted.title or PurePosixPath(filename).stem)[:200],
        filename=filename,
        media_type=rag.MEDIA_TYPES[extension],
        sha256=hashlib.sha256(data).hexdigest(),
        size_bytes=len(data),
        pages=extracted.pages,
        chunk_count=len(extracted.passages),
    )
    session.add(document)
    session.flush()
    session.add_all(
        DocumentChunk(
            document_id=document.id, position=i, page=p.page, heading=p.heading, text=p.text
        )
        for i, p in enumerate(extracted.passages)
    )
    session.flush()
    return document


def load_teaching_notes(session: Session, folder: Path) -> dict[str, int]:
    """Make the shared notes match the folder (idempotent: unchanged files are left alone)."""
    files = {p.name: p.read_bytes() for p in sorted(folder.glob("*.md"))}
    if not files:
        logger.warning("no teaching notes in %s; the assistant will have none to cite", folder)
        return {"added": 0, "removed": 0, "unchanged": 0}
    wanted = {hashlib.sha256(data).hexdigest(): name for name, data in files.items()}
    stored = repo.shared_notes(session)
    stale = [d for d in stored if d.sha256 not in wanted]
    for document in stale:
        session.delete(document)
    session.flush()
    have = {d.sha256 for d in stored} - {d.sha256 for d in stale}
    new = [name for digest, name in wanted.items() if digest not in have]
    for name in new:
        _store(session, None, name, files[name], max_pages=1)
    session.commit()
    return {"added": len(new), "removed": len(stale), "unchanged": len(have)}
