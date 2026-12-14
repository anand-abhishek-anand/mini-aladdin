"""Read one PDF in a process of its own:  python -m app.ai.rag.pdf_worker <max_pages>

A PDF is a small program written by a stranger. A crafted one can make the reader run for hours or
fill the memory, and a thread cannot be stopped from outside. A process can: `read_pdf` in text.py
ends it after a time limit. It also gets no secrets, because its environment is empty.

Standard input: the file. Standard output: JSON, {"pages": n, "texts": [...]} or {"error": "..."}.
"""

from __future__ import annotations

import io
import json
import sys

from pypdf import PdfReader
from pypdf.errors import PyPdfError

MAX_MEMORY = 768 * 1024 * 1024
MAX_TEXT = 3_000_000  # characters: about 1,000 full pages


def extract(data: bytes, max_pages: int) -> dict[str, object]:
    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            return {"error": "The PDF is password-protected"}
        count = len(reader.pages)
        if count > max_pages:
            return {"error": f"The PDF has {count} pages; the limit is {max_pages}"}
        texts, size = [], 0
        for page in reader.pages:
            texts.append(page.extract_text().replace("\x00", ""))
            size += len(texts[-1])
            if size > MAX_TEXT:
                return {"error": "The PDF contains too much text"}
    except (PyPdfError, ValueError, KeyError, TypeError, AttributeError, IndexError):
        return {"error": "The PDF is damaged and could not be read"}
    except (RecursionError, OverflowError, MemoryError):
        return {"error": "The PDF is too complicated to read"}
    return {"pages": count, "texts": texts}


def main() -> None:
    if sys.platform != "win32":
        import resource

        resource.setrlimit(resource.RLIMIT_AS, (MAX_MEMORY, MAX_MEMORY))
    result = extract(sys.stdin.buffer.read(), int(sys.argv[1]))
    sys.stdout.buffer.write(json.dumps(result).encode())


if __name__ == "__main__":
    main()
