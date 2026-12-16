"""FastAPI dependency providers for repositories, services, and tenant authentication."""

from fastapi import Depends, Header, Security, status
from fastapi.security import APIKeyHeader
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.exceptions import AppError
from app.core.security import verify_admin_secret
from app.db.session import get_db
from app.models.tenant import Tenant
from app.repositories.document_repo import DocumentRepository
from app.repositories.tenant_repo import TenantRepository
from app.repositories.usage_repo import UsageRepository
from app.services.ai_provider import AIProvider, get_ai_provider
from app.services.ingestion_service import (
    DocumentRepoProtocol,
    IngestionService,
    UsageRepoProtocol,
)
from app.services.orchestrator import (
    MultiAgentOrchestrator,
    RetrievalDocumentRepoProtocol,
    WorkflowUsageRepoProtocol,
)
from app.services.tenant_service import TenantRepoProtocol, TenantService
from app.services.usage_service import UsageService, UsageSummaryRepoProtocol

api_key_header_scheme = APIKeyHeader(name="X-API-Key", auto_error=False)


def get_tenant_repository(
    db: AsyncSession = Depends(get_db),
) -> TenantRepoProtocol:
    """Provide a TenantRepository bound to the current request DB session."""
    return TenantRepository(db)


def get_document_repository(
    db: AsyncSession = Depends(get_db),
) -> DocumentRepository:
    """Provide a DocumentRepository bound to the current request DB session."""
    return DocumentRepository(db)


def get_usage_repository(
    db: AsyncSession = Depends(get_db),
) -> UsageRepository:
    """Provide a UsageRepository bound to the current request DB session."""
    return UsageRepository(db)


def get_tenant_service(
    tenant_repo: TenantRepoProtocol = Depends(get_tenant_repository),
) -> TenantService:
    """Provide TenantService wired to the active TenantRepository."""
    return TenantService(tenant_repo=tenant_repo)


def get_ai_provider_dep(
    settings: Settings = Depends(get_settings),
) -> AIProvider:
    """Provide the configured AIProvider (Gemini or Mock)."""
    return get_ai_provider(settings=settings)


def get_ingestion_service(
    document_repo: DocumentRepoProtocol = Depends(get_document_repository),
    usage_repo: UsageRepoProtocol = Depends(get_usage_repository),
    ai_provider: AIProvider = Depends(get_ai_provider_dep),
    settings: Settings = Depends(get_settings),
) -> IngestionService:
    """Provide IngestionService wired with repositories, AI provider, and settings."""
    return IngestionService(
        document_repo=document_repo,
        usage_repo=usage_repo,
        ai_provider=ai_provider,
        settings=settings,
    )


def get_orchestrator(
    document_repo: RetrievalDocumentRepoProtocol = Depends(get_document_repository),
    usage_repo: WorkflowUsageRepoProtocol = Depends(get_usage_repository),
    ai_provider: AIProvider = Depends(get_ai_provider_dep),
    settings: Settings = Depends(get_settings),
) -> MultiAgentOrchestrator:
    """Provide MultiAgentOrchestrator wired with repositories, AI provider, and settings."""
    return MultiAgentOrchestrator(
        document_repo=document_repo,
        usage_repo=usage_repo,
        ai_provider=ai_provider,
        settings=settings,
    )


def get_usage_service(
    usage_repo: UsageSummaryRepoProtocol = Depends(get_usage_repository),
) -> UsageService:
    """Provide UsageService wired to the active UsageRepository."""
    return UsageService(usage_repo=usage_repo)


async def get_current_tenant(
    x_api_key: str | None = Security(api_key_header_scheme),
    tenant_service: TenantService = Depends(get_tenant_service),
) -> Tenant:
    """Authenticate X-API-Key header and return the active Tenant."""
    return await tenant_service.authenticate_api_key(x_api_key)


def require_admin_secret(
    x_admin_secret: str | None = Header(default=None, alias="X-Admin-Secret"),
    settings: Settings = Depends(get_settings),
) -> None:
    """Enforce X-Admin-Secret when ADMIN_SECRET is configured in the environment."""
    if not settings.admin_secret:
        return
    if not verify_admin_secret(x_admin_secret, settings.admin_secret):
        raise AppError(
            code="FORBIDDEN",
            message="The provided X-Admin-Secret is missing or invalid.",
            status_code=status.HTTP_403_FORBIDDEN,
        )
