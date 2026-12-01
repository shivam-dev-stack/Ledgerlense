from datetime import date, datetime
from decimal import Decimal
from typing import TYPE_CHECKING
from uuid import UUID, uuid4

from sqlalchemy import (
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Numeric,
    String,
    Uuid,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base

if TYPE_CHECKING:
    from app.models.invoice_item import InvoiceItem
    from app.models.reconciliation import PaymentAllocation
    from app.models.vendor import Vendor


class Invoice(Base):
    __tablename__ = "invoices"
    __table_args__ = (
        CheckConstraint(
            "length(trim(invoice_number)) > 0",
            name="ck_invoices_invoice_number_nonempty",
        ),
        CheckConstraint("subtotal IS NULL OR subtotal >= 0", name="ck_invoices_subtotal_nonnegative"),
        CheckConstraint("tax_amount IS NULL OR tax_amount >= 0", name="ck_invoices_tax_nonnegative"),
        CheckConstraint("total_amount >= 0", name="ck_invoices_total_nonnegative"),
        UniqueConstraint("extraction_id", name="uq_invoices_extraction"),
        Index(
            "ix_invoices_duplicate_candidate",
            "vendor_id",
            "invoice_number",
            "currency",
        ),
        Index("ix_invoices_invoice_date", "invoice_date"),
        Index("ix_invoices_source_document", "source_document_id"),
    )

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid4
    )
    vendor_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("vendors.id", ondelete="RESTRICT"),
        nullable=False,
    )
    invoice_number: Mapped[str] = mapped_column(String(255), nullable=False)
    invoice_date: Mapped[date] = mapped_column(Date, nullable=False)
    due_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    subtotal: Mapped[Decimal | None] = mapped_column(
        Numeric(18, 2), nullable=True
    )
    tax_amount: Mapped[Decimal | None] = mapped_column(
        Numeric(18, 2), nullable=True
    )
    total_amount: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    source_document_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("documents.id", ondelete="RESTRICT"),
        nullable=False,
    )
    extraction_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("document_extractions.id", ondelete="RESTRICT"),
        nullable=False,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )
    vendor: Mapped["Vendor"] = relationship(back_populates="invoices")
    items: Mapped[list["InvoiceItem"]] = relationship(back_populates="invoice")
    allocations: Mapped[list["PaymentAllocation"]] = relationship(
        back_populates="invoice"
    )
