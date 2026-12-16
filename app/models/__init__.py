"""ORM model registry exported for SQLAlchemy metadata discovery and Alembic."""

from app.models.base import Base
from app.models.document import Document, DocumentChunk, EMBEDDING_DIMENSION
from app.models.tenant import Tenant
from app.models.usage import UsageLog

__all__ = [
    "Base",
    "EMBEDDING_DIMENSION",
    "Tenant",
    "Document",
    "DocumentChunk",
    "UsageLog",
]
