"""Document ingestion, listing, and deletion API router (tenant-isolated)."""

import json
import uuid

from fastapi import APIRouter, Depends, Request, status
from pydantic import ValidationError
from starlette.datastructures import UploadFile

from app.api.deps import get_current_tenant, get_ingestion_service
from app.core.exceptions import AppError
from app.models.tenant import Tenant
from app.schemas.document import (
    DocumentDeleteResponse,
    DocumentIngestResponse,
    DocumentIngestTextRequest,
    DocumentListResponse,
    DocumentSummary,
)
from app.services.ingestion_service import IngestionService

router = APIRouter(prefix="/documents", tags=["Documents"])

_INGEST_OPENAPI_EXTRA = {
    "requestBody": {
        "required": True,
        "content": {
            "application/json": {
                "schema": DocumentIngestTextRequest.model_json_schema(),
            },
            "multipart/form-data": {
                "schema": {
                    "type": "object",
                    "properties": {
                        "file": {
                            "type": "string",
                            "format": "binary",
                            "description": "Upload a .pdf, .md, or .txt file (max 2MB).",
                        },
                        "filename": {
                            "type": "string",
                            "description": "Filename when submitting raw text via form fields.",
                        },
                        "content": {
                            "type": "string",
                            "description": "Raw text/Markdown content when not uploading a file.",
                        },
                    },
                }
            },
        },
    }
}


@router.post(
    "/ingest",
    response_model=DocumentIngestResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Ingest a document via file upload (.pdf, .md, .txt) or raw text",
    openapi_extra=_INGEST_OPENAPI_EXTRA,
)
async def ingest_document(
    request: Request,
    current_tenant: Tenant = Depends(get_current_tenant),
    ingestion_service: IngestionService = Depends(get_ingestion_service),
) -> DocumentIngestResponse:
    """Ingest a multipart file or raw text payload scoped to the authenticated tenant."""
    content_type = (request.headers.get("content-type") or "").lower()

    if content_type.startswith("multipart/form-data"):
        form = await request.form()
        uploaded = form.get("file")

        if isinstance(uploaded, UploadFile):
            file_bytes = await uploaded.read()
            document = await ingestion_service.ingest_file(
                tenant_id=current_tenant.id,
                filename=uploaded.filename or "",
                data=file_bytes,
                declared_content_type=uploaded.content_type,
            )
        else:
            raw_filename = form.get("filename")
            raw_content = form.get("content")
            if not isinstance(raw_filename, str) or not isinstance(raw_content, str):
                raise AppError(
                    code="BAD_REQUEST",
                    message=(
                        "Multipart request must provide either a 'file' upload or "
                        "both 'filename' and 'content' form fields."
                    ),
                    status_code=status.HTTP_400_BAD_REQUEST,
                )
            payload = _validate_text_payload(
                {"filename": raw_filename, "content": raw_content}
            )
            document = await ingestion_service.ingest_raw_text(
                tenant_id=current_tenant.id,
                filename=payload.filename,
                content=payload.content,
            )
    elif content_type.startswith("application/json"):
        try:
            raw_body = await request.json()
        except json.JSONDecodeError as exc:
            raise AppError(
                code="BAD_REQUEST",
                message=f"Malformed JSON payload: {exc.msg}",
                status_code=status.HTTP_400_BAD_REQUEST,
            ) from exc

        payload = _validate_text_payload(raw_body)
        document = await ingestion_service.ingest_raw_text(
            tenant_id=current_tenant.id,
            filename=payload.filename,
            content=payload.content,
        )
    else:
        raise AppError(
            code="BAD_REQUEST",
            message=(
                "Unsupported Content-Type. Send application/json or multipart/form-data."
            ),
            status_code=status.HTTP_400_BAD_REQUEST,
        )

    return DocumentIngestResponse(
        document_id=document.id,
        filename=document.filename,
        content_type=document.content_type,
        chunk_count=document.chunk_count,
        status=document.status,
    )


@router.get(
    "",
    response_model=DocumentListResponse,
    summary="List documents owned by the authenticated tenant",
)
async def list_documents(
    current_tenant: Tenant = Depends(get_current_tenant),
    ingestion_service: IngestionService = Depends(get_ingestion_service),
) -> DocumentListResponse:
    """Return all indexed documents strictly belonging to current_tenant."""
    documents = await ingestion_service.list_documents(tenant_id=current_tenant.id)
    summaries = [
        DocumentSummary(
            document_id=doc.id,
            filename=doc.filename,
            content_type=doc.content_type,
            chunk_count=doc.chunk_count,
            status=doc.status,
            created_at=doc.created_at,
        )
        for doc in documents
    ]
    return DocumentListResponse(documents=summaries, total=len(summaries))


@router.delete(
    "/{document_id}",
    response_model=DocumentDeleteResponse,
    summary="Delete a document owned by the authenticated tenant",
)
async def delete_document(
    document_id: uuid.UUID,
    current_tenant: Tenant = Depends(get_current_tenant),
    ingestion_service: IngestionService = Depends(get_ingestion_service),
) -> DocumentDeleteResponse:
    """Delete a tenant-owned document and cascade-delete all of its chunks."""
    await ingestion_service.delete_document(
        tenant_id=current_tenant.id,
        document_id=document_id,
    )
    return DocumentDeleteResponse(document_id=document_id, deleted=True)


def _validate_text_payload(raw_data: object) -> DocumentIngestTextRequest:
    """Validate raw text payload into DocumentIngestTextRequest or raise 422 AppError."""
    try:
        return DocumentIngestTextRequest.model_validate(raw_data)
    except ValidationError as exc:
        messages = [
            f"{'.'.join(str(part) for part in err.get('loc', ()))}: {err.get('msg')}"
            for err in exc.errors()
        ]
        raise AppError(
            code="VALIDATION_ERROR",
            message="; ".join(messages) if messages else "Invalid ingestion payload.",
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        ) from exc
