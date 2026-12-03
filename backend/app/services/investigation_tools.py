from decimal import Decimal
from itertools import combinations
from typing import Any
from uuid import UUID

from pydantic import BaseModel, Field
from sqlalchemy import or_, select
from sqlalchemy.orm import Session, selectinload

from app.models import (
    BankTransaction,
    Finding,
    Invoice,
    PaymentAllocation,
    ReconciliationCandidate,
    ReconciliationRun,
    Vendor,
)
from app.schemas.investigation import InvestigationToolName, ToolResult
from app.services.anomaly_detection import (
    AnomalyDetectionPersistenceError,
    get_finding,
)
from app.services.audit import list_finding_evidence
from app.services.reconciliation import (
    get_transaction_allocation_status,
)
from app.services.normalization import normalize_invoice_number

MAX_TOOL_TARGETS = 10
MAX_CONTEXT_RECORDS = 25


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
    reconciliation_run_ids: list[UUID] = Field(
        default_factory=list, max_length=MAX_TOOL_TARGETS
    )
    reconciliation_candidate_ids: list[UUID] = Field(
        default_factory=list, max_length=MAX_TOOL_TARGETS
    )
    evidence_items: list[dict[str, Any]] | None = Field(default=None, max_length=500)
    finding_data: dict[str, Any] | None = None


def _money(value: Decimal | None) -> str | None:
    return str(value) if value is not None else None


def _finding_details(db: Session, targets: ToolTargets) -> dict[str, Any]:
    if targets.finding_data is not None:
        return {"findings": [targets.finding_data]}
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
    if targets.evidence_items is not None:
        return {
            "total": len(targets.evidence_items),
            "items": [
                {
                    "id": item["id"],
                    "evidence_type": item["evidence_type"],
                    "source_type": item["source_entity_type"],
                    "source_entity_id": item["source_entity_id"],
                    "description": item["description"],
                    "source_field": item["source_field"],
                    "page_number": item["page_number"],
                    "source_row_number": item["source_row_number"],
                    "expected_value": item["expected_value"],
                    "observed_value": item["observed_value"],
                    "quoted_text": item["quoted_text"],
                }
                for item in targets.evidence_items
            ],
        }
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
            .order_by(Invoice.id)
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
            ).order_by(BankTransaction.id)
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
    allocation_result = _allocation_records(db, targets)
    items = allocation_result["items"]
    not_found = list(allocation_result["not_found"])
    transaction_statuses: list[dict[str, Any]] = []
    existing_invoice_ids = set(
        db.scalars(
            select(Invoice.id).where(Invoice.id.in_(targets.invoice_ids))
        ).all()
    ) if targets.invoice_ids else set()
    not_found.extend(
        str(invoice_id)
        for invoice_id in targets.invoice_ids
        if invoice_id not in existing_invoice_ids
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
    return {
        "items": items,
        "transaction_statuses": transaction_statuses,
        "not_found": sorted(set(not_found)),
    }


def _allocation_records(db: Session, targets: ToolTargets) -> dict[str, Any]:
    filters = []
    if targets.invoice_ids:
        filters.append(PaymentAllocation.invoice_id.in_(targets.invoice_ids))
    if targets.transaction_ids:
        filters.append(
            PaymentAllocation.bank_transaction_id.in_(targets.transaction_ids)
        )
    if targets.reconciliation_run_ids:
        filters.append(
            PaymentAllocation.reconciliation_run_id.in_(
                targets.reconciliation_run_ids
            )
        )
    if targets.allocation_ids:
        filters.append(PaymentAllocation.id.in_(targets.allocation_ids))
    allocations = (
        list(
            db.scalars(
                select(PaymentAllocation)
                .where(or_(*filters))
                .order_by(PaymentAllocation.created_at, PaymentAllocation.id)
                .limit(MAX_CONTEXT_RECORDS)
            ).all()
        )
        if filters
        else []
    )
    found_ids = {item.id for item in allocations}
    return {
        "items": [
            {
                "id": str(item.id),
                "invoice_id": str(item.invoice_id),
                "bank_transaction_id": str(item.bank_transaction_id),
                "allocated_amount": _money(item.allocated_amount),
                "currency": item.currency,
                "allocation_type": item.allocation_type,
                "reconciliation_run_id": str(item.reconciliation_run_id),
                "created_at": item.created_at.isoformat(),
            }
            for item in allocations
        ],
        "not_found": [
            str(item)
            for item in targets.allocation_ids
            if item not in found_ids
        ],
    }


def _reconciliation_records(
    db: Session,
    targets: ToolTargets,
    *,
    additional_run_ids: set[UUID] | None = None,
) -> dict[str, Any]:
    entity_filters = []
    if targets.reconciliation_candidate_ids:
        entity_filters.append(
            ReconciliationCandidate.id.in_(targets.reconciliation_candidate_ids)
        )
    if targets.invoice_ids:
        entity_filters.append(
            ReconciliationCandidate.invoice_id.in_(targets.invoice_ids)
        )
    if targets.transaction_ids:
        entity_filters.append(
            ReconciliationCandidate.bank_transaction_id.in_(targets.transaction_ids)
        )
    filters = entity_filters
    if not filters and targets.reconciliation_run_ids:
        filters.append(
            ReconciliationCandidate.reconciliation_run_id.in_(
                targets.reconciliation_run_ids
            )
        )
    candidates = (
        list(
            db.scalars(
                select(ReconciliationCandidate)
                .where(or_(*filters))
                .order_by(
                    ReconciliationCandidate.created_at.desc(),
                    ReconciliationCandidate.id,
                )
                .limit(MAX_CONTEXT_RECORDS)
            ).all()
        )
        if filters
        else []
    )
    run_ids = {
        *targets.reconciliation_run_ids,
        *(item.reconciliation_run_id for item in candidates),
        *(additional_run_ids or set()),
    }
    runs = (
        list(
            db.scalars(
                select(ReconciliationRun)
                .where(ReconciliationRun.id.in_(run_ids))
                .order_by(ReconciliationRun.started_at.desc(), ReconciliationRun.id)
                .limit(MAX_CONTEXT_RECORDS)
            ).all()
        )
        if run_ids
        else []
    )
    return {
        "runs": [
            {
                "id": str(run.id),
                "status": run.status,
                "started_at": run.started_at.isoformat(),
                "completed_at": (
                    run.completed_at.isoformat() if run.completed_at else None
                ),
                "algorithm_version": run.algorithm_version,
                "summary": run.summary,
            }
            for run in runs
        ],
        "candidates": [
            {
                "id": str(candidate.id),
                "reconciliation_run_id": str(candidate.reconciliation_run_id),
                "candidate_key": candidate.candidate_key,
                "invoice_id": (
                    str(candidate.invoice_id) if candidate.invoice_id else None
                ),
                "bank_transaction_id": str(candidate.bank_transaction_id),
                "proposed_amount": _money(candidate.proposed_amount),
                "currency": candidate.currency,
                "matching_reasons": candidate.matching_reasons,
                "matching_rule": candidate.matching_rule,
                "matching_score": candidate.matching_score,
                "ambiguity_warnings": candidate.ambiguity_warnings,
                "status": candidate.status,
                "created_at": candidate.created_at.isoformat(),
            }
            for candidate in candidates
        ],
        "not_found": [
            str(item)
            for item in targets.reconciliation_candidate_ids
            if item not in {candidate.id for candidate in candidates}
        ],
    }


def _include_related_records(
    targets: ToolTargets,
    *,
    allocations: list[dict[str, Any]] | None = None,
    candidates: list[dict[str, Any]] | None = None,
) -> ToolTargets:
    invoice_ids = [
        UUID(item["invoice_id"])
        for item in [*(allocations or []), *(candidates or [])]
        if item.get("invoice_id")
    ]
    transaction_ids = [
        UUID(item["bank_transaction_id"])
        for item in [*(allocations or []), *(candidates or [])]
        if item.get("bank_transaction_id")
    ]
    candidate_ids = [
        UUID(item["id"]) for item in (candidates or []) if item.get("id")
    ]

    def merge(existing: list[UUID], additional: list[UUID]) -> list[UUID]:
        return list(dict.fromkeys([*existing, *sorted(additional, key=str)]))[
            :MAX_TOOL_TARGETS
        ]

    return targets.model_copy(
        update={
            "invoice_ids": merge(targets.invoice_ids, invoice_ids),
            "transaction_ids": merge(targets.transaction_ids, transaction_ids),
            "reconciliation_candidate_ids": merge(
                targets.reconciliation_candidate_ids, candidate_ids
            ),
        }
    )


def _financial_record_context(
    db: Session, targets: ToolTargets
) -> dict[str, Any]:
    if targets.vendor_ids:
        vendor_invoice_ids = list(
            db.scalars(
                select(Invoice.id)
                .where(Invoice.vendor_id.in_(targets.vendor_ids))
                .order_by(Invoice.invoice_date.desc(), Invoice.id)
                .limit(MAX_TOOL_TARGETS)
            ).all()
        )
        targets = targets.model_copy(
            update={
                "invoice_ids": list(
                    dict.fromkeys(
                        [*targets.invoice_ids, *vendor_invoice_ids]
                    )
                )[:MAX_TOOL_TARGETS]
            }
        )
    allocations = _allocation_records(db, targets)
    targets = _include_related_records(
        targets, allocations=allocations["items"]
    )
    reconciliation = _reconciliation_records(db, targets)
    targets = _include_related_records(
        targets, candidates=reconciliation["candidates"]
    )
    allocations = _allocation_records(db, targets)
    targets = _include_related_records(
        targets, allocations=allocations["items"]
    )
    reconciliation = _reconciliation_records(
        db,
        targets,
        additional_run_ids={
            UUID(item["reconciliation_run_id"])
            for item in allocations["items"]
        },
    )
    invoices = _invoice_details(db, targets)
    transactions = _transaction_details(db, targets)
    record_ids: set[str] = set()
    for collection in (invoices["items"], transactions["items"]):
        for item in collection:
            record_ids.update(
                str(item[key])
                for key in ("id", "vendor_id", "source_document_id", "extraction_id")
                if item.get(key)
            )
    for item in allocations["items"]:
        record_ids.update(
            item[key]
            for key in (
                "id",
                "invoice_id",
                "bank_transaction_id",
                "reconciliation_run_id",
            )
        )
    for run in reconciliation["runs"]:
        record_ids.add(run["id"])
    for candidate in reconciliation["candidates"]:
        record_ids.update(
            candidate[key]
            for key in (
                "id",
                "reconciliation_run_id",
                "invoice_id",
                "bank_transaction_id",
            )
            if candidate.get(key)
        )
    return {
        "invoices": invoices,
        "bank_transactions": transactions,
        "allocations": allocations,
        "reconciliation": reconciliation,
        "record_ids": sorted(record_ids),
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
    "get_reconciliation_records": _reconciliation_records,
    "get_financial_record_context": _financial_record_context,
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
    reconciliation_run_ids: set[UUID] = set()
    reconciliation_candidate_ids: set[UUID] = set()
    for field_name, target in (
        ("invoice_id", invoice_ids),
        ("bank_transaction_id", transaction_ids),
        ("vendor_id", vendor_ids),
        ("reconciliation_run_id", reconciliation_run_ids),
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
        elif source_type == "reconciliation_run":
            reconciliation_run_ids.add(source_id)
        elif source_type == "reconciliation_candidate":
            reconciliation_candidate_ids.add(source_id)
    for field_name, target in (
        ("invoice_ids", invoice_ids),
        ("transaction_ids", transaction_ids),
        ("vendor_ids", vendor_ids),
        ("allocation_ids", allocation_ids),
        ("reconciliation_run_ids", reconciliation_run_ids),
        ("reconciliation_candidate_ids", reconciliation_candidate_ids),
    ):
        target_ids = sorted(target, key=str)[:MAX_TOOL_TARGETS]
        if field_name == "invoice_ids":
            invoice_ids = set(target_ids)
        elif field_name == "transaction_ids":
            transaction_ids = set(target_ids)
        elif field_name == "vendor_ids":
            vendor_ids = set(target_ids)
        elif field_name == "allocation_ids":
            allocation_ids = set(target_ids)
        elif field_name == "reconciliation_run_ids":
            reconciliation_run_ids = set(target_ids)
        else:
            reconciliation_candidate_ids = set(target_ids)
    return ToolTargets(
        finding_id=finding_id,
        invoice_ids=sorted(invoice_ids, key=str),
        transaction_ids=sorted(transaction_ids, key=str),
        vendor_ids=sorted(vendor_ids, key=str),
        allocation_ids=sorted(allocation_ids, key=str),
        reconciliation_run_ids=sorted(reconciliation_run_ids, key=str),
        reconciliation_candidate_ids=sorted(
            reconciliation_candidate_ids, key=str
        ),
        evidence_items=evidence,
        finding_data=finding,
    )


def execute_investigation_tool(
    db: Session,
    *,
    tool_name: InvestigationToolName,
    targets: ToolTargets,
) -> ToolResult:
    handler = _HANDLERS[tool_name]
    data = handler(db, targets)
    if tool_name == "get_financial_record_context":
        record_ids = [UUID(value) for value in data["record_ids"]]
    else:
        record_ids = []

        def add_ids(items: list[dict[str, Any]], *fields: str) -> None:
            for item in items:
                record_ids.extend(
                    UUID(item[field])
                    for field in fields
                    if item.get(field)
                )

        if tool_name == "get_finding_details":
            add_ids(
                data.get("findings", []),
                "id",
                "vendor_id",
                "invoice_id",
                "bank_transaction_id",
            )
        elif tool_name == "get_finding_evidence":
            add_ids(data.get("items", []), "source_entity_id")
        elif tool_name == "get_invoice_details":
            add_ids(
                data.get("items", []),
                "id",
                "vendor_id",
                "source_document_id",
                "extraction_id",
            )
        elif tool_name == "get_bank_transaction_details":
            add_ids(
                data.get("items", []),
                "id",
                "source_document_id",
                "extraction_id",
            )
        elif tool_name == "get_payment_allocations":
            add_ids(
                data.get("items", []),
                "id",
                "invoice_id",
                "bank_transaction_id",
                "reconciliation_run_id",
            )
            add_ids(data.get("transaction_statuses", []), "bank_transaction_id")
        elif tool_name == "get_reconciliation_records":
            add_ids(data.get("runs", []), "id")
            add_ids(
                data.get("candidates", []),
                "id",
                "reconciliation_run_id",
                "invoice_id",
                "bank_transaction_id",
            )
        elif tool_name == "get_vendor_payment_history":
            add_ids(
                data.get("items", []),
                "allocation_id",
                "invoice_id",
                "transaction_id",
                "vendor_id",
            )
        elif tool_name == "compare_related_transactions":
            add_ids(
                data.get("comparisons", []),
                "left_transaction_id",
                "right_transaction_id",
            )
        record_ids = sorted(set(record_ids), key=str)
    return ToolResult(
        tool_name=tool_name,
        finding_id=targets.finding_id,
        record_ids=sorted(set(record_ids), key=str),
        data=data,
    )
