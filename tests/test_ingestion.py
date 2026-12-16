"""Automated tests for tenant auth, AI provider abstraction, chunking, and document ingestion."""

import math
import uuid

from httpx import ASGITransport, AsyncClient
import pytest

from app.api.deps import get_tenant_repository
from app.core.config import Settings, get_settings
from app.core.security import API_KEY_PREFIX, hash_api_key, verify_api_key
from app.main import create_app
from app.services.ai_provider import MockAIProvider, get_ai_provider
from app.services.chunker import chunk_text
from tests.conftest import (
    InMemoryDocumentRepository,
    InMemoryTenantRepository,
    InMemoryUsageRepository,
)


def _build_minimal_text_pdf(text: str) -> bytes:
    """Construct a minimal valid single-page text PDF in memory for pypdf testing."""
    escaped = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    stream_body = f"BT\n/F1 12 Tf\n72 720 Td\n({escaped}) Tj\nET\n".encode("latin-1")

    objects = [
        b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n",
        b"2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n",
        (
            b"3 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>\nendobj\n"
        ),
        b"4 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n",
        (
            f"5 0 obj\n<< /Length {len(stream_body)} >>\nstream\n".encode("latin-1")
            + stream_body
            + b"endstream\nendobj\n"
        ),
    ]

    output = bytearray(b"%PDF-1.4\n")
    offsets: list[int] = [0]
    for obj in objects:
        offsets.append(len(output))
        output.extend(obj)

    xref_start = len(output)
    output.extend(f"xref\n0 {len(objects) + 1}\n".encode("latin-1"))
    output.extend(b"0000000000 65535 f \n")
    for offset in offsets[1:]:
        output.extend(f"{offset:010d} 00000 n \n".encode("latin-1"))

    output.extend(
        (
            f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\n"
            f"startxref\n{xref_start}\n%%EOF\n"
        ).encode("latin-1")
    )
    return bytes(output)


@pytest.mark.asyncio
async def test_create_tenant_issues_prefixed_api_key_and_stores_hash(
    async_client: AsyncClient,
    tenant_repo: InMemoryTenantRepository,
) -> None:
    """POST /v1/tenants must issue a dm_live_ key and store only its SHA-256 hash."""
    response = await async_client.post(
        "/v1/tenants",
        json={"name": "Acme Legal Corp"},
    )

    assert response.status_code == 201
    payload = response.json()
    tenant_id = uuid.UUID(payload["tenant_id"])
    api_key: str = payload["api_key"]

    assert payload["name"] == "Acme Legal Corp"
    assert api_key.startswith(API_KEY_PREFIX)
    assert len(api_key) > len(API_KEY_PREFIX) + 16
    assert "warning" in payload

    stored = tenant_repo.tenants[tenant_id]
    assert stored.api_key_hash != api_key
    assert stored.api_key_hash == hash_api_key(api_key)
    assert verify_api_key(api_key, stored.api_key_hash) is True


@pytest.mark.asyncio
async def test_create_tenant_enforces_admin_secret_when_configured() -> None:
    """When ADMIN_SECRET is set, POST /v1/tenants must reject missing/invalid secrets with 403."""
    secured_settings = Settings(
        app_env="test",
        llm_provider="mock",
        admin_secret="top-secret-bootstrap-token",
    )
    repo = InMemoryTenantRepository()
    secured_app = create_app(settings=secured_settings)
    secured_app.dependency_overrides[get_settings] = lambda: secured_settings
    secured_app.dependency_overrides[get_tenant_repository] = lambda: repo

    transport = ASGITransport(app=secured_app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        denied = await client.post(
            "/v1/tenants",
            json={"name": "Blocked Corp"},
            headers={"X-Admin-Secret": "wrong-secret"},
        )
        assert denied.status_code == 403
        assert denied.json()["error"]["code"] == "FORBIDDEN"

        allowed = await client.post(
            "/v1/tenants",
            json={"name": "Authorized Corp"},
            headers={"X-Admin-Secret": "top-secret-bootstrap-token"},
        )
        assert allowed.status_code == 201
        assert allowed.json()["api_key"].startswith(API_KEY_PREFIX)


@pytest.mark.asyncio
async def test_documents_endpoints_reject_missing_or_invalid_api_key(
    async_client: AsyncClient,
    tenant_repo: InMemoryTenantRepository,
) -> None:
    """Requests without X-API-Key, with a wrong key, or for an inactive tenant return 401."""
    missing_resp = await async_client.get("/v1/documents")
    assert missing_resp.status_code == 401
    assert missing_resp.json()["error"]["code"] == "INVALID_API_KEY"

    wrong_resp = await async_client.get(
        "/v1/documents",
        headers={"X-API-Key": "dm_live_invalid_key_000000000000"},
    )
    assert wrong_resp.status_code == 401
    assert wrong_resp.json()["error"]["code"] == "INVALID_API_KEY"

    created = await async_client.post("/v1/tenants", json={"name": "Inactive Corp"})
    inactive_id = uuid.UUID(created.json()["tenant_id"])
    inactive_key = created.json()["api_key"]
    tenant_repo.tenants[inactive_id].is_active = False

    inactive_resp = await async_client.get(
        "/v1/documents",
        headers={"X-API-Key": inactive_key},
    )
    assert inactive_resp.status_code == 401
    assert inactive_resp.json()["error"]["code"] == "INVALID_API_KEY"


@pytest.mark.asyncio
async def test_ingest_markdown_text_chunks_embeds_768_dim_and_logs_usage(
    async_client: AsyncClient,
    document_repo: InMemoryDocumentRepository,
    usage_repo: InMemoryUsageRepository,
) -> None:
    """Ingesting long Markdown text must split chunks, store 768-dim vectors, and meter usage."""
    tenant_resp = await async_client.post("/v1/tenants", json={"name": "Tenant Alpha"})
    tenant_id = uuid.UUID(tenant_resp.json()["tenant_id"])
    api_key = tenant_resp.json()["api_key"]

    long_markdown = "\n\n".join(
        f"Section {idx}: Kebijakan pengembalian dana pelanggan berlaku maksimal 14 hari kerja "
        "dengan melampirkan bukti transaksi resmi dan formulir persetujuan tim operasional."
        for idx in range(1, 10)
    )

    ingest_resp = await async_client.post(
        "/v1/documents/ingest",
        headers={"X-API-Key": api_key},
        json={"filename": "sop_refund_2026.md", "content": long_markdown},
    )

    assert ingest_resp.status_code == 201
    body = ingest_resp.json()
    document_id = uuid.UUID(body["document_id"])
    assert body["filename"] == "sop_refund_2026.md"
    assert body["content_type"] == "text/markdown"
    assert body["chunk_count"] >= 2
    assert body["status"] == "indexed"

    stored_chunks = document_repo.chunks[document_id]
    assert len(stored_chunks) == body["chunk_count"]
    for expected_index, chunk in enumerate(stored_chunks):
        assert chunk.tenant_id == tenant_id
        assert chunk.chunk_index == expected_index
        assert len(chunk.content) > 0
        assert len(chunk.embedding) == 768
        norm = math.sqrt(sum(val * val for val in chunk.embedding))
        assert math.isclose(norm, 1.0, rel_tol=1e-3)

    assert len(usage_repo.logs) == 1
    usage_entry = usage_repo.logs[0]
    assert usage_entry.tenant_id == tenant_id
    assert usage_entry.endpoint == "/v1/documents/ingest"
    assert usage_entry.input_tokens > 0
    assert usage_entry.output_tokens == 0


@pytest.mark.asyncio
async def test_ingest_multipart_pdf_and_reject_unsupported_file(
    async_client: AsyncClient,
    document_repo: InMemoryDocumentRepository,
) -> None:
    """Multipart upload must extract PDF text into 768-dim chunks and reject unsupported files."""
    tenant_resp = await async_client.post("/v1/tenants", json={"name": "PDF Tenant"})
    api_key = tenant_resp.json()["api_key"]

    pdf_bytes = _build_minimal_text_pdf(
        "DocuMesh Service Level Agreement guarantees 99.9 percent API uptime."
    )
    pdf_resp = await async_client.post(
        "/v1/documents/ingest",
        headers={"X-API-Key": api_key},
        files={"file": ("sla_policy.pdf", pdf_bytes, "application/pdf")},
    )

    assert pdf_resp.status_code == 201
    doc_id = uuid.UUID(pdf_resp.json()["document_id"])
    assert pdf_resp.json()["chunk_count"] == 1
    assert "99.9 percent" in document_repo.chunks[doc_id][0].content
    assert len(document_repo.chunks[doc_id][0].embedding) == 768

    bad_ext_resp = await async_client.post(
        "/v1/documents/ingest",
        headers={"X-API-Key": api_key},
        files={"file": ("malware.exe", b"binary-payload", "application/octet-stream")},
    )
    assert bad_ext_resp.status_code == 400
    assert bad_ext_resp.json()["error"]["code"] == "BAD_REQUEST"

    empty_resp = await async_client.post(
        "/v1/documents/ingest",
        headers={"X-API-Key": api_key},
        files={"file": ("empty.txt", b"", "text/plain")},
    )
    assert empty_resp.status_code == 400
    assert empty_resp.json()["error"]["code"] == "BAD_REQUEST"


@pytest.mark.asyncio
async def test_strict_multi_tenant_isolation_on_list_and_delete(
    async_client: AsyncClient,
    document_repo: InMemoryDocumentRepository,
) -> None:
    """Tenant B must never see or delete documents belonging to Tenant A."""
    tenant_a = (await async_client.post("/v1/tenants", json={"name": "Tenant A"})).json()
    tenant_b = (await async_client.post("/v1/tenants", json={"name": "Tenant B"})).json()

    key_a = tenant_a["api_key"]
    key_b = tenant_b["api_key"]

    ingest_a = await async_client.post(
        "/v1/documents/ingest",
        headers={"X-API-Key": key_a},
        json={
            "filename": "confidential_a.txt",
            "content": "Strictly confidential legal contract for Tenant A only.",
        },
    )
    assert ingest_a.status_code == 201
    doc_a_id = ingest_a.json()["document_id"]

    list_a = await async_client.get("/v1/documents", headers={"X-API-Key": key_a})
    assert list_a.status_code == 200
    assert list_a.json()["total"] == 1
    assert list_a.json()["documents"][0]["document_id"] == doc_a_id

    list_b = await async_client.get("/v1/documents", headers={"X-API-Key": key_b})
    assert list_b.status_code == 200
    assert list_b.json()["total"] == 0
    assert list_b.json()["documents"] == []

    cross_delete = await async_client.delete(
        f"/v1/documents/{doc_a_id}",
        headers={"X-API-Key": key_b},
    )
    assert cross_delete.status_code == 404
    assert cross_delete.json()["error"]["code"] == "NOT_FOUND"
    assert uuid.UUID(doc_a_id) in document_repo.documents

    owner_delete = await async_client.delete(
        f"/v1/documents/{doc_a_id}",
        headers={"X-API-Key": key_a},
    )
    assert owner_delete.status_code == 200
    assert owner_delete.json() == {"document_id": doc_a_id, "deleted": True}
    assert uuid.UUID(doc_a_id) not in document_repo.documents
    assert uuid.UUID(doc_a_id) not in document_repo.chunks


@pytest.mark.asyncio
async def test_mock_ai_provider_determinism_and_chunker_overlap() -> None:
    """MockAIProvider must produce deterministic 768-dim vectors and chunker must preserve order."""
    provider = get_ai_provider(Settings(llm_provider="mock", embedding_dim=768))
    assert isinstance(provider, MockAIProvider)

    vecs_first, tokens_first = await provider.embed_texts(["refund policy 14 days"])
    vecs_second, tokens_second = await provider.embed_texts(["refund policy 14 days"])
    assert vecs_first == vecs_second
    assert tokens_first == tokens_second
    assert len(vecs_first[0]) == 768

    generated, in_tok, out_tok = await provider.generate_text(
        system_prompt="You are a concise analyst.",
        user_prompt="Summarize refund policy.",
    )
    assert "MOCK RESPONSE" in generated
    assert in_tok > 0
    assert out_tok > 0

    text = " ".join(f"word{i}" for i in range(250))
    chunks = chunk_text(text, chunk_size=500, chunk_overlap=50)
    assert len(chunks) >= 3
    assert [c.chunk_index for c in chunks] == list(range(len(chunks)))
    assert all(0 < len(c.content) <= 500 for c in chunks)
