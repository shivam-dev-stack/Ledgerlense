import logging
from datetime import date
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.schemas.financial import BankTransactionPage, BankTransactionRead
from app.services.canonical_records import (
    CanonicalRecordPersistenceError,
    get_transaction,
    list_transactions,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/transactions", tags=["transactions"])


@router.get("", response_model=BankTransactionPage)
def list_transactions_endpoint(
    db: Annotated[Session, Depends(get_db)],
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
    direction: Literal["debit", "credit"] | None = None,
    currency: Annotated[str | None, Query(min_length=3, max_length=3)] = None,
    date_from: date | None = None,
    date_to: date | None = None,
    source_document_id: UUID | None = None,
) -> BankTransactionPage:
    if date_from is not None and date_to is not None and date_from > date_to:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="date_from must not be after date_to",
        )
    try:
        items, total = list_transactions(
            db,
            limit=limit,
            offset=offset,
            direction=direction,
            currency=currency,
            date_from=date_from,
            date_to=date_to,
            source_document_id=source_document_id,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc
    except CanonicalRecordPersistenceError as exc:
        logger.error("Transaction listing failed")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Transaction service unavailable",
        ) from exc
    return BankTransactionPage(
        items=items,
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/{transaction_id}", response_model=BankTransactionRead)
def get_transaction_endpoint(
    transaction_id: UUID,
    db: Annotated[Session, Depends(get_db)],
) -> BankTransactionRead:
    try:
        transaction = get_transaction(db, transaction_id)
    except CanonicalRecordPersistenceError as exc:
        logger.error("Transaction lookup failed")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Transaction service unavailable",
        ) from exc
    if transaction is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Transaction not found",
        )
    return BankTransactionRead.model_validate(transaction)
