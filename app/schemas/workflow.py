"""Pydantic schemas for Multi-Agent RAG workflow execution and SSE streaming."""

from typing import Literal
import uuid

from pydantic import BaseModel, Field, field_validator


class WorkflowRunRequest(BaseModel):
    """Input payload for POST /v1/workflows/run."""

    query: str = Field(
        ...,
        min_length=1,
        max_length=2000,
        examples=["Berapa hari batas maksimal pengembalian dana?"],
    )
    top_k: int = Field(default=5, ge=1, le=20)
    stream: bool = Field(default=False)

    @field_validator("query")
    @classmethod
    def validate_query(cls, value: str) -> str:
        """Trim surrounding whitespace and reject blank queries."""
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Query must not be blank.")
        return cleaned


class CitationItem(BaseModel):
    """Single verifiable document chunk citation backing a workflow answer."""

    document_id: uuid.UUID
    filename: str
    chunk_index: int
    similarity_score: float
    excerpt: str


class AgentTraceStep(BaseModel):
    """Execution telemetry for one stage of the 3-agent pipeline."""

    agent: Literal["retriever", "analyst", "verifier"]
    status: Literal["completed", "skipped"]
    latency_ms: int
    chunks_found: int | None = None
    details: str | None = None


class WorkflowUsageMetrics(BaseModel):
    """Aggregated token consumption and USD cost for a single workflow run."""

    input_tokens: int
    output_tokens: int
    total_tokens: int
    estimated_cost_usd: float


class WorkflowRunResponse(BaseModel):
    """Structured response returned by POST /v1/workflows/run (non-streaming & SSE result)."""

    answer: str
    verified: bool
    verification_notes: str
    citations: list[CitationItem]
    agent_trace: list[AgentTraceStep]
    usage: WorkflowUsageMetrics
