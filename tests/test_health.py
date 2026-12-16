"""Unit tests for health endpoint, error contract, DB pooling, and schema metadata."""

from httpx import AsyncClient
import pytest
from sqlalchemy.pool import NullPool

from app.core.config import Settings
from app.db.session import build_async_engine
from app.models import Base, DocumentChunk


@pytest.mark.asyncio
async def test_health_endpoint_returns_ok_contract(async_client: AsyncClient) -> None:
    """GET /health must return HTTP 200 with the expected status payload."""
    response = await async_client.get("/health")

    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "ok"
    assert payload["service"] == "documesh-api"
    assert payload["version"] == "1.0.0"
    assert payload["env"] == "test"
    assert payload["llm_provider"] == "mock"


@pytest.mark.asyncio
async def test_unknown_route_returns_standardized_error_json(
    async_client: AsyncClient,
) -> None:
    """Global exception handler must format 404 responses with the standard error envelope."""
    response = await async_client.get("/nonexistent-route")

    assert response.status_code == 404
    payload = response.json()
    assert "error" in payload
    assert payload["error"]["code"] == "NOT_FOUND"
    assert isinstance(payload["error"]["message"], str)
    assert len(payload["error"]["message"]) > 0


@pytest.mark.asyncio
async def test_production_engine_uses_null_pool() -> None:
    """Production settings must configure SQLAlchemy with NullPool for Vercel Serverless."""
    prod_settings = Settings(
        app_env="production",
        database_url="postgresql://user:pass@ep-demo.us-east-2.aws.neon.tech/neondb?sslmode=require",
    )
    prod_engine = build_async_engine(prod_settings)
    try:
        assert isinstance(prod_engine.sync_engine.pool, NullPool)
        assert prod_settings.async_database_url.startswith("postgresql+asyncpg://")
        assert "sslmode" not in prod_settings.async_database_url
        assert prod_settings.get_asyncpg_connect_args() == {"ssl": "require"}
    finally:
        await prod_engine.dispose()


@pytest.mark.asyncio
async def test_development_engine_uses_standard_pool() -> None:
    """Development settings must use standard connection pooling rather than NullPool."""
    dev_settings = Settings(
        app_env="development",
        database_url="postgresql+asyncpg://postgres:postgres@localhost:5432/documesh",
    )
    dev_engine = build_async_engine(dev_settings)
    try:
        assert not isinstance(dev_engine.sync_engine.pool, NullPool)
    finally:
        await dev_engine.dispose()


def test_sqlalchemy_models_and_pgvector_dimension() -> None:
    """All core tables must be registered in metadata with 768-dim pgvector embedding."""
    table_names = set(Base.metadata.tables.keys())
    assert {"tenants", "documents", "document_chunks", "usage_logs"}.issubset(table_names)

    embedding_col = DocumentChunk.__table__.c.embedding
    assert embedding_col.type.dim == 768
