"""Document text extraction (.pdf, .md, .txt) and character-based chunking."""

from dataclasses import dataclass
import io
from pathlib import Path

from fastapi import status
from pypdf import PdfReader

from app.core.exceptions import AppError

ALLOWED_EXTENSIONS: frozenset[str] = frozenset({".pdf", ".md", ".txt"})
MAX_UPLOAD_SIZE_BYTES: int = 2 * 1024 * 1024
DEFAULT_CHUNK_SIZE: int = 500
DEFAULT_CHUNK_OVERLAP: int = 50

_EXTENSION_CONTENT_TYPES: dict[str, str] = {
    ".pdf": "application/pdf",
    ".md": "text/markdown",
    ".txt": "text/plain",
}


@dataclass(frozen=True)
class TextChunk:
    """A single ordered text slice produced by the document chunker."""

    chunk_index: int
    content: str
    char_start: int
    char_end: int


def resolve_extension(filename: str) -> str:
    """Return the normalized lowercase file extension for a filename."""
    return Path(filename.strip()).suffix.lower()


def extract_text_from_bytes(
    filename: str,
    data: bytes,
    declared_content_type: str | None = None,
) -> tuple[str, str]:
    """Extract clean UTF-8 text from .pdf, .md, or .txt byte payloads."""
    cleaned_name = filename.strip()
    if not cleaned_name:
        raise AppError(
            code="BAD_REQUEST",
            message="Filename is required for document ingestion.",
            status_code=status.HTTP_400_BAD_REQUEST,
        )

    extension = resolve_extension(cleaned_name)
    if extension not in ALLOWED_EXTENSIONS:
        supported = ", ".join(sorted(ALLOWED_EXTENSIONS))
        raise AppError(
            code="BAD_REQUEST",
            message=f"Unsupported file format '{extension or 'unknown'}'. Supported formats: {supported}.",
            status_code=status.HTTP_400_BAD_REQUEST,
        )

    if not data:
        raise AppError(
            code="BAD_REQUEST",
            message="Uploaded file is empty.",
            status_code=status.HTTP_400_BAD_REQUEST,
        )

    if len(data) > MAX_UPLOAD_SIZE_BYTES:
        raise AppError(
            code="BAD_REQUEST",
            message="Uploaded file exceeds the maximum allowed size of 2MB.",
            status_code=status.HTTP_400_BAD_REQUEST,
        )

    content_type = declared_content_type or _EXTENSION_CONTENT_TYPES[extension]
    if extension == ".pdf":
        extracted_text = _extract_pdf_text(data)
    else:
        extracted_text = _extract_plain_text(data)

    if not extracted_text.strip():
        raise AppError(
            code="BAD_REQUEST",
            message="No extractable text content was found in the uploaded file.",
            status_code=status.HTTP_400_BAD_REQUEST,
        )

    return extracted_text, content_type


def _extract_pdf_text(data: bytes) -> str:
    """Extract text across all pages of a text-based PDF document using pypdf."""
    try:
        reader = PdfReader(io.BytesIO(data))
        pages: list[str] = []
        for page in reader.pages:
            page_text = (page.extract_text() or "").strip()
            if page_text:
                pages.append(page_text)
        return "\n\n".join(pages)
    except Exception as exc:
        raise AppError(
            code="BAD_REQUEST",
            message=f"Failed to extract text from PDF file: {exc}",
            status_code=status.HTTP_400_BAD_REQUEST,
        ) from exc


def _extract_plain_text(data: bytes) -> str:
    """Decode UTF-8 text or Markdown bytes cleanly."""
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise AppError(
            code="BAD_REQUEST",
            message="Text/Markdown file must be valid UTF-8 encoded text.",
            status_code=status.HTTP_400_BAD_REQUEST,
        ) from exc


def chunk_text(
    text: str,
    chunk_size: int = DEFAULT_CHUNK_SIZE,
    chunk_overlap: int = DEFAULT_CHUNK_OVERLAP,
) -> list[TextChunk]:
    """Split text into ordered, non-empty character chunks with configurable overlap."""
    if chunk_size <= 0:
        raise ValueError("chunk_size must be greater than 0.")
    if chunk_overlap < 0 or chunk_overlap >= chunk_size:
        raise ValueError("chunk_overlap must be >= 0 and strictly less than chunk_size.")

    normalized = text.replace("\r\n", "\n").replace("\r", "\n").strip()
    if not normalized:
        return []

    total_length = len(normalized)
    if total_length <= chunk_size:
        return [
            TextChunk(
                chunk_index=0,
                content=normalized,
                char_start=0,
                char_end=total_length,
            )
        ]

    chunks: list[TextChunk] = []
    start = 0
    chunk_index = 0
    min_boundary_offset = int(chunk_size * 0.7)

    while start < total_length:
        raw_end = min(start + chunk_size, total_length)
        end = raw_end

        if raw_end < total_length:
            window = normalized[start:raw_end]
            for separator in ("\n\n", "\n", ". ", " "):
                boundary = window.rfind(separator)
                if boundary >= min_boundary_offset:
                    end = start + boundary + len(separator)
                    break

        slice_text = normalized[start:end].strip()
        if slice_text:
            chunks.append(
                TextChunk(
                    chunk_index=chunk_index,
                    content=slice_text,
                    char_start=start,
                    char_end=end,
                )
            )
            chunk_index += 1

        if end >= total_length:
            break

        next_start = max(end - chunk_overlap, start + 1)
        while next_start < total_length and normalized[next_start].isspace():
            next_start += 1
        start = next_start

    return chunks
