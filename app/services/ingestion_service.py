"""Document ingestion pipeline service: extract -> chunk -> embed -> store -> meter."""

from decimal import Decimal
import time
from typing import Protocol
import uuid

from fastapi import status

from app.core.config import Settings
from app.core.exceptions import AppError
from app.core.pricing import calculate_estimated_cost_usd
from app.models.document import Document
from app.models.usage import UsageLog
from app.repositories.document_repo import ChunkCreateData
from app.services.ai_provider import AIProvider
from app.services.chunker import (
    DEFAULT_CHUNK_OVERLAP,
    DEFAULT_CHUNK_SIZE,
    chunk_text,
    extract_text_from_bytes,
    resolve_extension,
)


class DocumentRepoProtocol(Protocol):
    """Repository contract required by IngestionService for documents."""

    async def create_with_chunks(
        self,
        *,
        tenant_id: uuid.UUID,
        filename: str,
        content_type: str,
        chunks: list[ChunkCreateData],
    ) -> Document:
        """Persist a document and all of its embedded chunks."""

    async def list_by_tenant(self, tenant_id: uuid.UUID) -> list[Document]:
        """List documents strictly belonging to a tenant."""

    async def delete_for_tenant(
        self,
        *,
        document_id: uuid.UUID,
        tenant_id: uuid.UUID,
    ) -> bool:
        """Delete a document if and only if owned by tenant_id."""


class UsageRepoProtocol(Protocol):
    """Repository contract required by IngestionService for usage metering."""

    async def create(
        self,
        *,
        tenant_id: uuid.UUID,
        endpoint: str,
        model_name: str,
        input_tokens: int,
        output_tokens: int,
        estimated_cost_usd: Decimal,
        latency_ms: int = 0,
    ) -> UsageLog:
        """Record a token metering log entry."""


class IngestionService:
    """Orchestrates document extraction, chunking, embedding, storage, and metering."""

    def __init__(
        self,
        *,
        document_repo: DocumentRepoProtocol,
        usage_repo: UsageRepoProtocol,
        ai_provider: AIProvider,
        settings: Settings,
        chunk_size: int = DEFAULT_CHUNK_SIZE,
        chunk_overlap: int = DEFAULT_CHUNK_OVERLAP,
    ) -> None:
        self._document_repo = document_repo
        self._usage_repo = usage_repo
        self._ai_provider = ai_provider
        self._settings = settings
        self._chunk_size = chunk_size
        self._chunk_overlap = chunk_overlap

    async def ingest_file(
        self,
        *,
        tenant_id: uuid.UUID,
        filename: str,
        data: bytes,
        declared_content_type: str | None = None,
    ) -> Document:
        """Extract text from an uploaded file (.pdf, .md, .txt) and index it."""
        text, resolved_content_type = extract_text_from_bytes(
            filename=filename,
            data=data,
            declared_content_type=declared_content_type,
        )
        return await self._index_text(
            tenant_id=tenant_id,
            filename=filename.strip(),
            content=text,
            content_type=resolved_content_type,
        )

    async def ingest_raw_text(
        self,
        *,
        tenant_id: uuid.UUID,
        filename: str,
        content: str,
    ) -> Document:
        """Index a raw text or Markdown payload directly."""
        cleaned_filename = filename.strip()
        if not cleaned_filename:
            raise AppError(
                code="BAD_REQUEST",
                message="Filename must not be empty.",
                status_code=status.HTTP_400_BAD_REQUEST,
            )
        if not content.strip():
            raise AppError(
                code="BAD_REQUEST",
                message="Document content must not be empty.",
                status_code=status.HTTP_400_BAD_REQUEST,
            )

        ext = resolve_extension(cleaned_filename)
        content_type = "text/markdown" if ext == ".md" else "text/plain"
        return await self._index_text(
            tenant_id=tenant_id,
            filename=cleaned_filename,
            content=content,
            content_type=content_type,
        )

    async def list_documents(self, *, tenant_id: uuid.UUID) -> list[Document]:
        """Return all documents strictly owned by the authenticated tenant."""
        return await self._document_repo.list_by_tenant(tenant_id)

    async def delete_document(
        self,
        *,
        tenant_id: uuid.UUID,
        document_id: uuid.UUID,
    ) -> None:
        """Delete a tenant-owned document or raise 404 when absent or unauthorized."""
        deleted = await self._document_repo.delete_for_tenant(
            document_id=document_id,
            tenant_id=tenant_id,
        )
        if not deleted:
            raise AppError(
                code="NOT_FOUND",
                message="Document not found.",
                status_code=status.HTTP_404_NOT_FOUND,
            )

    def _estimate_embedding_cost(self, input_tokens: int) -> Decimal:
        """Compute estimated USD cost for embedding tokens using centralized pricing."""
        return calculate_estimated_cost_usd(
            model_name=self._ai_provider.embedding_model_name,
            input_tokens=input_tokens,
            output_tokens=0,
        )

    async def _index_text(
        self,
        *,
        tenant_id: uuid.UUID,
        filename: str,
        content: str,
        content_type: str,
    ) -> Document:
        """Chunk text, generate 768-dim embeddings, persist document, and meter usage."""
        chunks = chunk_text(
            content,
            chunk_size=self._chunk_size,
            chunk_overlap=self._chunk_overlap,
        )
        if not chunks:
            raise AppError(
                code="BAD_REQUEST",
                message="Document contains no indexable text after chunking.",
                status_code=status.HTTP_400_BAD_REQUEST,
            )

        started_at = time.perf_counter()
        vectors, input_tokens = await self._ai_provider.embed_texts(
            [chunk.content for chunk in chunks]
        )
        latency_ms = int((time.perf_counter() - started_at) * 1000)

        if len(vectors) != len(chunks):
            raise AppError(
                code="LLM_PROVIDER_ERROR",
                message="Embedding vector count does not match chunk count.",
                status_code=status.HTTP_502_BAD_GATEWAY,
            )

        expected_dim = self._settings.embedding_dim
        chunk_records: list[ChunkCreateData] = []
        for chunk, vector in zip(chunks, vectors, strict=True):
            if len(vector) != expected_dim:
                raise AppError(
                    code="LLM_PROVIDER_ERROR",
                    message=(
                        f"Embedding vector dimension mismatch: expected {expected_dim}, "
                        f"got {len(vector)}."
                    ),
                    status_code=status.HTTP_502_BAD_GATEWAY,
                )
            chunk_records.append(
                ChunkCreateData(
                    chunk_index=chunk.chunk_index,
                    content=chunk.content,
                    embedding=vector,
                    metadata={
                        "filename": filename,
                        "char_start": chunk.char_start,
                        "char_end": chunk.char_end,
                    },
                )
            )

        document = await self._document_repo.create_with_chunks(
            tenant_id=tenant_id,
            filename=filename,
            content_type=content_type,
            chunks=chunk_records,
        )

        await self._usage_repo.create(
            tenant_id=tenant_id,
            endpoint="/v1/documents/ingest",
            model_name=self._ai_provider.embedding_model_name,
            input_tokens=input_tokens,
            output_tokens=0,
            estimated_cost_usd=self._estimate_embedding_cost(input_tokens),
            latency_ms=latency_ms,
        )

        return document
