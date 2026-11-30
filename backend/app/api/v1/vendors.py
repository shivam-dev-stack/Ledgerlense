import logging
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.schemas.financial import VendorPage
from app.services.canonical_records import (
    CanonicalRecordPersistenceError,
    list_vendors,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/vendors", tags=["vendors"])


@router.get("", response_model=VendorPage)
def list_vendors_endpoint(
    db: Annotated[Session, Depends(get_db)],
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> VendorPage:
    try:
        items, total = list_vendors(db, limit=limit, offset=offset)
    except CanonicalRecordPersistenceError as exc:
        logger.error("Vendor listing failed")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Vendor service unavailable",
        ) from exc
    return VendorPage(items=items, total=total, limit=limit, offset=offset)
