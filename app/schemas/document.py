"""Pydantic schemas for document ingestion, listing, and deletion."""

from datetime import datetime
import uuid

from pydantic import BaseModel, Field, field_validator


class DocumentIngestTextRequest(BaseModel):
    """Raw text or Markdown ingestion payload."""

    filename: str = Field(
        ...,
        min_length=1,
        max_length=255,
        examples=["sop_refund_2026.md"],
    )
    content: str = Field(
        ...,
        min_length=1,
        examples=["Kebijakan pengembalian dana berlaku maksimal 14 hari kerja."],
    )

    @field_validator("filename")
    @classmethod
    def validate_filename(cls, value: str) -> str:
        """Normalize filename and reject blank values."""
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Filename must not be blank.")
        return cleaned

    @field_validator("content")
    @classmethod
    def validate_content(cls, value: str) -> str:
        """Reject empty or whitespace-only text content."""
        if not value.strip():
            raise ValueError("Document content must not be empty.")
        return value


class DocumentIngestResponse(BaseModel):
    """Response returned after chunking, embedding, and storing a document."""

    document_id: uuid.UUID
    filename: str
    content_type: str
    chunk_count: int
    status: str = Field(default="indexed")


class DocumentSummary(BaseModel):
    """Summary metadata for a single document owned by a tenant."""

    document_id: uuid.UUID
    filename: str
    content_type: str
    chunk_count: int
    status: str
    created_at: datetime


class DocumentListResponse(BaseModel):
    """Paginated/full list of documents scoped to the authenticated tenant."""

    documents: list[DocumentSummary]
    total: int


class DocumentDeleteResponse(BaseModel):
    """Confirmation payload returned after deleting a tenant-owned document."""

    document_id: uuid.UUID
    deleted: bool = Field(default=True)
