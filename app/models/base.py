"""SQLAlchemy declarative base for DocuMesh ORM models."""

from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    """Base declarative class shared by all ORM models."""
