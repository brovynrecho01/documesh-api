"""Shared pytest fixtures and in-memory repositories for deterministic async API tests."""

from collections.abc import AsyncGenerator
from datetime import datetime, timezone
from decimal import Decimal
import math
import uuid

from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
import pytest

from app.api.deps import (
    get_document_repository,
    get_tenant_repository,
    get_usage_repository,
)
from app.core.config import Settings, get_settings
from app.main import create_app
from app.models.document import Document, DocumentChunk
from app.models.tenant import Tenant
from app.models.usage import UsageLog
from app.repositories.document_repo import ChunkCreateData, RetrievedChunk
from app.repositories.usage_repo import EndpointUsageMetrics, TenantUsageAggregation


def _cosine_similarity(vec_a: list[float], vec_b: list[float]) -> float:
    """Compute true cosine similarity between two equal-length float vectors."""
    if not vec_a or len(vec_a) != len(vec_b):
        return 0.0
    dot = sum(a * b for a, b in zip(vec_a, vec_b, strict=True))
    norm_a = math.sqrt(sum(a * a for a in vec_a))
    norm_b = math.sqrt(sum(b * b for b in vec_b))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return max(0.0, min(1.0, dot / (norm_a * norm_b)))


class InMemoryTenantRepository:
    """In-memory implementation of TenantRepoProtocol for isolated tests."""

    def __init__(self) -> None:
        self.tenants: dict[uuid.UUID, Tenant] = {}

    async def create(self, *, name: str, api_key_hash: str) -> Tenant:
        """Create and store a tenant record in memory."""
        tenant = Tenant(
            id=uuid.uuid4(),
            name=name,
            api_key_hash=api_key_hash,
            is_active=True,
            created_at=datetime.now(timezone.utc),
        )
        self.tenants[tenant.id] = tenant
        return tenant

    async def get_by_api_key_hash(self, api_key_hash: str) -> Tenant | None:
        """Find a tenant by its stored SHA-256 key hash."""
        for tenant in self.tenants.values():
            if tenant.api_key_hash == api_key_hash:
                return tenant
        return None


class InMemoryDocumentRepository:
    """In-memory DocumentRepository with strict tenant filtering and real cosine ranking."""

    def __init__(self) -> None:
        self.documents: dict[uuid.UUID, Document] = {}
        self.chunks: dict[uuid.UUID, list[DocumentChunk]] = {}

    async def create_with_chunks(
        self,
        *,
        tenant_id: uuid.UUID,
        filename: str,
        content_type: str,
        chunks: list[ChunkCreateData],
    ) -> Document:
        """Store a document and its embedded chunks scoped to tenant_id."""
        now = datetime.now(timezone.utc)
        document = Document(
            id=uuid.uuid4(),
            tenant_id=tenant_id,
            filename=filename,
            content_type=content_type,
            chunk_count=len(chunks),
            status="indexed",
            created_at=now,
        )
        chunk_records = [
            DocumentChunk(
                id=uuid.uuid4(),
                document_id=document.id,
                tenant_id=tenant_id,
                chunk_index=item.chunk_index,
                content=item.content,
                embedding=item.embedding,
                chunk_metadata=item.metadata,
                created_at=now,
            )
            for item in chunks
        ]
        self.documents[document.id] = document
        self.chunks[document.id] = chunk_records
        return document

    async def list_by_tenant(self, tenant_id: uuid.UUID) -> list[Document]:
        """Return only documents matching tenant_id ordered newest-first."""
        owned = [doc for doc in self.documents.values() if doc.tenant_id == tenant_id]
        owned.sort(key=lambda doc: doc.created_at, reverse=True)
        return owned

    async def delete_for_tenant(
        self,
        *,
        document_id: uuid.UUID,
        tenant_id: uuid.UUID,
    ) -> bool:
        """Delete a document and cascade-delete chunks only if owned by tenant_id."""
        document = self.documents.get(document_id)
        if document is None or document.tenant_id != tenant_id:
            return False
        del self.documents[document_id]
        self.chunks.pop(document_id, None)
        return True

    async def search_similar_chunks(
        self,
        *,
        tenant_id: uuid.UUID,
        query_embedding: list[float],
        top_k: int = 5,
    ) -> list[RetrievedChunk]:
        """Rank chunks strictly owned by tenant_id using cosine similarity."""
        scored: list[RetrievedChunk] = []
        for doc_id, chunk_list in self.chunks.items():
            document = self.documents.get(doc_id)
            if document is None or document.tenant_id != tenant_id:
                continue
            for chunk in chunk_list:
                if chunk.tenant_id != tenant_id:
                    continue
                similarity = _cosine_similarity(query_embedding, list(chunk.embedding))
                scored.append(
                    RetrievedChunk(
                        chunk_id=chunk.id,
                        document_id=chunk.document_id,
                        filename=document.filename,
                        chunk_index=chunk.chunk_index,
                        content=chunk.content,
                        similarity_score=round(similarity, 4),
                    )
                )

        scored.sort(key=lambda item: item.similarity_score, reverse=True)
        return scored[:top_k]


class InMemoryUsageRepository:
    """In-memory UsageRepository supporting per-tenant metering and aggregation."""

    def __init__(self) -> None:
        self.logs: list[UsageLog] = []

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
        """Store a usage metering log entry in memory."""
        log_entry = UsageLog(
            id=uuid.uuid4(),
            tenant_id=tenant_id,
            endpoint=endpoint,
            model_name=model_name,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            estimated_cost_usd=estimated_cost_usd,
            latency_ms=latency_ms,
            created_at=datetime.now(timezone.utc),
        )
        self.logs.append(log_entry)
        return log_entry

    async def summarize_by_tenant(self, tenant_id: uuid.UUID) -> TenantUsageAggregation:
        """Aggregate usage totals and endpoint breakdown strictly for tenant_id."""
        grouped: dict[str, dict[str, int | Decimal]] = {}
        for entry in self.logs:
            if entry.tenant_id != tenant_id:
                continue
            bucket = grouped.setdefault(
                entry.endpoint,
                {
                    "requests": 0,
                    "input_tokens": 0,
                    "output_tokens": 0,
                    "estimated_cost_usd": Decimal("0.000000"),
                },
            )
            bucket["requests"] = int(bucket["requests"]) + 1
            bucket["input_tokens"] = int(bucket["input_tokens"]) + entry.input_tokens
            bucket["output_tokens"] = int(bucket["output_tokens"]) + entry.output_tokens
            bucket["estimated_cost_usd"] = (
                Decimal(str(bucket["estimated_cost_usd"])) + entry.estimated_cost_usd
            )

        by_endpoint: list[EndpointUsageMetrics] = []
        total_requests = 0
        total_input_tokens = 0
        total_output_tokens = 0
        total_cost = Decimal("0.000000")

        for endpoint in sorted(grouped.keys()):
            bucket = grouped[endpoint]
            req_count = int(bucket["requests"])
            in_tok = int(bucket["input_tokens"])
            out_tok = int(bucket["output_tokens"])
            cost = Decimal(str(bucket["estimated_cost_usd"]))

            total_requests += req_count
            total_input_tokens += in_tok
            total_output_tokens += out_tok
            total_cost += cost

            by_endpoint.append(
                EndpointUsageMetrics(
                    endpoint=endpoint,
                    requests=req_count,
                    input_tokens=in_tok,
                    output_tokens=out_tok,
                    estimated_cost_usd=cost,
                )
            )

        return TenantUsageAggregation(
            tenant_id=tenant_id,
            total_requests=total_requests,
            total_input_tokens=total_input_tokens,
            total_output_tokens=total_output_tokens,
            total_estimated_cost_usd=total_cost,
            by_endpoint=by_endpoint,
        )


@pytest.fixture()
def test_settings() -> Settings:
    """Provide deterministic test settings without external network calls."""
    return Settings(
        app_env="test",
        llm_provider="mock",
        embedding_dim=768,
        admin_secret="",
        database_url="postgresql+asyncpg://postgres:postgres@localhost:5432/documesh_test",
    )


@pytest.fixture()
def tenant_repo() -> InMemoryTenantRepository:
    """Provide a fresh in-memory tenant repository per test."""
    return InMemoryTenantRepository()


@pytest.fixture()
def document_repo() -> InMemoryDocumentRepository:
    """Provide a fresh in-memory document repository per test."""
    return InMemoryDocumentRepository()


@pytest.fixture()
def usage_repo() -> InMemoryUsageRepository:
    """Provide a fresh in-memory usage repository per test."""
    return InMemoryUsageRepository()


@pytest.fixture()
def test_app(
    test_settings: Settings,
    tenant_repo: InMemoryTenantRepository,
    document_repo: InMemoryDocumentRepository,
    usage_repo: InMemoryUsageRepository,
) -> FastAPI:
    """Create an isolated FastAPI application wired to in-memory repositories."""
    application = create_app(settings=test_settings)
    application.dependency_overrides[get_settings] = lambda: test_settings
    application.dependency_overrides[get_tenant_repository] = lambda: tenant_repo
    application.dependency_overrides[get_document_repository] = lambda: document_repo
    application.dependency_overrides[get_usage_repository] = lambda: usage_repo
    return application


@pytest.fixture()
async def async_client(test_app: FastAPI) -> AsyncGenerator[AsyncClient, None]:
    """Yield an httpx AsyncClient wired directly to the ASGI app."""
    transport = ASGITransport(app=test_app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        yield client
