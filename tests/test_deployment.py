"""Automated tests for root landing demo, observability headers, and Vercel ASGI entrypoint."""

import json
from pathlib import Path
import re
import uuid

from httpx import ASGITransport, AsyncClient
import pytest

from api.index import app as vercel_app
from app.core.config import Settings
from app.main import app as main_app, create_app
from scripts.migrate import mask_database_url

PROJECT_ROOT: Path = Path(__file__).resolve().parent.parent


@pytest.mark.asyncio
async def test_root_landing_endpoint_returns_demo_metadata(
    async_client: AsyncClient,
) -> None:
    """GET / must return HTTP 200 with docs_url='/docs' and architecture metadata."""
    response = await async_client.get("/")

    assert response.status_code == 200
    payload = response.json()
    assert payload["name"] == "DocuMesh API"
    assert payload["version"] == "1.0.0"
    assert payload["status"] == "ok"
    assert payload["docs_url"] == "/docs"
    assert payload["redoc_url"] == "/redoc"
    assert payload["health_url"] == "/health"
    assert payload["architecture"] == "Multi-Agent RAG (Retriever -> Analyst -> Verifier)"


@pytest.mark.asyncio
async def test_observability_headers_present_and_echo_client_request_id(
    async_client: AsyncClient,
) -> None:
    """Every HTTP response must include X-Request-ID and X-Process-Time-Ms (2 decimals)."""
    auto_resp = await async_client.get("/health")
    assert auto_resp.status_code == 200
    generated_id = auto_resp.headers.get("x-request-id")
    process_time = auto_resp.headers.get("x-process-time-ms")

    assert generated_id is not None
    uuid.UUID(generated_id)
    assert process_time is not None
    assert re.fullmatch(r"\d+\.\d{2}", process_time) is not None
    assert float(process_time) >= 0.0

    custom_id = "demo-trace-req-2026"
    echo_resp = await async_client.get("/", headers={"X-Request-ID": custom_id})
    assert echo_resp.status_code == 200
    assert echo_resp.headers.get("x-request-id") == custom_id
    assert re.fullmatch(r"\d+\.\d{2}", echo_resp.headers["x-process-time-ms"]) is not None

    error_resp = await async_client.get("/unknown-demo-path")
    assert error_resp.status_code == 404
    assert "x-request-id" in error_resp.headers
    assert "x-process-time-ms" in error_resp.headers


@pytest.mark.asyncio
async def test_swagger_docs_remain_enabled_in_production_mode() -> None:
    """Swagger UI (/docs) and OpenAPI schema must stay active when APP_ENV=production."""
    prod_settings = Settings(app_env="production", llm_provider="mock")
    prod_app = create_app(settings=prod_settings)

    transport = ASGITransport(app=prod_app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        docs_resp = await client.get("/docs")
        assert docs_resp.status_code == 200
        assert "swagger" in docs_resp.text.lower()

        redoc_resp = await client.get("/redoc")
        assert redoc_resp.status_code == 200

        root_resp = await client.get("/")
        assert root_resp.status_code == 200
        assert root_resp.json()["docs_url"] == "/docs"


def test_vercel_entrypoint_exports_app_with_all_v1_routes() -> None:
    """api.index must export app.main.app with all /v1/* endpoints registered."""
    assert vercel_app is main_app
    assert vercel_app.title == "DocuMesh API"

    openapi_paths = set(vercel_app.openapi()["paths"].keys())
    expected_paths = {
        "/",
        "/health",
        "/v1/tenants",
        "/v1/documents/ingest",
        "/v1/documents",
        "/v1/documents/{document_id}",
        "/v1/workflows/run",
        "/v1/usage/summary",
    }
    assert expected_paths.issubset(openapi_paths)


def test_vercel_json_uses_modern_rewrites_and_60s_max_duration() -> None:
    """vercel.json must configure modern rewrites + 60s maxDuration without legacy builds."""
    config = json.loads((PROJECT_ROOT / "vercel.json").read_text(encoding="utf-8"))
    assert "builds" not in config
    assert config["functions"]["api/index.py"]["maxDuration"] == 60
    assert config["rewrites"] == [{"source": "/(.*)", "destination": "/api/index"}]


def test_migrate_helper_masks_database_credentials() -> None:
    """Migration helper must redact password credentials before logging target URLs."""
    masked = mask_database_url(
        "postgresql+asyncpg://neon_user:super_secret_pw@ep-cool.aws.neon.tech:5432/neondb"
    )
    assert "super_secret_pw" not in masked
    assert "neon_user:***@" in masked
    assert "ep-cool.aws.neon.tech:5432/neondb" in masked
