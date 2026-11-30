import logging
from http import HTTPStatus
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.db.session import get_db
from app.schemas.document import DocumentMetadata, DocumentPage
from app.schemas.extraction import DocumentExtractionMetadata
from app.schemas.financial import DocumentNormalizationResult
from app.services.document_extraction import (
    ExtractionNotFoundError,
    ExtractionPersistenceError,
    InvalidExtractionTransitionError,
    UnsupportedExtractionDocumentError,
    extract_document,
    list_document_extractions,
)
from app.services.document_ingestion import (
    DocumentPersistenceError,
    DuplicateDocumentError,
    InvalidDocumentError,
    UnsupportedDocumentError,
    get_document,
    ingest_document,
    list_documents,
)
from app.services.normalization import (
    InvalidNormalizationTransitionError,
    NormalizationNotFoundError,
    NormalizationPersistenceError,
    UnsupportedNormalizationDocumentError,
    normalize_document,
)
from app.storage.local import DocumentStorage, LocalFileStorage, StorageError

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/documents", tags=["documents"])


def get_document_storage(
    settings: Annotated[Settings, Depends(get_settings)],
) -> DocumentStorage:
    return LocalFileStorage(settings.upload_dir)


@router.post(
    "/{document_id}/normalize",
    response_model=DocumentNormalizationResult,
)
def normalize_document_endpoint(
    document_id: UUID,
    db: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> DocumentNormalizationResult:
    try:
        return normalize_document(
            db,
            document_id=document_id,
            settings=settings,
        )
    except NormalizationNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Document not found",
        ) from exc
    except UnsupportedNormalizationDocumentError as exc:
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail="Document type is not supported for normalization",
        ) from exc
    except InvalidNormalizationTransitionError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Document requires a completed or partial extraction before normalization",
        ) from exc
    except NormalizationPersistenceError as exc:
        logger.error("Document normalization database operation failed")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Document normalization service unavailable",
        ) from exc


@router.post(
    "/{document_id}/extract",
    response_model=DocumentExtractionMetadata,
    status_code=status.HTTP_200_OK,
)
def extract_document_endpoint(
    document_id: UUID,
    db: Annotated[Session, Depends(get_db)],
    storage: Annotated[DocumentStorage, Depends(get_document_storage)],
    settings: Annotated[Settings, Depends(get_settings)],
    force: bool = Query(default=False),
) -> DocumentExtractionMetadata:
    try:
        return extract_document(
            db,
            document_id=document_id,
            storage=storage,
            settings=settings,
            force=force,
        )
    except ExtractionNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Document not found",
        ) from exc
    except UnsupportedExtractionDocumentError as exc:
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail="Document type is not supported for extraction",
        ) from exc
    except InvalidExtractionTransitionError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Document cannot be extracted in its current state",
        ) from exc
    except ExtractionPersistenceError as exc:
        logger.error("Document extraction database operation failed")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Document extraction service unavailable",
        ) from exc


@router.get(
    "/{document_id}/extractions",
    response_model=list[DocumentExtractionMetadata],
)
def list_document_extractions_endpoint(
    document_id: UUID,
    db: Annotated[Session, Depends(get_db)],
) -> list[DocumentExtractionMetadata]:
    try:
        return list_document_extractions(db, document_id=document_id)
    except ExtractionNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Document not found",
        ) from exc
    except ExtractionPersistenceError as exc:
        logger.error("Document extraction history lookup failed")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Document extraction service unavailable",
        ) from exc


@router.post(
    "/upload",
    response_model=DocumentMetadata,
    status_code=status.HTTP_201_CREATED,
)
def upload_document(
    file: Annotated[UploadFile, File()],
    db: Annotated[Session, Depends(get_db)],
    storage: Annotated[DocumentStorage, Depends(get_document_storage)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> DocumentMetadata:
    try:
        content = file.file.read(settings.max_upload_size_bytes + 1)
    except OSError as exc:
        logger.warning("Uploaded file read failed (%s)", type(exc).__name__)
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Unable to read uploaded file",
        ) from exc
    if len(content) > settings.max_upload_size_bytes:
        raise HTTPException(
            status_code=HTTPStatus(413),
            detail="File exceeds the configured upload size limit",
        )
    try:
        return ingest_document(
            filename=file.filename,
            content_type=file.content_type,
            content=content,
            db=db,
            storage=storage,
        )
    except UnsupportedDocumentError as exc:
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail=str(exc),
        ) from exc
    except InvalidDocumentError as exc:
        raise HTTPException(
            status_code=HTTPStatus.UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc
    except DuplicateDocumentError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "duplicate_document",
                "message": "A document with this content has already been uploaded",
                "document_id": str(exc.document_id),
            },
        ) from exc
    except StorageError as exc:
        logger.error("Document storage failed (%s)", type(exc).__name__)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Unable to store document",
        ) from exc
    except DocumentPersistenceError as exc:
        logger.error("Document database operation failed")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Document service unavailable",
        ) from exc


@router.get("", response_model=DocumentPage)
def list_documents_endpoint(
    db: Annotated[Session, Depends(get_db)],
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> DocumentPage:
    try:
        items, total = list_documents(db, limit=limit, offset=offset)
    except DocumentPersistenceError as exc:
        logger.error("Document listing failed")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Document service unavailable",
        ) from exc
    return DocumentPage(items=items, total=total, limit=limit, offset=offset)


@router.get("/{document_id}", response_model=DocumentMetadata)
def get_document_endpoint(
    document_id: UUID,
    db: Annotated[Session, Depends(get_db)],
) -> DocumentMetadata:
    try:
        document = get_document(db, document_id)
    except DocumentPersistenceError as exc:
        logger.error("Document lookup failed")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Document service unavailable",
        ) from exc
    if document is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Document not found",
        )
    return document
