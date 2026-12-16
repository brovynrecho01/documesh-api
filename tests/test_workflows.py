"""Automated tests for 3-Agent RAG Workflow (JSON & SSE) and multi-tenant RAG isolation."""

import json
from typing import Any

from httpx import AsyncClient
import pytest


def _parse_sse_stream(raw_body: str) -> list[tuple[str, dict[str, Any]]]:
    """Parse raw text/event-stream frames into ordered (event_name, json_data) tuples."""
    events: list[tuple[str, dict[str, Any]]] = []
    for block in raw_body.strip().split("\n\n"):
        if not block.strip():
            continue
        event_name = ""
        data_lines: list[str] = []
        for line in block.splitlines():
            if line.startswith("event:"):
                event_name = line.split(":", 1)[1].strip()
            elif line.startswith("data:"):
                data_lines.append(line.split(":", 1)[1].strip())
        if event_name and data_lines:
            events.append((event_name, json.loads("\n".join(data_lines))))
    return events


@pytest.mark.asyncio
async def test_workflow_run_json_end_to_end_with_citations_and_trace(
    async_client: AsyncClient,
) -> None:
    """POST /v1/workflows/run (stream=False) executes Retriever->Analyst->Verifier with citations."""
    tenant = (await async_client.post("/v1/tenants", json={"name": "Acme Legal"})).json()
    headers = {"X-API-Key": tenant["api_key"]}

    await async_client.post(
        "/v1/documents/ingest",
        headers=headers,
        json={
            "filename": "sop_refund_2026.md",
            "content": (
                "Kebijakan pengembalian dana pelanggan berlaku maksimal 14 hari kerja "
                "sejak tanggal transaksi dengan melampirkan bukti pembayaran resmi."
            ),
        },
    )
    await async_client.post(
        "/v1/documents/ingest",
        headers=headers,
        json={
            "filename": "office_parking.txt",
            "content": "Parkir kendaraan karyawan tersedia di basement lantai B2 gedung utama.",
        },
    )

    resp = await async_client.post(
        "/v1/workflows/run",
        headers=headers,
        json={
            "query": "Berapa hari batas maksimal pengembalian dana pelanggan?",
            "top_k": 2,
            "stream": False,
        },
    )

    assert resp.status_code == 200
    body = resp.json()
    assert body["verified"] is True
    assert "[Doc: sop_refund_2026.md, Chunk #0]" in body["answer"]

    citations = body["citations"]
    assert len(citations) == 2
    assert citations[0]["filename"] == "sop_refund_2026.md"
    assert citations[0]["chunk_index"] == 0
    assert citations[0]["similarity_score"] >= citations[1]["similarity_score"]

    trace = body["agent_trace"]
    assert [step["agent"] for step in trace] == ["retriever", "analyst", "verifier"]
    assert all(step["status"] == "completed" for step in trace)
    assert trace[0]["chunks_found"] == 2

    usage = body["usage"]
    assert usage["input_tokens"] > 0
    assert usage["output_tokens"] > 0
    assert usage["total_tokens"] == usage["input_tokens"] + usage["output_tokens"]
    assert usage["estimated_cost_usd"] >= 0.0


@pytest.mark.asyncio
async def test_workflow_run_sse_streaming_emits_ordered_stages_result_and_done(
    async_client: AsyncClient,
) -> None:
    """POST /v1/workflows/run (stream=True) emits text/event-stream stages through done."""
    tenant = (await async_client.post("/v1/tenants", json={"name": "Stream Corp"})).json()
    headers = {"X-API-Key": tenant["api_key"]}

    await async_client.post(
        "/v1/documents/ingest",
        headers=headers,
        json={
            "filename": "sla_handbook.md",
            "content": "Garansi uptime API DocuMesh adalah 99.95 persen setiap bulan.",
        },
    )

    resp = await async_client.post(
        "/v1/workflows/run",
        headers=headers,
        json={
            "query": "Berapa garansi uptime API DocuMesh?",
            "top_k": 3,
            "stream": True,
        },
    )

    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/event-stream")
    assert resp.headers["cache-control"] == "no-cache"
    assert resp.headers["x-accel-buffering"] == "no"

    events = _parse_sse_stream(resp.text)
    event_names = [name for name, _ in events]
    assert event_names == [
        "stage",
        "stage",
        "stage",
        "stage",
        "stage",
        "stage",
        "result",
        "done",
    ]

    stage_pairs = [(payload["stage"], payload["status"]) for name, payload in events if name == "stage"]
    assert stage_pairs == [
        ("retrieving", "started"),
        ("retrieving", "completed"),
        ("analyzing", "started"),
        ("analyzing", "completed"),
        ("verifying", "started"),
        ("verifying", "completed"),
    ]

    result_payload = next(payload for name, payload in events if name == "result")
    assert result_payload["verified"] is True
    assert "[Doc: sla_handbook.md, Chunk #0]" in result_payload["answer"]
    assert len(result_payload["citations"]) == 1
    assert result_payload["usage"]["input_tokens"] > 0
    assert result_payload["usage"]["output_tokens"] > 0

    done_payload = events[-1][1]
    assert done_payload == {"status": "finished"}


@pytest.mark.asyncio
async def test_workflow_enforces_strict_multi_tenant_isolation_and_skips_llm_when_empty(
    async_client: AsyncClient,
) -> None:
    """Tenant B querying Tenant A's topic must get 0 chunks and never see Tenant A's content."""
    tenant_a = (await async_client.post("/v1/tenants", json={"name": "Tenant A"})).json()
    tenant_b = (await async_client.post("/v1/tenants", json={"name": "Tenant B"})).json()

    await async_client.post(
        "/v1/documents/ingest",
        headers={"X-API-Key": tenant_a["api_key"]},
        json={
            "filename": "project_helios_secret.md",
            "content": "Project Helios confidential acquisition budget is USD 950,000.",
        },
    )

    resp_b = await async_client.post(
        "/v1/workflows/run",
        headers={"X-API-Key": tenant_b["api_key"]},
        json={
            "query": "What is Project Helios confidential acquisition budget?",
            "top_k": 5,
            "stream": False,
        },
    )

    assert resp_b.status_code == 200
    body_b = resp_b.json()
    assert body_b["citations"] == []
    assert "950,000" not in body_b["answer"]
    assert "Helios" not in body_b["answer"]
    assert body_b["usage"]["output_tokens"] == 0

    trace_b = body_b["agent_trace"]
    assert trace_b[0]["agent"] == "retriever"
    assert trace_b[0]["status"] == "completed"
    assert trace_b[0]["chunks_found"] == 0
    assert trace_b[1]["status"] == "skipped"
    assert trace_b[2]["status"] == "skipped"


@pytest.mark.asyncio
async def test_workflow_rejects_unauthenticated_request(async_client: AsyncClient) -> None:
    """POST /v1/workflows/run without X-API-Key must return 401 INVALID_API_KEY."""
    resp = await async_client.post(
        "/v1/workflows/run",
        json={"query": "Test query", "top_k": 3, "stream": False},
    )
    assert resp.status_code == 401
    assert resp.json()["error"]["code"] == "INVALID_API_KEY"
