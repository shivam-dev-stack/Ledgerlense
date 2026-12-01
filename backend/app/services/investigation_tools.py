from decimal import Decimal
from itertools import combinations
from typing import Any
from uuid import UUID

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.models import (
    BankTransaction,
    Finding,
    Invoice,
    PaymentAllocation,
    Vendor,
)
from app.schemas.investigation import InvestigationToolName, ToolResult
from app.services.anomaly_detection import (
    AnomalyDetectionPersistenceError,
    get_finding,
)
from app.services.audit import list_finding_evidence
from app.services.reconciliation import (
    get_invoice_payments,
    get_transaction_allocation_status,
)
from app.services.normalization import normalize_invoice_number

MAX_TOOL_TARGETS = 10


class ToolTargets(BaseModel):
    finding_id: UUID
    invoice_ids: list[UUID] = Field(default_factory=list, max_length=MAX_TOOL_TARGETS)
    transaction_ids: list[UUID] = Field(
        default_factory=list, max_length=MAX_TOOL_TARGETS
    )
    vendor_ids: list[UUID] = Field(default_factory=list, max_length=MAX_TOOL_TARGETS)
    allocation_ids: list[UUID] = Field(
        default_factory=list, max_length=MAX_TOOL_TARGETS
    )


def _money(value: Decimal | None) -> str | None:
    return str(value) if value is not None else None


def _finding_details(db: Session, targets: ToolTargets) -> dict[str, Any]:
    finding = get_finding(db, targets.finding_id)
    if finding is None:
        return {"not_found": [str(targets.finding_id)]}
    return {
        "findings": [
            {
                "id": str(finding.id),
                "finding_type": finding.finding_type,
                "severity": finding.severity,
                "status": finding.status,
                "title": finding.title,
                "description": finding.description,
                "rule_id": finding.rule_id,
                "rule_version": finding.rule_version,
                "vendor_id": str(finding.vendor_id) if finding.vendor_id else None,
                "invoice_id": str(finding.invoice_id) if finding.invoice_id else None,
                "bank_transaction_id": (
                    str(finding.bank_transaction_id)
                    if finding.bank_transaction_id
                    else None
                ),
                "evidence_summary": finding.evidence_summary,
            }
        ]
    }


def _finding_evidence(db: Session, targets: ToolTargets) -> dict[str, Any]:
    result = list_finding_evidence(
        db, finding_id=targets.finding_id, limit=100, offset=0
    )
    if result is None:
        return {"not_found": [str(targets.finding_id)]}
    evidence, total = result
    return {
        "total": total,
        "items": [
            {
                "id": str(item.id),
                "evidence_type": item.evidence_type,
                "source_type": item.source_type,
                "source_entity_id": str(item.source_entity_id),
                "description": item.description,
                "source_field": item.source_field,
                "page_number": item.page_number,
                "source_row_number": item.source_row_number,
                "expected_value": item.expected_value,
                "observed_value": item.observed_value,
                "quoted_text": item.quoted_text[:500]
                if item.quoted_text
                else None,
            }
            for item in evidence
        ],
    }


def _invoice_details(db: Session, targets: ToolTargets) -> dict[str, Any]:
    invoices = list(
        db.scalars(
            select(Invoice)
            .where(Invoice.id.in_(targets.invoice_ids))
            .options(selectinload(Invoice.vendor))
        ).all()
    ) if targets.invoice_ids else []
    by_id = {invoice.id: invoice for invoice in invoices}
    return {
        "items": [
            {
                "id": str(invoice.id),
                "invoice_number": invoice.invoice_number,
                "invoice_date": invoice.invoice_date.isoformat(),
                "due_date": invoice.due_date.isoformat()
                if invoice.due_date
                else None,
                "amount": _money(invoice.total_amount),
                "currency": invoice.currency,
                "vendor_id": str(invoice.vendor_id),
                "vendor_name": invoice.vendor.display_name,
                "source_document_id": str(invoice.source_document_id),
                "extraction_id": str(invoice.extraction_id),
            }
            for invoice in invoices
        ],
        "not_found": [
            str(item) for item in targets.invoice_ids if item not in by_id
        ],
    }


def _transaction_details(db: Session, targets: ToolTargets) -> dict[str, Any]:
    transactions = list(
        db.scalars(
            select(BankTransaction).where(
                BankTransaction.id.in_(targets.transaction_ids)
            )
        ).all()
    ) if targets.transaction_ids else []
    by_id = {transaction.id: transaction for transaction in transactions}
    return {
        "items": [
            {
                "id": str(transaction.id),
                "transaction_date": transaction.transaction_date.isoformat(),
                "description": transaction.description,
                "reference_number": transaction.reference_number,
                "direction": transaction.direction,
                "amount": _money(transaction.amount),
                "currency": transaction.currency,
                "source_document_id": str(transaction.source_document_id),
                "extraction_id": str(transaction.extraction_id),
                "source_row_number": transaction.source_row_number,
            }
            for transaction in transactions
        ],
        "not_found": [
            str(item) for item in targets.transaction_ids if item not in by_id
        ],
    }


def _payment_allocations(db: Session, targets: ToolTargets) -> dict[str, Any]:
    items: list[dict[str, Any]] = []
    not_found: list[str] = []
    transaction_statuses: list[dict[str, Any]] = []
    for invoice_id in targets.invoice_ids:
        result = get_invoice_payments(db, invoice_id)
        if result is None:
            not_found.append(str(invoice_id))
            continue
        items.extend(
            {
                "id": str(allocation.id),
                "invoice_id": str(allocation.invoice_id),
                "bank_transaction_id": str(allocation.bank_transaction_id),
                "allocated_amount": _money(allocation.allocated_amount),
                "currency": allocation.currency,
                "allocation_type": allocation.allocation_type,
                "reconciliation_run_id": str(allocation.reconciliation_run_id),
                "created_at": allocation.created_at.isoformat(),
            }
            for allocation in result["allocations"]
        )
    for transaction_id in targets.transaction_ids:
        status = get_transaction_allocation_status(db, transaction_id)
        if status is None:
            not_found.append(str(transaction_id))
        else:
            transaction_statuses.append(
                {
                    key: str(value) if isinstance(value, Decimal) else value
                    for key, value in status.items()
                }
            )
    if targets.allocation_ids:
        allocations = list(
            db.scalars(
                select(PaymentAllocation).where(
                    PaymentAllocation.id.in_(targets.allocation_ids)
                )
            ).all()
        )
        existing_ids = {allocation.id for allocation in allocations}
        not_found.extend(
            str(item) for item in targets.allocation_ids if item not in existing_ids
        )
        items.extend(
            {
                "id": str(allocation.id),
                "invoice_id": str(allocation.invoice_id),
                "bank_transaction_id": str(allocation.bank_transaction_id),
                "allocated_amount": _money(allocation.allocated_amount),
                "currency": allocation.currency,
                "allocation_type": allocation.allocation_type,
                "reconciliation_run_id": str(allocation.reconciliation_run_id),
                "created_at": allocation.created_at.isoformat(),
            }
            for allocation in allocations
        )
    deduped = {item["id"]: item for item in items}
    return {
        "items": list(deduped.values()),
        "transaction_statuses": transaction_statuses,
        "not_found": sorted(set(not_found)),
    }


def _vendor_payment_history(db: Session, targets: ToolTargets) -> dict[str, Any]:
    if not targets.vendor_ids:
        return {"items": [], "not_found": []}
    rows = db.execute(
        select(Vendor.id, PaymentAllocation, BankTransaction)
        .join(Invoice, Invoice.vendor_id == Vendor.id)
        .join(PaymentAllocation, PaymentAllocation.invoice_id == Invoice.id)
        .join(
            BankTransaction,
            BankTransaction.id == PaymentAllocation.bank_transaction_id,
        )
        .where(
            Vendor.id.in_(targets.vendor_ids),
            BankTransaction.direction == "debit",
            PaymentAllocation.currency == BankTransaction.currency,
        )
        .order_by(
            Vendor.id,
            BankTransaction.transaction_date.desc(),
            BankTransaction.id,
        )
        .limit(100)
    ).all()
    items = [
        {
            "vendor_id": str(vendor_id),
            "allocation_id": str(allocation.id),
            "invoice_id": str(allocation.invoice_id),
            "transaction_id": str(transaction.id),
            "transaction_date": transaction.transaction_date.isoformat(),
            "amount": _money(allocation.allocated_amount),
            "currency": allocation.currency,
        }
        for vendor_id, allocation, transaction in rows
    ]
    found_vendors = {UUID(item["vendor_id"]) for item in items}
    return {
        "items": items,
        "vendors_without_history": [
            str(item) for item in targets.vendor_ids if item not in found_vendors
        ],
    }


def _compare_related_transactions(
    db: Session, targets: ToolTargets
) -> dict[str, Any]:
    transactions = list(
        db.scalars(
            select(BankTransaction).where(
                BankTransaction.id.in_(targets.transaction_ids)
            )
        ).all()
    ) if targets.transaction_ids else []
    comparisons: list[dict[str, Any]] = []
    for left, right in combinations(transactions, 2):
        left_reference = normalize_invoice_number(left.reference_number or "")
        right_reference = normalize_invoice_number(right.reference_number or "")
        comparisons.append(
            {
                "left_transaction_id": str(left.id),
                "right_transaction_id": str(right.id),
                "same_amount": left.amount == right.amount,
                "same_currency": left.currency == right.currency,
                "same_direction": left.direction == right.direction,
                "same_normalized_reference": (
                    bool(left_reference) and left_reference == right_reference
                ),
                "date_distance_days": abs(
                    (left.transaction_date - right.transaction_date).days
                ),
            }
        )
    return {"comparisons": comparisons}


_HANDLERS = {
    "get_finding_details": _finding_details,
    "get_finding_evidence": _finding_evidence,
    "get_invoice_details": _invoice_details,
    "get_bank_transaction_details": _transaction_details,
    "get_payment_allocations": _payment_allocations,
    "get_vendor_payment_history": _vendor_payment_history,
    "compare_related_transactions": _compare_related_transactions,
}


def related_tool_targets(
    *,
    finding_id: UUID,
    finding: dict[str, Any],
    evidence: list[dict[str, Any]],
) -> ToolTargets:
    invoice_ids: set[UUID] = set()
    transaction_ids: set[UUID] = set()
    vendor_ids: set[UUID] = set()
    allocation_ids: set[UUID] = set()
    for field_name, target in (
        ("invoice_id", invoice_ids),
        ("bank_transaction_id", transaction_ids),
        ("vendor_id", vendor_ids),
    ):
        value = finding.get(field_name)
        if value:
            target.add(UUID(value))
    for item in evidence:
        source_id = UUID(item["source_entity_id"])
        source_type = item["source_entity_type"]
        if source_type == "invoice":
            invoice_ids.add(source_id)
        elif source_type == "bank_transaction":
            transaction_ids.add(source_id)
        elif source_type == "vendor":
            vendor_ids.add(source_id)
        elif source_type == "payment_allocation":
            allocation_ids.add(source_id)
    for field_name, target in (
        ("invoice_ids", invoice_ids),
        ("transaction_ids", transaction_ids),
        ("vendor_ids", vendor_ids),
        ("allocation_ids", allocation_ids),
    ):
        target_ids = sorted(target, key=str)[:MAX_TOOL_TARGETS]
        if field_name == "invoice_ids":
            invoice_ids = set(target_ids)
        elif field_name == "transaction_ids":
            transaction_ids = set(target_ids)
        elif field_name == "vendor_ids":
            vendor_ids = set(target_ids)
        else:
            allocation_ids = set(target_ids)
    return ToolTargets(
        finding_id=finding_id,
        invoice_ids=sorted(invoice_ids, key=str),
        transaction_ids=sorted(transaction_ids, key=str),
        vendor_ids=sorted(vendor_ids, key=str),
        allocation_ids=sorted(allocation_ids, key=str),
    )


def execute_investigation_tool(
    db: Session,
    *,
    tool_name: InvestigationToolName,
    targets: ToolTargets,
) -> ToolResult:
    handler = _HANDLERS[tool_name]
    data = handler(db, targets)
    record_ids = [
        *targets.invoice_ids,
        *targets.transaction_ids,
        *targets.vendor_ids,
        *targets.allocation_ids,
    ]
    return ToolResult(
        tool_name=tool_name,
        finding_id=targets.finding_id,
        record_ids=sorted(set(record_ids), key=str),
        data=data,
    )
