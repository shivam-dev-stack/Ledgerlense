from datetime import date
from typing import Literal
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, selectinload

from app.models import BankTransaction, Invoice, Vendor
from app.services.normalization import normalize_currency, normalize_invoice_number

Direction = Literal["debit", "credit"]


class CanonicalRecordPersistenceError(Exception):
    pass


def list_invoices(
    db: Session,
    *,
    limit: int,
    offset: int,
    vendor_id: UUID | None = None,
    invoice_number: str | None = None,
    currency: str | None = None,
    source_document_id: UUID | None = None,
) -> tuple[list[Invoice], int]:
    filters = []
    try:
        if vendor_id is not None:
            filters.append(Invoice.vendor_id == vendor_id)
        if invoice_number is not None:
            filters.append(
                Invoice.invoice_number == normalize_invoice_number(invoice_number)
            )
        if currency is not None:
            filters.append(Invoice.currency == normalize_currency(currency))
        if source_document_id is not None:
            filters.append(Invoice.source_document_id == source_document_id)
        total = db.scalar(
            select(func.count()).select_from(Invoice).where(*filters)
        )
        items = list(
            db.scalars(
                select(Invoice)
                .options(
                    selectinload(Invoice.vendor),
                    selectinload(Invoice.items),
                )
                .where(*filters)
                .order_by(Invoice.invoice_date.desc(), Invoice.id)
                .limit(limit)
                .offset(offset)
            ).all()
        )
        return items, total or 0
    except SQLAlchemyError as exc:
        raise CanonicalRecordPersistenceError from exc


def get_invoice(db: Session, invoice_id: UUID) -> Invoice | None:
    try:
        return db.scalar(
            select(Invoice)
            .options(
                selectinload(Invoice.vendor),
                selectinload(Invoice.items),
            )
            .where(Invoice.id == invoice_id)
        )
    except SQLAlchemyError as exc:
        raise CanonicalRecordPersistenceError from exc


def list_transactions(
    db: Session,
    *,
    limit: int,
    offset: int,
    direction: Direction | None = None,
    currency: str | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    source_document_id: UUID | None = None,
) -> tuple[list[BankTransaction], int]:
    filters = []
    try:
        if direction is not None:
            filters.append(BankTransaction.direction == direction)
        if currency is not None:
            filters.append(BankTransaction.currency == normalize_currency(currency))
        if date_from is not None:
            filters.append(BankTransaction.transaction_date >= date_from)
        if date_to is not None:
            filters.append(BankTransaction.transaction_date <= date_to)
        if source_document_id is not None:
            filters.append(BankTransaction.source_document_id == source_document_id)
        total = db.scalar(
            select(func.count()).select_from(BankTransaction).where(*filters)
        )
        items = list(
            db.scalars(
                select(BankTransaction)
                .where(*filters)
                .order_by(
                    BankTransaction.transaction_date.desc(),
                    BankTransaction.source_row_number,
                    BankTransaction.id,
                )
                .limit(limit)
                .offset(offset)
            ).all()
        )
        return items, total or 0
    except SQLAlchemyError as exc:
        raise CanonicalRecordPersistenceError from exc


def get_transaction(
    db: Session, transaction_id: UUID
) -> BankTransaction | None:
    try:
        return db.get(BankTransaction, transaction_id)
    except SQLAlchemyError as exc:
        raise CanonicalRecordPersistenceError from exc


def list_vendors(
    db: Session, *, limit: int, offset: int
) -> tuple[list[Vendor], int]:
    try:
        total = db.scalar(select(func.count()).select_from(Vendor))
        items = list(
            db.scalars(
                select(Vendor)
                .order_by(Vendor.normalized_name, Vendor.id)
                .limit(limit)
                .offset(offset)
            ).all()
        )
        return items, total or 0
    except SQLAlchemyError as exc:
        raise CanonicalRecordPersistenceError from exc
