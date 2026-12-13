"""From a file to searchable passages (pure: bytes in, passages out).

A passage ("chunk") is the unit that is searched, sent to the model and cited. Too long, and one
good sentence is buried in noise; too short, and it loses its meaning. About 1,200 characters (a
few paragraphs) is the compromise, cut at headings and paragraph ends, never mid-sentence unless a
single paragraph is longer than that.
"""

from __future__ import annotations

import io
import re
from dataclasses import dataclass

from pypdf import PdfReader
from pypdf.errors import PyPdfError

MAX_CHARS = 1_200
MEDIA_TYPES = {".pdf": "application/pdf", ".md": "text/markdown", ".txt": "text/plain"}


class UnreadableDocumentError(ValueError):
    """The file cannot be turned into text. The message says why."""


@dataclass(frozen=True)
class Passage:
    text: str
    heading: str = ""
    page: int | None = None


@dataclass(frozen=True)
class Extracted:
    title: str | None
    pages: int | None
    passages: list[Passage]


def extract(data: bytes, extension: str, *, max_pages: int) -> Extracted:
    """The type is decided by the extension *and* checked against the content."""
    if extension == ".pdf":
        return _pdf(data, max_pages)
    if b"\x00" in data:
        raise UnreadableDocumentError("This is not a text file")
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise UnreadableDocumentError("The text must be saved as UTF-8") from exc
    if extension == ".md":
        title, passages = split_markdown(text)
    else:
        title, passages = None, [Passage(t) for t in _pack(_paragraphs(text))]
    if not passages:
        raise UnreadableDocumentError("The file contains no text")
    return Extracted(title, None, passages)


def _pdf(data: bytes, max_pages: int) -> Extracted:
    if not data.startswith(b"%PDF-"):
        raise UnreadableDocumentError("This is not a PDF file")
    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            raise UnreadableDocumentError("The PDF is password-protected")
        count = len(reader.pages)
        if count > max_pages:
            raise UnreadableDocumentError(f"The PDF has {count} pages; the limit is {max_pages}")
        passages = [
            Passage(chunk, page=number)
            for number, page in enumerate(reader.pages, start=1)
            for chunk in _pack(_paragraphs(page.extract_text().replace("\x00", "")))
        ]
    except UnreadableDocumentError:
        raise
    except (PyPdfError, ValueError, KeyError, TypeError, RecursionError, OverflowError) as exc:
        raise UnreadableDocumentError("The PDF is damaged and could not be read") from exc
    if sum(len(p.text) for p in passages) < 20:
        raise UnreadableDocumentError(
            "No text found: this looks like a scanned PDF (pictures of pages)"
        )
    return Extracted(None, count, passages)


def split_markdown(text: str) -> tuple[str | None, list[Passage]]:
    """One or more passages per heading. Returns (first level-1 heading, passages)."""
    title: str | None = None
    heading = ""
    sections: list[tuple[str, list[str]]] = [("", [])]
    in_code = False
    for line in text.splitlines():
        if line.lstrip().startswith("```"):
            in_code = not in_code
        match = None if in_code else re.match(r"^(#{1,4})\s+(.+?)\s*#*$", line)
        if match:
            heading = match.group(2)[:300]
            if title is None and len(match.group(1)) == 1:
                title = heading
            sections.append((heading, []))
        else:
            sections[-1][1].append(line)
    passages = [
        Passage(chunk, heading)
        for heading, lines in sections
        for chunk in _pack(_paragraphs("\n".join(lines)))
        if chunk.strip("- \n")
    ]
    return title, passages


def _paragraphs(text: str) -> list[str]:
    return [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]


def _pack(paragraphs: list[str]) -> list[str]:
    """Join short paragraphs up to MAX_CHARS; cut longer ones at sentence or line ends."""
    pieces: list[str] = []
    for paragraph in paragraphs:
        while len(paragraph) > MAX_CHARS:
            window = paragraph[:MAX_CHARS]
            cut = max(window.rfind(". ") + 1, window.rfind("\n"))
            if cut < MAX_CHARS // 2:
                cut = window.rfind(" ")
            if cut <= 0:
                cut = MAX_CHARS
            pieces.append(paragraph[:cut].strip())
            paragraph = paragraph[cut:].strip()
        pieces.append(paragraph)
    chunks: list[str] = []
    for piece in pieces:
        if chunks and len(chunks[-1]) + len(piece) + 2 <= MAX_CHARS:
            chunks[-1] += "\n\n" + piece
        elif piece:
            chunks.append(piece)
    return chunks
