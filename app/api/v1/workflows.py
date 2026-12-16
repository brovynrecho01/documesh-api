"""Multi-Agent RAG workflow execution API router (JSON and SSE streaming)."""

from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse

from app.api.deps import get_current_tenant, get_orchestrator
from app.models.tenant import Tenant
from app.schemas.workflow import WorkflowRunRequest, WorkflowRunResponse
from app.services.orchestrator import MultiAgentOrchestrator

router = APIRouter(prefix="/workflows", tags=["Workflows"])


@router.post(
    "/run",
    response_model=WorkflowRunResponse,
    summary="Execute the 3-agent RAG workflow (JSON or Server-Sent Events)",
)
async def run_workflow(
    payload: WorkflowRunRequest,
    current_tenant: Tenant = Depends(get_current_tenant),
    orchestrator: MultiAgentOrchestrator = Depends(get_orchestrator),
) -> WorkflowRunResponse | StreamingResponse:
    """Run Retriever -> Analyst -> Verifier for the authenticated tenant."""
    if payload.stream:
        event_stream = orchestrator.stream_workflow(
            tenant_id=current_tenant.id,
            query=payload.query,
            top_k=payload.top_k,
        )
        return StreamingResponse(
            event_stream,
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "X-Accel-Buffering": "no",
            },
        )

    return await orchestrator.run_workflow(
        tenant_id=current_tenant.id,
        query=payload.query,
        top_k=payload.top_k,
    )
