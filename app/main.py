"""FastAPI application factory and ASGI entrypoint for DocuMesh API."""

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.v1.health import router as health_router
from app.api.v1.router import api_v1_router
from app.core.config import Settings, get_settings
from app.core.exceptions import register_exception_handlers
from app.core.middleware import ObservabilityMiddleware
from app.schemas.health import RootInfoResponse


def create_app(settings: Settings | None = None) -> FastAPI:
    """Build and configure the FastAPI application instance."""
    resolved_settings = settings or get_settings()

    application = FastAPI(
        title="DocuMesh API",
        description=(
            "Multi-Agent RAG & Document Workflow Orchestrator API "
            "(Retriever -> Analyst -> Verifier) with strict multi-tenant isolation, "
            "real-time SSE streaming, and per-tenant token metering."
        ),
        version=resolved_settings.app_version,
        docs_url="/docs",
        redoc_url="/redoc",
        openapi_url="/openapi.json",
    )

    application.add_middleware(
        CORSMiddleware,
        allow_origins=resolved_settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    application.add_middleware(ObservabilityMiddleware)

    register_exception_handlers(application)

    @application.get(
        "/",
        response_model=RootInfoResponse,
        tags=["Meta"],
        summary="API landing and live demo links",
    )
    async def get_root() -> RootInfoResponse:
        """Return project metadata and interactive documentation links."""
        return RootInfoResponse(
            name="DocuMesh API",
            version=resolved_settings.app_version,
            status="ok",
            docs_url="/docs",
            redoc_url="/redoc",
            health_url="/health",
            architecture="Multi-Agent RAG (Retriever -> Analyst -> Verifier)",
        )

    application.include_router(health_router)
    application.include_router(api_v1_router)

    return application


app: FastAPI = create_app()
