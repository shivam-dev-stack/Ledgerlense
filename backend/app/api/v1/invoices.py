import logging
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.schemas.financial import InvoicePage, InvoiceRead
from app.schemas.reconciliation import InvoicePaymentRead
from app.services.canonical_records import (
    CanonicalRecordPersistenceError,
    get_invoice,
    list_invoices,
)
from app.services.reconciliation import (
    ReconciliationPersistenceError,
    get_invoice_payments,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/invoices", tags=["invoices"])


@router.get("/{invoice_id}/payments", response_model=InvoicePaymentRead)
def get_invoice_payments_endpoint(
    invoice_id: UUID,
    db: Annotated[Session, Depends(get_db)],
) -> InvoicePaymentRead:
    try:
        payments = get_invoice_payments(db, invoice_id)
    except ReconciliationPersistenceError as exc:
        logger.error("Invoice payment lookup failed")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Reconciliation service unavailable",
        ) from exc
    if payments is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Invoice not found",
        )
    return InvoicePaymentRead.model_validate(payments)


@router.get("", response_model=InvoicePage)
def list_invoices_endpoint(
    db: Annotated[Session, Depends(get_db)],
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
    vendor_id: UUID | None = None,
    invoice_number: Annotated[str | None, Query(min_length=1, max_length=255)] = None,
    currency: Annotated[str | None, Query(min_length=3, max_length=3)] = None,
    source_document_id: UUID | None = None,
) -> InvoicePage:
    try:
        items, total = list_invoices(
            db,
            limit=limit,
            offset=offset,
            vendor_id=vendor_id,
            invoice_number=invoice_number,
            currency=currency,
            source_document_id=source_document_id,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc
    except CanonicalRecordPersistenceError as exc:
        logger.error("Invoice listing failed")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Invoice service unavailable",
        ) from exc
    return InvoicePage(items=items, total=total, limit=limit, offset=offset)


@router.get("/{invoice_id}", response_model=InvoiceRead)
def get_invoice_endpoint(
    invoice_id: UUID,
    db: Annotated[Session, Depends(get_db)],
) -> InvoiceRead:
    try:
        invoice = get_invoice(db, invoice_id)
    except CanonicalRecordPersistenceError as exc:
        logger.error("Invoice lookup failed")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Invoice service unavailable",
        ) from exc
    if invoice is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Invoice not found",
        )
    return InvoiceRead.model_validate(invoice)
