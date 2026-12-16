"""Repository for tenant-isolated Document, DocumentChunk, and pgvector similarity search."""

from dataclasses import dataclass
from typing import Any
import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.document import Document, DocumentChunk


@dataclass(frozen=True)
class ChunkCreateData:
    """Structured chunk payload passed from service layer to repository."""

    chunk_index: int
    content: str
    embedding: list[float]
    metadata: dict[str, Any]


@dataclass(frozen=True)
class RetrievedChunk:
    """A tenant-scoped chunk returned by vector similarity search."""

    chunk_id: uuid.UUID
    document_id: uuid.UUID
    filename: str
    chunk_index: int
    content: str
    similarity_score: float


class DocumentRepository:
    """Data access operations for documents and chunks with strict tenant isolation."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def create_with_chunks(
        self,
        *,
        tenant_id: uuid.UUID,
        filename: str,
        content_type: str,
        chunks: list[ChunkCreateData],
    ) -> Document:
        """Atomically persist a document and all of its embedded chunks for a tenant."""
        document = Document(
            tenant_id=tenant_id,
            filename=filename,
            content_type=content_type,
            chunk_count=len(chunks),
            status="indexed",
        )
        self._session.add(document)
        await self._session.flush()

        chunk_models = [
            DocumentChunk(
                document_id=document.id,
                tenant_id=tenant_id,
                chunk_index=chunk.chunk_index,
                content=chunk.content,
                embedding=chunk.embedding,
                chunk_metadata=chunk.metadata,
            )
            for chunk in chunks
        ]
        self._session.add_all(chunk_models)
        await self._session.commit()
        await self._session.refresh(document)
        return document

    async def list_by_tenant(self, tenant_id: uuid.UUID) -> list[Document]:
        """Return all documents belonging strictly to the given tenant_id."""
        stmt = (
            select(Document)
            .where(Document.tenant_id == tenant_id)
            .order_by(Document.created_at.desc())
        )
        result = await self._session.execute(stmt)
        return list(result.scalars().all())

    async def get_by_id_for_tenant(
        self,
        *,
        document_id: uuid.UUID,
        tenant_id: uuid.UUID,
    ) -> Document | None:
        """Return a document only when it exists and belongs to the given tenant_id."""
        stmt = select(Document).where(
            Document.id == document_id,
            Document.tenant_id == tenant_id,
        )
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none()

    async def delete_for_tenant(
        self,
        *,
        document_id: uuid.UUID,
        tenant_id: uuid.UUID,
    ) -> bool:
        """Delete a tenant-owned document and cascade-remove its chunks."""
        document = await self.get_by_id_for_tenant(
            document_id=document_id,
            tenant_id=tenant_id,
        )
        if document is None:
            return False

        await self._session.delete(document)
        await self._session.commit()
        return True

    async def search_similar_chunks(
        self,
        *,
        tenant_id: uuid.UUID,
        query_embedding: list[float],
        top_k: int = 5,
    ) -> list[RetrievedChunk]:
        """Search Top-K most similar chunks using pgvector cosine distance (<=>) for tenant_id."""
        distance_expr = DocumentChunk.embedding.cosine_distance(query_embedding)
        stmt = (
            select(
                DocumentChunk.id,
                DocumentChunk.document_id,
                Document.filename,
                DocumentChunk.chunk_index,
                DocumentChunk.content,
                distance_expr.label("cosine_distance"),
            )
            .join(Document, Document.id == DocumentChunk.document_id)
            .where(
                DocumentChunk.tenant_id == tenant_id,
                Document.tenant_id == tenant_id,
            )
            .order_by(distance_expr.asc())
            .limit(top_k)
        )

        result = await self._session.execute(stmt)
        rows = result.all()

        retrieved: list[RetrievedChunk] = []
        for row in rows:
            similarity = max(0.0, min(1.0, 1.0 - float(row.cosine_distance)))
            retrieved.append(
                RetrievedChunk(
                    chunk_id=row.id,
                    document_id=row.document_id,
                    filename=row.filename,
                    chunk_index=int(row.chunk_index),
                    content=row.content,
                    similarity_score=round(similarity, 4),
                )
            )
        return retrieved
