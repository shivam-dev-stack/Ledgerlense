import logging
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.schemas.anomaly import (
    AnomalyDetectionRequest,
    AnomalyDetectionRunPage,
    AnomalyDetectionRunRead,
    FindingEvidencePage,
    FindingPage,
    FindingRead,
    FindingSeverity,
    FindingStatus,
    FindingStatusUpdate,
    FindingType,
)
from app.services.anomaly_detection import (
    AnomalyDetectionConflictError,
    AnomalyDetectionPersistenceError,
    get_finding,
    list_anomaly_detection_runs,
    list_findings,
    run_anomaly_detection,
    update_finding_status,
)
from app.services.audit import list_finding_evidence

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/anomalies", tags=["anomalies"])


@router.post(
    "/detect",
    response_model=AnomalyDetectionRunRead,
    status_code=status.HTTP_201_CREATED,
)
def detect_anomalies_endpoint(
    db: Annotated[Session, Depends(get_db)],
    request: AnomalyDetectionRequest | None = None,
) -> AnomalyDetectionRunRead:
    try:
        run = run_anomaly_detection(db, request)
    except AnomalyDetectionPersistenceError as exc:
        logger.error("Anomaly detection run failed")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Anomaly detection service unavailable",
        ) from exc
    return AnomalyDetectionRunRead.model_validate(run)


@router.get("/runs", response_model=AnomalyDetectionRunPage)
def list_anomaly_detection_runs_endpoint(
    db: Annotated[Session, Depends(get_db)],
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> AnomalyDetectionRunPage:
    try:
        items, total = list_anomaly_detection_runs(
            db, limit=limit, offset=offset
        )
    except AnomalyDetectionPersistenceError as exc:
        logger.error("Anomaly detection run listing failed")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Anomaly detection service unavailable",
        ) from exc
    return AnomalyDetectionRunPage(
        items=items,
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("", response_model=FindingPage)
def list_findings_endpoint(
    db: Annotated[Session, Depends(get_db)],
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
    finding_type: FindingType | None = None,
    severity: FindingSeverity | None = None,
    finding_status: Annotated[
        FindingStatus | None, Query(alias="status")
    ] = None,
    vendor_id: UUID | None = None,
) -> FindingPage:
    try:
        items, total = list_findings(
            db,
            limit=limit,
            offset=offset,
            finding_type=finding_type,
            severity=severity,
            status=finding_status,
            vendor_id=vendor_id,
        )
    except AnomalyDetectionPersistenceError as exc:
        logger.error("Finding listing failed")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Anomaly detection service unavailable",
        ) from exc
    return FindingPage(items=items, total=total, limit=limit, offset=offset)


@router.get("/{finding_id}", response_model=FindingRead)
def get_finding_endpoint(
    finding_id: UUID,
    db: Annotated[Session, Depends(get_db)],
) -> FindingRead:
    try:
        finding = get_finding(db, finding_id)
    except AnomalyDetectionPersistenceError as exc:
        logger.error("Finding lookup failed")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Anomaly detection service unavailable",
        ) from exc
    if finding is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Finding not found",
        )
    return FindingRead.model_validate(finding)


@router.get(
    "/{finding_id}/evidence",
    response_model=FindingEvidencePage,
)
def list_finding_evidence_endpoint(
    finding_id: UUID,
    db: Annotated[Session, Depends(get_db)],
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> FindingEvidencePage:
    try:
        result = list_finding_evidence(
            db, finding_id=finding_id, limit=limit, offset=offset
        )
    except AnomalyDetectionPersistenceError as exc:
        logger.error("Finding evidence listing failed")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Evidence service unavailable",
        ) from exc
    if result is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Finding not found",
        )
    items, total = result
    return FindingEvidencePage(
        items=items, total=total, limit=limit, offset=offset
    )


@router.patch("/{finding_id}/status", response_model=FindingRead)
def update_finding_status_endpoint(
    finding_id: UUID,
    request: FindingStatusUpdate,
    db: Annotated[Session, Depends(get_db)],
) -> FindingRead:
    try:
        finding = update_finding_status(
            db, finding_id=finding_id, request=request
        )
    except AnomalyDetectionConflictError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc
    except AnomalyDetectionPersistenceError as exc:
        logger.error("Finding status update failed")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Anomaly detection service unavailable",
        ) from exc
    if finding is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Finding not found",
        )
    return FindingRead.model_validate(finding)
