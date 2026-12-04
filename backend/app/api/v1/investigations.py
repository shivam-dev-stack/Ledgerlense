import logging
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.db.session import get_db
from app.integrations.gemini_investigation import GeminiInvestigationProvider
from app.schemas.investigation import (
    InvestigationCreate,
    InvestigationPage,
    InvestigationRead,
    InvestigationReportDocument,
    InvestigationReportResponse,
    InvestigationStatus,
)
from app.services.investigation_reports import (
    InvestigationReportNotFoundError,
    InvestigationReportNotReadyError,
    InvestigationReportPersistenceError,
    get_or_create_investigation_report,
)
from app.services.investigations import (
    InvestigationConflictError,
    InvestigationInputError,
    InvestigationNotFoundError,
    InvestigationPersistenceError,
    create_investigation,
    get_investigation,
    list_investigations,
    retry_investigation,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/investigations", tags=["investigations"])


def get_investigation_provider(
    settings: Annotated[Settings, Depends(get_settings)],
) -> GeminiInvestigationProvider:
    return GeminiInvestigationProvider(settings)


@router.post(
    "",
    response_model=InvestigationRead,
    status_code=status.HTTP_201_CREATED,
)
def create_investigation_endpoint(
    request: InvestigationCreate,
    db: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
    provider: Annotated[
        GeminiInvestigationProvider, Depends(get_investigation_provider)
    ],
) -> InvestigationRead:
    try:
        investigation = create_investigation(
            db, request=request, settings=settings, provider=provider
        )
    except InvestigationInputError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc
    except InvestigationNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="One or more requested findings were not found",
        ) from exc
    except InvestigationPersistenceError as exc:
        logger.error("Investigation persistence failed")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Investigation service unavailable",
        ) from exc
    return InvestigationRead.model_validate(investigation)


@router.get("", response_model=InvestigationPage)
def list_investigations_endpoint(
    db: Annotated[Session, Depends(get_db)],
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
    investigation_status: Annotated[
        InvestigationStatus | None, Query(alias="status")
    ] = None,
) -> InvestigationPage:
    try:
        items, total = list_investigations(
            db, limit=limit, offset=offset, status=investigation_status
        )
    except InvestigationPersistenceError as exc:
        logger.error("Investigation listing failed")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Investigation service unavailable",
        ) from exc
    return InvestigationPage(items=items, total=total, limit=limit, offset=offset)


@router.post(
    "/{investigation_id}/retry",
    response_model=InvestigationRead,
)
def retry_investigation_endpoint(
    investigation_id: UUID,
    db: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
    provider: Annotated[
        GeminiInvestigationProvider, Depends(get_investigation_provider)
    ],
) -> InvestigationRead:
    try:
        investigation = retry_investigation(
            db,
            investigation_id=investigation_id,
            settings=settings,
            provider=provider,
        )
    except InvestigationNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Investigation not found",
        ) from exc
    except InvestigationConflictError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc
    except InvestigationInputError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc
    except InvestigationPersistenceError as exc:
        logger.error("Investigation retry persistence failed")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Investigation service unavailable",
        ) from exc
    return InvestigationRead.model_validate(investigation)


@router.get("/{investigation_id}", response_model=InvestigationRead)
def get_investigation_endpoint(
    investigation_id: UUID,
    db: Annotated[Session, Depends(get_db)],
) -> InvestigationRead:
    try:
        investigation = get_investigation(db, investigation_id)
    except InvestigationPersistenceError as exc:
        logger.error("Investigation lookup failed")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Investigation service unavailable",
        ) from exc
    if investigation is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Investigation not found",
        )
    return InvestigationRead.model_validate(investigation)


@router.get(
    "/{investigation_id}/report",
    response_model=InvestigationReportResponse,
)
def get_investigation_report_endpoint(
    investigation_id: UUID,
    db: Annotated[Session, Depends(get_db)],
) -> InvestigationReportResponse:
    try:
        report_version = get_or_create_investigation_report(db, investigation_id)
        investigation = get_investigation(db, investigation_id)
    except InvestigationReportNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Investigation not found",
        ) from exc
    except InvestigationReportNotReadyError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A report is available only for completed investigations",
        ) from exc
    except (
        InvestigationReportPersistenceError,
        InvestigationPersistenceError,
    ) as exc:
        logger.error("Investigation report retrieval failed")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Investigation report service unavailable",
        ) from exc
    if investigation is None:
        logger.error("Persisted investigation missing after report retrieval")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Investigation report service unavailable",
        )
    return InvestigationReportResponse(
        investigation_id=investigation.id,
        status=investigation.status,
        report=InvestigationReportDocument.model_validate(
            report_version.structured_report
        ),
        error_summary=investigation.error_summary,
        completed_at=investigation.completed_at,
    )


@router.get(
    "/{investigation_id}/report/markdown",
    response_class=Response,
)
def get_investigation_report_markdown_endpoint(
    investigation_id: UUID,
    db: Annotated[Session, Depends(get_db)],
) -> Response:
    try:
        report_version = get_or_create_investigation_report(db, investigation_id)
    except InvestigationReportNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Investigation not found",
        ) from exc
    except InvestigationReportNotReadyError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A report is available only for completed investigations",
        ) from exc
    except InvestigationReportPersistenceError as exc:
        logger.error("Investigation Markdown report retrieval failed")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Investigation report service unavailable",
        ) from exc
    return Response(
        content=report_version.markdown,
        media_type="text/markdown",
        headers={
            "Content-Disposition": (
                f'attachment; filename="investigation-{investigation_id}.md"'
            )
        },
    )
