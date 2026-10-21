"""Extract plain text from uploaded specification/documentation files.

The hierarchy graph only ever consumes text (it reads messages, not bytes),
so every supported upload is reduced to a text block and handed to the
supervisor like any other chat turn. Binary parsers are imported lazily so
the base install doesn't need them until a PDF/DOCX actually shows up.
"""

from __future__ import annotations

import io

TEXT_EXTENSIONS = {".txt", ".md", ".markdown", ".json", ".yaml", ".yml", ".csv", ".log"}
BINARY_EXTENSIONS = {".pdf", ".docx"}
SUPPORTED_EXTENSIONS = TEXT_EXTENSIONS | BINARY_EXTENSIONS
MAX_CHARS_PER_FILE = 60_000


def extract_text(filename: str, data: bytes) -> str:
    """Return the file's text content, truncated to MAX_CHARS_PER_FILE."""
    ext = _ext(filename)
    if ext in TEXT_EXTENSIONS:
        text = data.decode("utf-8", errors="replace")
    elif ext == ".pdf":
        text = _from_pdf(data)
    elif ext == ".docx":
        text = _from_docx(data)
    else:
        raise ValueError(
            f"unsupported file type '{ext or filename}' "
            f"(supported: {', '.join(sorted(SUPPORTED_EXTENSIONS))})"
        )
    text = text.strip()
    if len(text) > MAX_CHARS_PER_FILE:
        text = text[:MAX_CHARS_PER_FILE] + "\n[...truncated...]"
    return text


def _ext(filename: str) -> str:
    return f".{filename.rsplit('.', 1)[-1].lower()}" if "." in filename else ""


def _from_pdf(data: bytes) -> str:
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(data))
    return "\n\n".join(page.extract_text() or "" for page in reader.pages)


def _from_docx(data: bytes) -> str:
    from docx import Document

    doc = Document(io.BytesIO(data))
    return "\n".join(p.text for p in doc.paragraphs if p.text)
