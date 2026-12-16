"""Multi-Agent RAG Orchestrator (Retriever -> Analyst -> Verifier) with SSE streaming and metering."""

from collections.abc import AsyncIterator
from decimal import Decimal
import json
import re
import time
from typing import Any, Protocol
import uuid

from fastapi import status

from app.core.config import Settings
from app.core.exceptions import AppError
from app.core.pricing import calculate_estimated_cost_usd
from app.models.usage import UsageLog
from app.repositories.document_repo import RetrievedChunk
from app.schemas.workflow import (
    AgentTraceStep,
    CitationItem,
    WorkflowRunResponse,
    WorkflowUsageMetrics,
)
from app.services.ai_provider import AIProvider

WORKFLOW_ENDPOINT_NAME: str = "/v1/workflows/run"
_CITATION_PATTERN = re.compile(r"\[Doc: [^\]]+, Chunk #\d+\]")

ANALYST_SYSTEM_PROMPT: str = (
    "You are the Analyst Agent in a strict enterprise RAG pipeline. "
    "Synthesize a clear, concise draft answer to the user's query using ONLY facts "
    "explicitly stated in the provided document excerpts. "
    "Cite every factual claim inline using the exact format [Doc: <filename>, Chunk #<index>]. "
    "Never invent facts or use external knowledge not present in the excerpts."
)

VERIFIER_SYSTEM_PROMPT: str = (
    "You are the Verifier Agent (fact-checking guardrail) in an enterprise RAG pipeline. "
    "Compare the Analyst's draft answer against the original retrieved source excerpts. "
    "Remove or correct any claim not directly supported by the excerpts, keep the answer "
    "accurate and concise, and ensure every supported statement retains its exact inline "
    "citation in the format [Doc: <filename>, Chunk #<index>]. Return ONLY the verified answer."
)


class RetrievalDocumentRepoProtocol(Protocol):
    """Repository contract required by MultiAgentOrchestrator for vector retrieval."""

    async def search_similar_chunks(
        self,
        *,
        tenant_id: uuid.UUID,
        query_embedding: list[float],
        top_k: int = 5,
    ) -> list[RetrievedChunk]:
        """Return Top-K similar chunks strictly scoped to tenant_id."""


class WorkflowUsageRepoProtocol(Protocol):
    """Repository contract required by MultiAgentOrchestrator for token metering."""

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
        """Persist a tenant-scoped token usage record."""


def _format_sse_event(event_name: str, payload: dict[str, Any]) -> str:
    """Serialize a Server-Sent Event frame conforming to text/event-stream."""
    return f"event: {event_name}\ndata: {json.dumps(payload, default=str)}\n\n"


def _format_context_blocks(chunks: list[RetrievedChunk]) -> str:
    """Render retrieved chunks with explicit citation headers for LLM grounding."""
    blocks = [
        f"[Doc: {chunk.filename}, Chunk #{chunk.chunk_index}]\n{chunk.content}"
        for chunk in chunks
    ]
    return "\n\n---\n\n".join(blocks)


def _build_citations(chunks: list[RetrievedChunk]) -> list[CitationItem]:
    """Convert retrieved chunks into structured CitationItem DTOs."""
    return [
        CitationItem(
            document_id=chunk.document_id,
            filename=chunk.filename,
            chunk_index=chunk.chunk_index,
            similarity_score=chunk.similarity_score,
            excerpt=chunk.content[:240],
        )
        for chunk in chunks
    ]


def _ensure_inline_citations(answer: str, chunks: list[RetrievedChunk]) -> str:
    """Guarantee structured [Doc: <filename>, Chunk #<index>] citations are present."""
    cleaned = answer.strip()
    if _CITATION_PATTERN.search(cleaned):
        return cleaned
    tags = " ".join(f"[Doc: {c.filename}, Chunk #{c.chunk_index}]" for c in chunks[:3])
    return f"{cleaned} {tags}".strip()


class MultiAgentOrchestrator:
    """Coordinates Retriever -> Analyst -> Verifier agents with metering and SSE streaming."""

    def __init__(
        self,
        *,
        document_repo: RetrievalDocumentRepoProtocol,
        usage_repo: WorkflowUsageRepoProtocol,
        ai_provider: AIProvider,
        settings: Settings,
    ) -> None:
        self._document_repo = document_repo
        self._usage_repo = usage_repo
        self._ai_provider = ai_provider
        self._settings = settings

    async def run_workflow(
        self,
        *,
        tenant_id: uuid.UUID,
        query: str,
        top_k: int = 5,
    ) -> WorkflowRunResponse:
        """Execute the 3-agent RAG pipeline and return a complete JSON response."""
        chunks, embed_tokens, retriever_ms = await self._run_retriever(
            tenant_id=tenant_id,
            query=query,
            top_k=top_k,
        )

        if not chunks:
            return await self._finalize_empty_retrieval(
                tenant_id=tenant_id,
                embed_tokens=embed_tokens,
                retriever_ms=retriever_ms,
            )

        draft_answer, analyst_in, analyst_out, analyst_ms = await self._run_analyst(
            query=query,
            chunks=chunks,
        )
        verified_answer, verifier_in, verifier_out, verifier_ms = await self._run_verifier(
            query=query,
            draft_answer=draft_answer,
            chunks=chunks,
        )

        return await self._finalize_verified_result(
            tenant_id=tenant_id,
            chunks=chunks,
            verified_answer=verified_answer,
            embed_tokens=embed_tokens,
            analyst_in=analyst_in,
            analyst_out=analyst_out,
            verifier_in=verifier_in,
            verifier_out=verifier_out,
            retriever_ms=retriever_ms,
            analyst_ms=analyst_ms,
            verifier_ms=verifier_ms,
        )

    async def stream_workflow(
        self,
        *,
        tenant_id: uuid.UUID,
        query: str,
        top_k: int = 5,
    ) -> AsyncIterator[str]:
        """Execute the 3-agent RAG pipeline while emitting real-time SSE events."""
        yield _format_sse_event("stage", {"stage": "retrieving", "status": "started"})
        chunks, embed_tokens, retriever_ms = await self._run_retriever(
            tenant_id=tenant_id,
            query=query,
            top_k=top_k,
        )
        yield _format_sse_event(
            "stage",
            {
                "stage": "retrieving",
                "status": "completed",
                "chunks_found": len(chunks),
                "latency_ms": retriever_ms,
            },
        )

        if not chunks:
            yield _format_sse_event(
                "stage",
                {
                    "stage": "analyzing",
                    "status": "skipped",
                    "details": "No matching tenant documents retrieved.",
                },
            )
            yield _format_sse_event(
                "stage",
                {
                    "stage": "verifying",
                    "status": "skipped",
                    "details": "Verification skipped because no context was retrieved.",
                },
            )
            empty_result = await self._finalize_empty_retrieval(
                tenant_id=tenant_id,
                embed_tokens=embed_tokens,
                retriever_ms=retriever_ms,
            )
            yield _format_sse_event("result", empty_result.model_dump(mode="json"))
            yield _format_sse_event("done", {"status": "finished"})
            return

        yield _format_sse_event("stage", {"stage": "analyzing", "status": "started"})
        draft_answer, analyst_in, analyst_out, analyst_ms = await self._run_analyst(
            query=query,
            chunks=chunks,
        )
        yield _format_sse_event(
            "stage",
            {
                "stage": "analyzing",
                "status": "completed",
                "latency_ms": analyst_ms,
            },
        )

        yield _format_sse_event("stage", {"stage": "verifying", "status": "started"})
        verified_answer, verifier_in, verifier_out, verifier_ms = await self._run_verifier(
            query=query,
            draft_answer=draft_answer,
            chunks=chunks,
        )
        yield _format_sse_event(
            "stage",
            {
                "stage": "verifying",
                "status": "completed",
                "latency_ms": verifier_ms,
            },
        )

        final_result = await self._finalize_verified_result(
            tenant_id=tenant_id,
            chunks=chunks,
            verified_answer=verified_answer,
            embed_tokens=embed_tokens,
            analyst_in=analyst_in,
            analyst_out=analyst_out,
            verifier_in=verifier_in,
            verifier_out=verifier_out,
            retriever_ms=retriever_ms,
            analyst_ms=analyst_ms,
            verifier_ms=verifier_ms,
        )
        yield _format_sse_event("result", final_result.model_dump(mode="json"))
        yield _format_sse_event("done", {"status": "finished"})

    async def _run_retriever(
        self,
        *,
        tenant_id: uuid.UUID,
        query: str,
        top_k: int,
    ) -> tuple[list[RetrievedChunk], int, int]:
        """Agent 1 (Retriever): Embed query to 768-dim and search tenant-isolated chunks."""
        started_at = time.perf_counter()
        vectors, embed_tokens = await self._ai_provider.embed_texts([query])
        if not vectors or len(vectors[0]) != self._settings.embedding_dim:
            raise AppError(
                code="LLM_PROVIDER_ERROR",
                message=(
                    f"Query embedding must have dimension {self._settings.embedding_dim}."
                ),
                status_code=status.HTTP_502_BAD_GATEWAY,
            )

        chunks = await self._document_repo.search_similar_chunks(
            tenant_id=tenant_id,
            query_embedding=vectors[0],
            top_k=top_k,
        )
        latency_ms = int((time.perf_counter() - started_at) * 1000)
        return chunks, embed_tokens, latency_ms

    async def _run_analyst(
        self,
        *,
        query: str,
        chunks: list[RetrievedChunk],
    ) -> tuple[str, int, int, int]:
        """Agent 2 (Analyst): Synthesize a context-bound draft answer with inline citations."""
        context_block = _format_context_blocks(chunks)
        user_prompt = (
            f"User Query:\n{query}\n\n"
            f"Retrieved Document Excerpts:\n{context_block}\n\n"
            "Draft a grounded answer citing sources as [Doc: <filename>, Chunk #<index>]."
        )

        started_at = time.perf_counter()
        draft_answer, in_tokens, out_tokens = await self._ai_provider.generate_text(
            system_prompt=ANALYST_SYSTEM_PROMPT,
            user_prompt=user_prompt,
        )
        latency_ms = int((time.perf_counter() - started_at) * 1000)
        return draft_answer, in_tokens, out_tokens, latency_ms

    async def _run_verifier(
        self,
        *,
        query: str,
        draft_answer: str,
        chunks: list[RetrievedChunk],
    ) -> tuple[str, int, int, int]:
        """Agent 3 (Verifier): Fact-check Analyst draft against sources and enforce citations."""
        context_block = _format_context_blocks(chunks)
        user_prompt = (
            f"User Query:\n{query}\n\n"
            f"Analyst Draft Answer:\n{draft_answer}\n\n"
            f"Original Source Excerpts:\n{context_block}\n\n"
            "Verify every claim against the source excerpts, remove any unsupported claim, "
            "and output the verified answer with citations [Doc: <filename>, Chunk #<index>]."
        )

        started_at = time.perf_counter()
        raw_verified, in_tokens, out_tokens = await self._ai_provider.generate_text(
            system_prompt=VERIFIER_SYSTEM_PROMPT,
            user_prompt=user_prompt,
        )
        latency_ms = int((time.perf_counter() - started_at) * 1000)
        verified_answer = _ensure_inline_citations(raw_verified, chunks)
        return verified_answer, in_tokens, out_tokens, latency_ms

    async def _finalize_empty_retrieval(
        self,
        *,
        tenant_id: uuid.UUID,
        embed_tokens: int,
        retriever_ms: int,
    ) -> WorkflowRunResponse:
        """Record embedding usage and return a non-hallucinated empty-context response."""
        embed_cost = calculate_estimated_cost_usd(
            model_name=self._ai_provider.embedding_model_name,
            input_tokens=embed_tokens,
            output_tokens=0,
        )
        await self._usage_repo.create(
            tenant_id=tenant_id,
            endpoint=WORKFLOW_ENDPOINT_NAME,
            model_name=self._ai_provider.embedding_model_name,
            input_tokens=embed_tokens,
            output_tokens=0,
            estimated_cost_usd=embed_cost,
            latency_ms=retriever_ms,
        )

        return WorkflowRunResponse(
            answer=(
                "No relevant documents were found in your workspace to answer this query. "
                "Please ingest documents first before running the workflow."
            ),
            verified=True,
            verification_notes=(
                "Retriever found 0 matching chunks for this tenant; "
                "LLM generation was skipped to prevent hallucination and save quota."
            ),
            citations=[],
            agent_trace=[
                AgentTraceStep(
                    agent="retriever",
                    status="completed",
                    chunks_found=0,
                    latency_ms=retriever_ms,
                ),
                AgentTraceStep(
                    agent="analyst",
                    status="skipped",
                    latency_ms=0,
                    details="Skipped because no relevant chunks were retrieved.",
                ),
                AgentTraceStep(
                    agent="verifier",
                    status="skipped",
                    latency_ms=0,
                    details="Skipped because no draft answer was generated.",
                ),
            ],
            usage=WorkflowUsageMetrics(
                input_tokens=embed_tokens,
                output_tokens=0,
                total_tokens=embed_tokens,
                estimated_cost_usd=float(embed_cost),
            ),
        )

    async def _finalize_verified_result(
        self,
        *,
        tenant_id: uuid.UUID,
        chunks: list[RetrievedChunk],
        verified_answer: str,
        embed_tokens: int,
        analyst_in: int,
        analyst_out: int,
        verifier_in: int,
        verifier_out: int,
        retriever_ms: int,
        analyst_ms: int,
        verifier_ms: int,
    ) -> WorkflowRunResponse:
        """Persist combined token metering to usage_logs and build WorkflowRunResponse."""
        chat_in_tokens = analyst_in + verifier_in
        chat_out_tokens = analyst_out + verifier_out
        total_input_tokens = embed_tokens + chat_in_tokens
        total_output_tokens = chat_out_tokens
        total_tokens = total_input_tokens + total_output_tokens

        embed_cost = calculate_estimated_cost_usd(
            model_name=self._ai_provider.embedding_model_name,
            input_tokens=embed_tokens,
            output_tokens=0,
        )
        chat_cost = calculate_estimated_cost_usd(
            model_name=self._ai_provider.chat_model_name,
            input_tokens=chat_in_tokens,
            output_tokens=chat_out_tokens,
        )
        total_cost = embed_cost + chat_cost
        total_latency_ms = retriever_ms + analyst_ms + verifier_ms

        await self._usage_repo.create(
            tenant_id=tenant_id,
            endpoint=WORKFLOW_ENDPOINT_NAME,
            model_name=self._ai_provider.chat_model_name,
            input_tokens=total_input_tokens,
            output_tokens=total_output_tokens,
            estimated_cost_usd=total_cost,
            latency_ms=total_latency_ms,
        )

        return WorkflowRunResponse(
            answer=verified_answer,
            verified=True,
            verification_notes=(
                "Answer verified against retrieved tenant-scoped source chunks with citations."
            ),
            citations=_build_citations(chunks),
            agent_trace=[
                AgentTraceStep(
                    agent="retriever",
                    status="completed",
                    chunks_found=len(chunks),
                    latency_ms=retriever_ms,
                ),
                AgentTraceStep(
                    agent="analyst",
                    status="completed",
                    latency_ms=analyst_ms,
                ),
                AgentTraceStep(
                    agent="verifier",
                    status="completed",
                    latency_ms=verifier_ms,
                ),
            ],
            usage=WorkflowUsageMetrics(
                input_tokens=total_input_tokens,
                output_tokens=total_output_tokens,
                total_tokens=total_tokens,
                estimated_cost_usd=float(total_cost),
            ),
        )
