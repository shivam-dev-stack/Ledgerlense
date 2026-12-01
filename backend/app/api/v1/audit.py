import logging
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.schemas.anomaly import AuditEventPage, AuditEventType
from app.services.anomaly_detection import AnomalyDetectionPersistenceError
from app.services.audit import list_audit_events

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/audit", tags=["audit"])


@router.get("/events", response_model=AuditEventPage)
def list_audit_events_endpoint(
    db: Annotated[Session, Depends(get_db)],
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
    event_type: AuditEventType | None = None,
    entity_id: UUID | None = None,
) -> AuditEventPage:
    try:
        items, total = list_audit_events(
            db,
            limit=limit,
            offset=offset,
            event_type=event_type,
            entity_id=entity_id,
        )
    except AnomalyDetectionPersistenceError as exc:
        logger.error("Audit event listing failed")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Audit service unavailable",
        ) from exc
    return AuditEventPage(items=items, total=total, limit=limit, offset=offset)
