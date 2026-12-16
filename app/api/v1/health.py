"""Public health check endpoint."""

from fastapi import APIRouter, Depends

from app.core.config import Settings, get_settings
from app.schemas.health import HealthResponse

router = APIRouter(tags=["Health"])


@router.get(
    "/health",
    response_model=HealthResponse,
    summary="Application health check",
)
async def get_health(
    settings: Settings = Depends(get_settings),
) -> HealthResponse:
    """Return runtime status, environment, and active LLM provider."""
    return HealthResponse(
        status="ok",
        service=settings.app_name,
        version=settings.app_version,
        env=settings.app_env,
        llm_provider=settings.llm_provider,
    )
