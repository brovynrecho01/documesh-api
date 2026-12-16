"""Automated tests for per-tenant token metering and usage summary aggregation."""

import math

from httpx import AsyncClient
import pytest


@pytest.mark.asyncio
async def test_usage_summary_aggregates_ingestion_and_workflow_with_tenant_isolation(
    async_client: AsyncClient,
) -> None:
    """GET /v1/usage/summary must accurately accumulate tokens per endpoint and isolate tenants."""
    tenant_a = (await async_client.post("/v1/tenants", json={"name": "Meter Tenant A"})).json()
    tenant_b = (await async_client.post("/v1/tenants", json={"name": "Meter Tenant B"})).json()

    headers_a = {"X-API-Key": tenant_a["api_key"]}
    headers_b = {"X-API-Key": tenant_b["api_key"]}

    initial_summary_a = await async_client.get("/v1/usage/summary", headers=headers_a)
    assert initial_summary_a.status_code == 200
    assert initial_summary_a.json() == {
        "tenant_id": tenant_a["tenant_id"],
        "total_requests": 0,
        "total_input_tokens": 0,
        "total_output_tokens": 0,
        "total_tokens": 0,
        "total_estimated_cost_usd": 0.0,
        "by_endpoint": [],
    }

    ingest_resp = await async_client.post(
        "/v1/documents/ingest",
        headers=headers_a,
        json={
            "filename": "billing_policy.md",
            "content": (
                "Billing cycle runs monthly on the first calendar day. "
                "Enterprise invoices are payable within 30 net business days."
            ),
        },
    )
    assert ingest_resp.status_code == 201

    workflow_resp = await async_client.post(
        "/v1/workflows/run",
        headers=headers_a,
        json={
            "query": "When are enterprise invoices payable?",
            "top_k": 3,
            "stream": False,
        },
    )
    assert workflow_resp.status_code == 200
    workflow_usage = workflow_resp.json()["usage"]

    summary_a_resp = await async_client.get("/v1/usage/summary", headers=headers_a)
    assert summary_a_resp.status_code == 200
    summary_a = summary_a_resp.json()

    assert summary_a["tenant_id"] == tenant_a["tenant_id"]
    assert summary_a["total_requests"] == 2
    assert summary_a["total_input_tokens"] > workflow_usage["input_tokens"]
    assert summary_a["total_output_tokens"] == workflow_usage["output_tokens"]
    assert summary_a["total_tokens"] == (
        summary_a["total_input_tokens"] + summary_a["total_output_tokens"]
    )
    assert summary_a["total_estimated_cost_usd"] >= workflow_usage["estimated_cost_usd"]

    by_endpoint = {item["endpoint"]: item for item in summary_a["by_endpoint"]}
    assert set(by_endpoint.keys()) == {"/v1/documents/ingest", "/v1/workflows/run"}
    assert by_endpoint["/v1/documents/ingest"]["requests"] == 1
    assert by_endpoint["/v1/documents/ingest"]["output_tokens"] == 0
    assert by_endpoint["/v1/documents/ingest"]["input_tokens"] > 0

    assert by_endpoint["/v1/workflows/run"]["requests"] == 1
    assert by_endpoint["/v1/workflows/run"]["input_tokens"] == workflow_usage["input_tokens"]
    assert by_endpoint["/v1/workflows/run"]["output_tokens"] == workflow_usage["output_tokens"]
    assert math.isclose(
        by_endpoint["/v1/workflows/run"]["estimated_cost_usd"],
        workflow_usage["estimated_cost_usd"],
        rel_tol=1e-6,
    )

    # Tenant B must remain completely isolated with 0 usage
    summary_b_resp = await async_client.get("/v1/usage/summary", headers=headers_b)
    assert summary_b_resp.status_code == 200
    summary_b = summary_b_resp.json()
    assert summary_b["tenant_id"] == tenant_b["tenant_id"]
    assert summary_b["total_requests"] == 0
    assert summary_b["total_input_tokens"] == 0
    assert summary_b["total_output_tokens"] == 0
    assert summary_b["by_endpoint"] == []


@pytest.mark.asyncio
async def test_usage_summary_rejects_unauthenticated_request(
    async_client: AsyncClient,
) -> None:
    """GET /v1/usage/summary without X-API-Key must return 401 INVALID_API_KEY."""
    resp = await async_client.get("/v1/usage/summary")
    assert resp.status_code == 401
    assert resp.json()["error"]["code"] == "INVALID_API_KEY"
