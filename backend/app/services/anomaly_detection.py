import hashlib
import logging
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, selectinload

from app.models import (
    AnomalyDetectionRun,
    BankTransaction,
    Document,
    DocumentExtraction,
    Finding,
    FindingEvidence,
    FindingOccurrence,
    FindingStatusEvent,
    Invoice,
    PaymentAllocation,
    ReconciliationCandidate,
    Vendor,
)
from app.schemas.anomaly import AnomalyDetectionRequest, FindingStatusUpdate
from app.services.normalization import normalize_invoice_number

logger = logging.getLogger(__name__)
RULE_SET_VERSION = "deterministic-v1"
RULE_VERSION = "1.0"
REVERSAL_TERMS = re.compile(
    r"(?<![A-Z0-9])("
    r"REFUND(?:S|ED|ING)?|"
    r"REVERSAL(?:S)?|"
    r"REVERSED|"
    r"CHARGEBACK(?:S)?|"
    r"CREDIT[\s_-]+(?:NOTE|MEMO)|"
    r"RETURNED[\s_-]+PAYMENT|"
    r"PAYMENT[\s_-]+RETURN|"
    r"REV[-_]\d+"
    r")(?![A-Z0-9])",
    re.IGNORECASE,
)
SUPPLIER_TERMS = re.compile(r"\b(supplier|vendor|invoice|payment to)\b", re.I)
REVERSAL_WINDOW_DAYS = 30
_GENERIC_REFERENCE_PREFIXES = {"TXN", "RCPT", "REV", "REFUND", "CHBK", "UTILITY"}
_REFERENCE_TOKEN_PATTERN = re.compile(
    r"(?<![A-Z0-9])([A-Z]{2,}(?:-[A-Z0-9]+)+)(?![A-Z0-9])"
)

EvidenceType = Literal[
    "vendor",
    "invoice",
    "bank_transaction",
    "payment_allocation",
    "document",
    "document_extraction",
    "reconciliation_candidate",
    "reconciliation_run",
    "anomaly_detection_run",
]


class AnomalyDetectionNotFoundError(Exception):
    pass


class AnomalyDetectionConflictError(Exception):
    pass


class AnomalyDetectionError(Exception):
    pass


class AnomalyDetectionPersistenceError(Exception):
    pass


@dataclass(frozen=True)
class EvidenceReference:
    source_type: EvidenceType
    source_id: UUID
    description: str
    expected_value: str | None = None
    observed_value: str | None = None
    source_field: str | None = None
    page_number: int | None = None
    source_row_number: int | None = None
    evidence_type: str | None = None
    quoted_text: str | None = None
    structured_data: dict[str, Any] | None = None
    source_document_id: UUID | None = None
    source_extraction_id: UUID | None = None
    source_document_hash: str | None = None
    source_extraction_version: int | None = None


@dataclass(frozen=True)
class DetectionResult:
    finding_type: str
    severity: str
    title: str
    description: str
    rule_id: str
    vendor_id: UUID | None
    invoice_id: UUID | None
    bank_transaction_id: UUID | None
    reconciliation_run_id: UUID | None
    evidence_summary: dict[str, Any]
    record_ids: tuple[UUID, ...]
    evidence: tuple[EvidenceReference, ...]


@dataclass
class DetectionContext:
    invoices: list[Invoice]
    transactions: list[BankTransaction]
    allocations: list[PaymentAllocation]
    candidates: list[ReconciliationCandidate]
    vendors: dict[UUID, Vendor]
    documents: dict[UUID, Document] = field(default_factory=dict)
    extractions: dict[UUID, DocumentExtraction] = field(default_factory=dict)
    allocations_by_invoice: dict[UUID, list[PaymentAllocation]] = field(
        default_factory=lambda: defaultdict(list)
    )
    allocations_by_transaction: dict[UUID, list[PaymentAllocation]] = field(
        default_factory=lambda: defaultdict(list)
    )
    candidates_by_pair: dict[
        tuple[UUID | None, UUID], list[ReconciliationCandidate]
    ] = field(default_factory=lambda: defaultdict(list))
    invoices_by_id: dict[UUID, Invoice] = field(default_factory=dict)
    transactions_by_id: dict[UUID, BankTransaction] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.invoices_by_id = {invoice.id: invoice for invoice in self.invoices}
        self.transactions_by_id = {
            transaction.id: transaction for transaction in self.transactions
        }
        for allocation in self.allocations:
            self.allocations_by_invoice[allocation.invoice_id].append(allocation)
            self.allocations_by_transaction[
                allocation.bank_transaction_id
            ].append(allocation)
        for candidate in self.candidates:
            self.candidates_by_pair[
                (candidate.invoice_id, candidate.bank_transaction_id)
            ].append(candidate)


ALLOWED_STATUS_TRANSITIONS: dict[str, set[str]] = {
    "open": {"under_review", "confirmed", "dismissed", "resolved"},
    "under_review": {"open", "confirmed", "dismissed", "resolved"},
    "confirmed": {"under_review", "resolved"},
    "dismissed": {"open", "under_review"},
    "resolved": {"open", "under_review"},
}

_EVIDENCE_COLUMNS = {
    "vendor": "vendor_id",
    "invoice": "invoice_id",
    "bank_transaction": "bank_transaction_id",
    "payment_allocation": "payment_allocation_id",
    "document": "document_id",
    "document_extraction": "document_extraction_id",
    "reconciliation_candidate": "reconciliation_candidate_id",
    "reconciliation_run": "reconciliation_run_id",
    "anomaly_detection_run": "anomaly_detection_run_id",
}


def _begin_write(db: Session) -> None:
    if db.in_transaction():
        raise AnomalyDetectionConflictError(
            "Anomaly writes require a fresh database transaction"
        )
    if db.get_bind().dialect.name == "sqlite":
        db.connection().exec_driver_sql("BEGIN IMMEDIATE")
    else:
        db.begin()


def _load_context(db: Session) -> DetectionContext:
    invoices = list(
        db.scalars(
            select(Invoice)
            .options(selectinload(Invoice.vendor))
            .order_by(Invoice.id)
        ).all()
    )
    transactions = list(
        db.scalars(
            select(BankTransaction).order_by(
                BankTransaction.transaction_date, BankTransaction.id
            )
        ).all()
    )
    allocations = list(
        db.scalars(select(PaymentAllocation).order_by(PaymentAllocation.id)).all()
    )
    candidates = list(
        db.scalars(
            select(ReconciliationCandidate).order_by(
                ReconciliationCandidate.created_at,
                ReconciliationCandidate.id,
            )
        ).all()
    )
    documents = {
        document.id: document
        for document in db.scalars(select(Document)).all()
    }
    extractions = {
        extraction.id: extraction
        for extraction in db.scalars(select(DocumentExtraction)).all()
    }
    return DetectionContext(
        invoices=invoices,
        transactions=transactions,
        allocations=allocations,
        candidates=candidates,
        vendors={invoice.vendor_id: invoice.vendor for invoice in invoices},
        documents=documents,
        extractions=extractions,
    )


def _normal_reference(value: str | None) -> str:
    cleaned = re.sub(r"\s+", " ", value or "").strip()
    if not cleaned:
        return ""
    return normalize_invoice_number(cleaned)


def _reference_matches(transaction: BankTransaction, invoice: Invoice) -> bool:
    expected = normalize_invoice_number(invoice.invoice_number)
    for value in (transaction.reference_number, transaction.description):
        if not value:
            continue
        if re.search(
            rf"(?<![A-Z0-9]){re.escape(expected)}(?![A-Z0-9])",
            value.upper(),
        ):
            return True
    return False


def _transaction_text(transaction: BankTransaction) -> str:
    return " ".join(
        part
        for part in (transaction.reference_number, transaction.description)
        if part
    )


def _has_reversal_language(transaction: BankTransaction) -> bool:
    text = _transaction_text(transaction)
    return bool(text and REVERSAL_TERMS.search(text))


def _sum_amounts(allocations: list[PaymentAllocation]) -> Decimal:
    return sum(
        (allocation.allocated_amount for allocation in allocations),
        start=Decimal("0.00"),
    )


def _sum_currency(
    allocations: list[PaymentAllocation], currency: str
) -> Decimal:
    return _sum_amounts(
        [allocation for allocation in allocations if allocation.currency == currency]
    )


def _unique_evidence(
    evidence: list[EvidenceReference],
) -> tuple[EvidenceReference, ...]:
    unique: dict[tuple[str, UUID, str | None, str | None, int | None, int | None], EvidenceReference] = {}
    for item in evidence:
        unique.setdefault(
            (
                item.source_type,
                item.source_id,
                item.evidence_type,
                item.source_field,
                item.page_number,
                item.source_row_number,
            ),
            item,
        )
    return tuple(unique.values())


def _result(
    *,
    finding_type: str,
    severity: str,
    title: str,
    description: str,
    rule_id: str,
    vendor_id: UUID | None = None,
    invoice_id: UUID | None = None,
    bank_transaction_id: UUID | None = None,
    reconciliation_run_id: UUID | None = None,
    summary: dict[str, Any],
    record_ids: list[UUID],
    evidence: list[EvidenceReference],
) -> DetectionResult:
    return DetectionResult(
        finding_type=finding_type,
        severity=severity,
        title=title,
        description=description,
        rule_id=rule_id,
        vendor_id=vendor_id,
        invoice_id=invoice_id,
        bank_transaction_id=bank_transaction_id,
        reconciliation_run_id=reconciliation_run_id,
        evidence_summary=summary,
        record_ids=tuple(sorted(set(record_ids), key=str)),
        evidence=_unique_evidence(evidence),
    )


def _document_evidence(
    context: DetectionContext,
    invoice: Invoice | None = None,
    transaction: BankTransaction | None = None,
) -> list[EvidenceReference]:
    refs: list[EvidenceReference] = []
    sources: list[tuple[str, UUID, UUID]] = []
    if invoice is not None:
        sources.append(
            ("invoice", invoice.source_document_id, invoice.extraction_id)
        )
    if transaction is not None:
        sources.append(
            (
                "bank_transaction",
                transaction.source_document_id,
                transaction.extraction_id,
            )
        )
    seen: set[UUID] = set()
    for source_type, document_id, extraction_id in sources:
        document = context.documents.get(document_id)
        extraction = context.extractions.get(extraction_id)
        if document is None or extraction is None:
            continue
        snapshot = {
            "source_document_id": document.id,
            "source_extraction_id": extraction.id,
            "source_document_hash": document.sha256_hash,
            "source_extraction_version": extraction.extraction_version,
        }
        if document_id not in seen:
            refs.append(
                EvidenceReference(
                    source_type="document",
                    source_id=document_id,
                    description=f"Original source document for {source_type}",
                    evidence_type="source_document",
                    **snapshot,
                )
            )
            seen.add(document_id)
        refs.append(
            EvidenceReference(
                source_type="document_extraction",
                source_id=extraction_id,
                description=f"Stored extraction provenance for {source_type}",
                evidence_type="extraction_result",
                **snapshot,
            )
        )
        raw_extraction = extraction.raw_extraction
        if source_type == "invoice" and isinstance(raw_extraction, dict):
            validated = raw_extraction.get("validated_extraction")
            field_evidence = (
                validated.get("field_evidence")
                if isinstance(validated, dict)
                else None
            )
            text_pages = raw_extraction.get("text_pages")
            if isinstance(field_evidence, list) and isinstance(text_pages, list):
                pages = {
                    page.get("page_number"): page.get("text")
                    for page in text_pages
                    if isinstance(page, dict)
                }
                for citation in field_evidence:
                    if not isinstance(citation, dict):
                        continue
                    page_number = citation.get("page_number")
                    snippet = citation.get("snippet")
                    field_name = citation.get("field_name")
                    page_text = pages.get(page_number)
                    if (
                        not isinstance(page_number, int)
                        or page_number <= 0
                        or not isinstance(snippet, str)
                        or not snippet.strip()
                        or not isinstance(page_text, str)
                        or snippet not in page_text
                    ):
                        continue
                    refs.append(
                        EvidenceReference(
                            source_type="document",
                            source_id=document.id,
                            description=f"Verified PDF citation for {field_name}",
                            source_field=field_name,
                            page_number=page_number,
                            evidence_type="source_pdf_page",
                            quoted_text=snippet,
                            structured_data={"field_name": field_name},
                            **snapshot,
                        )
                    )
        if source_type == "bank_transaction":
            source_row_number = transaction.source_row_number if transaction else None
            rows = raw_extraction.get("rows") if isinstance(raw_extraction, dict) else None
            row_found = (
                isinstance(rows, list)
                and any(
                    isinstance(row, dict)
                    and row.get("source_row_number") == source_row_number
                    for row in rows
                )
            )
            if source_row_number is not None:
                refs.append(
                    EvidenceReference(
                        source_type="bank_transaction",
                        source_id=transaction.id,
                        description=(
                            "Original CSV row for the bank transaction"
                            if row_found
                            else "Canonical CSV row number; matching extraction row unavailable"
                        ),
                        source_field="source_row_number",
                        source_row_number=source_row_number,
                        evidence_type="source_csv_row",
                        structured_data={"source_row_found": row_found},
                        **snapshot,
                    )
                )
    return refs


def _transaction_evidence(
    transaction: BankTransaction,
    *,
    description: str,
    source_field: str,
    expected_value: str | None = None,
    observed_value: str | None = None,
) -> EvidenceReference:
    return EvidenceReference(
        source_type="bank_transaction",
        source_id=transaction.id,
        description=description,
        expected_value=expected_value,
        observed_value=observed_value,
        source_field=source_field,
        source_row_number=transaction.source_row_number,
        evidence_type="bank_transaction",
    )


def _candidate_evidence(
    context: DetectionContext,
    invoice_id: UUID | None,
    transaction_id: UUID,
) -> list[EvidenceReference]:
    candidates = context.candidates_by_pair.get((invoice_id, transaction_id), [])
    if not candidates:
        return []
    candidate = candidates[-1]
    return [
        EvidenceReference(
            source_type="reconciliation_candidate",
            source_id=candidate.id,
            evidence_type="reconciliation_candidate",
            description=(
                f"Reconciliation candidate status: {candidate.status}; "
                f"rule: {candidate.matching_rule}"
            ),
        ),
        EvidenceReference(
            source_type="reconciliation_run",
            source_id=candidate.reconciliation_run_id,
            evidence_type="reconciliation_run",
            description="Reconciliation run that generated this candidate",
        ),
    ]


def _detect_duplicate_invoices(context: DetectionContext) -> list[DetectionResult]:
    groups: dict[tuple[UUID, str, str], list[Invoice]] = defaultdict(list)
    for invoice in context.invoices:
        key = (
            invoice.vendor_id,
            normalize_invoice_number(invoice.invoice_number),
            invoice.currency,
        )
        groups[key].append(invoice)

    results: list[DetectionResult] = []
    for (vendor_id, normalized_number, currency), invoices in sorted(
        groups.items(), key=lambda item: tuple(map(str, item[0]))
    ):
        if len(invoices) < 2:
            continue
        invoices.sort(key=lambda invoice: str(invoice.id))
        invoice_ids = [invoice.id for invoice in invoices]
        vendor = context.vendors[vendor_id]
        evidence: list[EvidenceReference] = [
            EvidenceReference(
                source_type="vendor",
                source_id=vendor_id,
                description=f"Vendor identity: {vendor.display_name}",
            )
        ]
        for invoice in invoices:
            evidence.append(
                EvidenceReference(
                    source_type="invoice",
                    source_id=invoice.id,
                    description=(
                        f"Invoice {invoice.invoice_number}, dated "
                        f"{invoice.invoice_date.isoformat()}, total "
                        f"{invoice.total_amount} {invoice.currency}"
                    ),
                    expected_value=normalized_number,
                    observed_value=invoice.invoice_number,
                    source_field="invoice_number",
                )
            )
            evidence.extend(_document_evidence(context, invoice=invoice))
        results.append(
            _result(
                finding_type="duplicate_invoice",
                severity="medium",
                title=f"Potential duplicate invoice {invoices[0].invoice_number}",
                description=(
                    f"{len(invoices)} invoices for the same vendor have the same "
                    "normalized invoice number and currency. This is a duplicate "
                    "candidate, not a confirmed duplicate."
                ),
                rule_id="duplicate_invoice.vendor_number_currency",
                vendor_id=vendor_id,
                invoice_id=invoices[0].id,
                summary={
                    "normalized_invoice_number": normalized_number,
                    "currency": currency,
                    "invoice_ids": [str(item) for item in invoice_ids],
                    "limitations": [
                        "A matching key identifies candidates; it does not prove that the documents are duplicates."
                    ],
                },
                record_ids=[vendor_id, *invoice_ids],
                evidence=evidence,
            )
        )
    return results


def _detect_duplicate_payments(context: DetectionContext) -> list[DetectionResult]:
    results: list[DetectionResult] = []
    for invoice in context.invoices:
        referenced = [
            transaction
            for transaction in context.transactions
            if transaction.direction == "debit"
            and transaction.currency == invoice.currency
            and not _has_reversal_language(transaction)
            and _reference_matches(transaction, invoice)
        ]
        referenced.sort(
            key=lambda item: (item.transaction_date, item.source_row_number, str(item.id))
        )
        allocated_to_invoice = _sum_currency(
            context.allocations_by_invoice.get(invoice.id, []),
            invoice.currency,
        )
        unflagged_unallocated = Decimal("0.00")
        for index, transaction in enumerate(referenced):
            current_allocated = _sum_amounts(
                [
                    item
                    for item in context.allocations_by_transaction.get(
                        transaction.id, []
                    )
                    if item.currency == transaction.currency
                ]
            )
            if current_allocated > 0:
                continue
            effective_remaining = (
                invoice.total_amount - allocated_to_invoice - unflagged_unallocated
            )
            if transaction.amount <= effective_remaining:
                unflagged_unallocated += transaction.amount
                continue
            prior = next(
                (
                    candidate
                    for candidate in referenced[:index]
                    if candidate.amount == transaction.amount
                    and candidate.currency == transaction.currency
                    and _sum_currency(
                        [
                            allocation
                            for allocation in context.allocations_by_invoice.get(
                                invoice.id, []
                            )
                            if allocation.bank_transaction_id == candidate.id
                        ],
                        invoice.currency,
                    )
                    > 0
                ),
                None,
            )
            if prior is None:
                unflagged_unallocated += transaction.amount
                continue
            candidate_refs = _candidate_evidence(
                context, invoice.id, transaction.id
            )
            prior_allocations = [
                allocation
                for allocation in context.allocations_by_invoice.get(invoice.id, [])
                if allocation.bank_transaction_id == prior.id
            ]
            evidence = [
                EvidenceReference(
                    source_type="invoice",
                    source_id=invoice.id,
                    description=f"Referenced invoice {invoice.invoice_number}",
                    source_field="invoice_number",
                ),
                _transaction_evidence(
                    prior,
                    description="Earlier debit with the same invoice reference and amount",
                    source_field="amount/reference_number",
                    observed_value=f"{prior.amount} {prior.currency}",
                ),
                _transaction_evidence(
                    transaction,
                    description="Later unallocated debit with the same invoice reference and amount",
                    source_field="amount/reference_number",
                    expected_value=f"{prior.amount} {prior.currency}",
                    observed_value=f"{transaction.amount} {transaction.currency}",
                ),
                *[
                    EvidenceReference(
                        source_type="payment_allocation",
                        source_id=allocation.id,
                        description="Allocation of the earlier matching debit",
                        observed_value=str(allocation.allocated_amount),
                    )
                    for allocation in prior_allocations
                ],
                *candidate_refs,
                *_document_evidence(context, invoice=invoice, transaction=prior),
                *_document_evidence(context, transaction=transaction),
            ]
            candidate = context.candidates_by_pair.get(
                (invoice.id, transaction.id), []
            )
            results.append(
                _result(
                    finding_type="duplicate_payment",
                    severity="high",
                    title=f"Possible repeated payment for {invoice.invoice_number}",
                    description=(
                        "An unallocated debit repeats the same invoice reference "
                        "and amount as an earlier allocated debit. Review the "
                        "source records and any reversal before deciding."
                    ),
                    rule_id="duplicate_payment.repeated_reference_amount",
                    vendor_id=invoice.vendor_id,
                    invoice_id=invoice.id,
                    bank_transaction_id=transaction.id,
                    reconciliation_run_id=(
                        candidate[-1].reconciliation_run_id if candidate else None
                    ),
                    summary={
                        "invoice_id": str(invoice.id),
                        "earlier_transaction_id": str(prior.id),
                        "candidate_transaction_id": str(transaction.id),
                        "expected_amount": str(prior.amount),
                        "observed_amount": str(transaction.amount),
                        "invoice_total_amount": str(invoice.total_amount),
                        "invoice_allocated_amount": str(allocated_to_invoice),
                        "remaining_invoice_balance": str(
                            max(Decimal("0.00"), effective_remaining)
                        ),
                        "currency": transaction.currency,
                        "limitations": [
                            "Repeated references and amounts are candidates for review, not proof of duplicate payment."
                        ],
                    },
                    record_ids=[invoice.id, prior.id, transaction.id],
                    evidence=evidence,
                )
            )
    return results


def _detect_amount_mismatches(
    context: DetectionContext, tolerance: Decimal
) -> list[DetectionResult]:
    results: list[DetectionResult] = []
    seen: set[tuple[UUID, UUID]] = set()
    for candidate in reversed(context.candidates):
        if (
            candidate.invoice_id is None
            or "exact_invoice_reference" not in candidate.matching_reasons
        ):
            continue
        pair = (candidate.invoice_id, candidate.bank_transaction_id)
        if pair in seen:
            continue
        seen.add(pair)
        invoice = context.invoices_by_id[candidate.invoice_id]
        transaction = context.transactions_by_id[candidate.bank_transaction_id]
        if transaction.direction != "debit" or transaction.currency != invoice.currency:
            continue
        allocations = context.allocations_by_transaction.get(transaction.id, [])
        if (
            not allocations
            or any(item.currency != transaction.currency for item in allocations)
            or {item.invoice_id for item in allocations} != {invoice.id}
        ):
            continue
        allocated_total = _sum_currency(allocations, transaction.currency)
        invoice_allocated = _sum_currency(
            context.allocations_by_invoice.get(invoice.id, []), invoice.currency
        )
        excess = transaction.amount - allocated_total
        if (
            excess <= tolerance
            or abs(invoice_allocated - invoice.total_amount) > tolerance
        ):
            continue
        allocation_refs = [
            EvidenceReference(
                source_type="payment_allocation",
                source_id=allocation.id,
                description="Recorded allocation against the referenced invoice",
                expected_value=str(invoice.total_amount),
                observed_value=str(allocation.allocated_amount),
            )
            for allocation in allocations
        ]
        results.append(
            _result(
                finding_type="amount_mismatch",
                severity="high",
                title=f"Payment amount exceeds invoice {invoice.invoice_number}",
                description=(
                    "The explicitly referenced debit exceeds the fully allocated "
                    "invoice amount. The excess remains unapplied."
                ),
                rule_id="amount_mismatch.referenced_debit_excess",
                vendor_id=invoice.vendor_id,
                invoice_id=invoice.id,
                bank_transaction_id=transaction.id,
                reconciliation_run_id=candidate.reconciliation_run_id,
                summary={
                    "expected_invoice_amount": str(invoice.total_amount),
                    "observed_transaction_amount": str(transaction.amount),
                    "allocated_amount": str(allocated_total),
                    "unapplied_amount": str(excess),
                    "currency": invoice.currency,
                    "tolerance": str(tolerance),
                    "limitations": [
                        "This rule detects excess on an explicitly referenced, fully allocated single-invoice debit; partial payments are not treated as mismatches."
                    ],
                },
                record_ids=[invoice.id, transaction.id],
                evidence=[
                    EvidenceReference(
                        source_type="invoice",
                        source_id=invoice.id,
                        description=f"Payable invoice total: {invoice.total_amount} {invoice.currency}",
                        expected_value=str(invoice.total_amount),
                        source_field="total_amount",
                    ),
                    _transaction_evidence(
                        transaction,
                        description="Explicitly referenced debit amount",
                        source_field="amount/reference_number",
                        observed_value=str(transaction.amount),
                    ),
                    *allocation_refs,
                    EvidenceReference(
                        source_type="reconciliation_candidate",
                        source_id=candidate.id,
                        description="Exact invoice-reference reconciliation candidate",
                    ),
                    *_document_evidence(
                        context, invoice=invoice, transaction=transaction
                    ),
                ],
            )
        )
    return results


def _detect_unmatched_payments(context: DetectionContext) -> list[DetectionResult]:
    results: list[DetectionResult] = []
    processed_transactions: set[UUID] = set()
    for candidate in reversed(context.candidates):
        if candidate.bank_transaction_id in processed_transactions:
            continue
        processed_transactions.add(candidate.bank_transaction_id)
        if (
            candidate.invoice_id is not None
            or candidate.matching_rule != "unmatched"
        ):
            continue
        transaction = context.transactions_by_id[candidate.bank_transaction_id]
        if (
            transaction.direction != "debit"
            or _sum_currency(
                context.allocations_by_transaction.get(transaction.id, []),
                transaction.currency,
            )
            > 0
            or not SUPPLIER_TERMS.search(transaction.description or "")
        ):
            continue
        results.append(
            _result(
                finding_type="unmatched_payment",
                severity="medium",
                title="Unallocated supplier-like debit",
                description=(
                    "A supplier-like debit has no invoice allocation or supported "
                    "invoice match. Utility and other routine debits are not "
                    "reported by this rule."
                ),
                rule_id="unmatched_payment.supplier_like_debit",
                bank_transaction_id=transaction.id,
                reconciliation_run_id=candidate.reconciliation_run_id,
                summary={
                    "transaction_amount": str(transaction.amount),
                    "allocated_amount": "0.00",
                    "currency": transaction.currency,
                    "matching_candidate_id": str(candidate.id),
                    "limitations": [
                        "Supplier classification is based on explicit narration terms; unmatched utility-like transactions are excluded."
                    ],
                },
                record_ids=[transaction.id],
                evidence=[
                    _transaction_evidence(
                        transaction,
                        description=(
                            f"Unallocated {transaction.direction} of "
                            f"{transaction.amount} {transaction.currency}; "
                            f"narration: {transaction.description or '(empty)'}"
                        ),
                        source_field="amount/direction/description",
                        expected_value="invoice allocation",
                        observed_value="0.00 allocated",
                    ),
                    EvidenceReference(
                        source_type="reconciliation_candidate",
                        source_id=candidate.id,
                        description="Reconciliation recorded no supported invoice match",
                    ),
                    *_document_evidence(context, transaction=transaction),
                ],
            )
        )
    return results


def _median(values: list[Decimal]) -> Decimal:
    ordered = sorted(values)
    midpoint = len(ordered) // 2
    if len(ordered) % 2:
        return ordered[midpoint]
    return (ordered[midpoint - 1] + ordered[midpoint]) / Decimal("2")


def _is_unusual_amount(amount: Decimal, history: list[Decimal]) -> tuple[bool, Decimal, Decimal]:
    baseline = _median(history)
    mad = _median([abs(value - baseline) for value in history])
    if mad == 0:
        return amount >= baseline * 2 or amount * 2 <= baseline, baseline, mad
    return abs(amount - baseline) > Decimal("3") * mad, baseline, mad


def _detect_unusual_payments(
    context: DetectionContext, minimum_history: int
) -> tuple[list[DetectionResult], dict[str, Any]]:
    events: dict[tuple[UUID, str], dict[UUID, tuple[date, Decimal]]] = defaultdict(dict)
    for allocation in context.allocations:
        transaction = context.transactions_by_id[allocation.bank_transaction_id]
        invoice = context.invoices_by_id[allocation.invoice_id]
        if (
            transaction.direction != "debit"
            or _has_reversal_language(transaction)
            or allocation.currency != invoice.currency
            or transaction.currency != invoice.currency
        ):
            continue
        event = events[(invoice.vendor_id, invoice.currency)]
        prior = event.get(transaction.id)
        event[transaction.id] = (
            transaction.transaction_date,
            allocation.allocated_amount + (prior[1] if prior else Decimal("0.00")),
        )

    results: list[DetectionResult] = []
    insufficient_vendors: set[UUID] = set()
    for (vendor_id, currency), vendor_events in sorted(
        events.items(), key=lambda item: (str(item[0][0]), item[0][1])
    ):
        transactions = [
            context.transactions_by_id[transaction_id]
            for transaction_id in vendor_events
        ]
        transactions.sort(
            key=lambda item: (item.transaction_date, item.source_row_number, str(item.id))
        )
        for transaction in transactions:
            amount = vendor_events[transaction.id][1]
            history = [
                value
                for transaction_id, (transaction_date, value) in vendor_events.items()
                if transaction_date < transaction.transaction_date
            ]
            if len(history) < minimum_history:
                insufficient_vendors.add(vendor_id)
                continue
            unusual, baseline, mad = _is_unusual_amount(amount, history)
            if not unusual:
                continue
            vendor = context.vendors[vendor_id]
            invoice_ids = sorted(
                {
                    allocation.invoice_id
                    for allocation in context.allocations_by_transaction[
                        transaction.id
                    ]
                    if context.invoices_by_id[allocation.invoice_id].vendor_id
                    == vendor_id
                },
                key=str,
            )
            related_allocations = [
                allocation
                for allocation in context.allocations_by_transaction[transaction.id]
                if allocation.invoice_id in invoice_ids
            ]
            first_invoice = context.invoices_by_id[invoice_ids[0]]
            results.append(
                _result(
                    finding_type="unusual_payment",
                    severity="medium",
                    title=f"Unusual payment amount for {vendor.display_name}",
                    description=(
                        "The allocated payment amount is an outlier compared with "
                        "prior payments to this vendor in the same currency."
                    ),
                    rule_id="unusual_payment.vendor_amount_mad",
                    vendor_id=vendor_id,
                    invoice_id=first_invoice.id,
                    bank_transaction_id=transaction.id,
                    summary={
                        "observed_amount": str(amount),
                        "historical_median": str(baseline),
                        "historical_mad": str(mad),
                        "historical_payment_count": len(history),
                        "currency": currency,
                        "limitations": [
                            "This is a deterministic outlier indicator, not a probability or fraud conclusion."
                        ],
                    },
                    record_ids=[vendor_id, transaction.id, *invoice_ids],
                    evidence=[
                        EvidenceReference(
                            source_type="vendor",
                            source_id=vendor_id,
                            description=f"Vendor payment history for {vendor.display_name}",
                        ),
                        _transaction_evidence(
                            transaction,
                            description="Observed debit amount and date",
                            source_field="amount/transaction_date",
                            expected_value=f"historical median {baseline} {currency}",
                            observed_value=f"{amount} {currency}",
                        ),
                        *[
                            EvidenceReference(
                                source_type="payment_allocation",
                                source_id=allocation.id,
                                description="Allocation contributing to the observed vendor payment",
                                observed_value=str(allocation.allocated_amount),
                            )
                            for allocation in related_allocations
                        ],
                        *[
                            _transaction_evidence(
                                context.transactions_by_id[history_transaction_id],
                                description="Prior vendor payment used in the baseline",
                                source_field="amount/transaction_date",
                                observed_value=str(history_amount),
                            )
                            for history_transaction_id, (_, history_amount)
                            in sorted(
                                vendor_events.items(),
                                key=lambda item: (
                                    item[1][0],
                                    str(item[0]),
                                ),
                            )
                            if vendor_events[history_transaction_id][0]
                            < transaction.transaction_date
                        ],
                        *_document_evidence(context, transaction=transaction),
                    ],
                )
            )
    has_insufficient_history = bool(insufficient_vendors) or not events
    skip_summary = {
        "status": "insufficient_history" if has_insufficient_history else "evaluated",
        "minimum_prior_payments": minimum_history,
        "vendors_with_insufficient_history": len(insufficient_vendors),
        "reason": (
            f"At least {minimum_history} prior allocated debit payments in the same currency are required per vendor."
            if has_insufficient_history
            else None
        ),
    }
    return results, skip_summary


def _detect_overpayments(
    context: DetectionContext, tolerance: Decimal
) -> list[DetectionResult]:
    results: list[DetectionResult] = []
    for invoice in context.invoices:
        allocations = context.allocations_by_invoice.get(invoice.id, [])
        allocations = [
            item for item in allocations if item.currency == invoice.currency
        ]
        allocated = _sum_amounts(allocations)
        excess = allocated - invoice.total_amount
        if excess <= tolerance:
            continue
        results.append(
            _result(
                finding_type="overpayment",
                severity="high",
                title=f"Allocations exceed invoice {invoice.invoice_number}",
                description=(
                    "Recorded payment allocations exceed the invoice payable "
                    "amount and require review."
                ),
                rule_id="overpayment.invoice_allocations_exceed_total",
                vendor_id=invoice.vendor_id,
                invoice_id=invoice.id,
                summary={
                    "invoice_amount": str(invoice.total_amount),
                    "allocated_amount": str(allocated),
                    "excess_amount": str(excess),
                    "currency": invoice.currency,
                    "tolerance": str(tolerance),
                },
                record_ids=[
                    invoice.id,
                ],
                evidence=[
                    EvidenceReference(
                        source_type="invoice",
                        source_id=invoice.id,
                        description="Invoice payable amount",
                        expected_value=str(invoice.total_amount),
                        source_field="total_amount",
                    ),
                    *[
                        EvidenceReference(
                            source_type="payment_allocation",
                            source_id=allocation.id,
                            description="Recorded invoice payment allocation",
                            observed_value=str(allocation.allocated_amount),
                        )
                        for allocation in allocations
                    ],
                    *_document_evidence(context, invoice=invoice),
                ],
            )
        )
    return results


def _extract_invoice_codes(transaction: BankTransaction) -> set[str]:
    text = _transaction_text(transaction).upper()
    if not text:
        return set()
    return {
        token
        for token in _REFERENCE_TOKEN_PATTERN.findall(text)
        if token.split("-", 1)[0] not in _GENERIC_REFERENCE_PREFIXES
        and REVERSAL_TERMS.fullmatch(token) is None
    }


def _matching_prior_debits_for_reversal(
    context: DetectionContext,
    transaction: BankTransaction,
) -> list[BankTransaction]:
    prior_debits = [
        debit
        for debit in context.transactions
        if debit.id != transaction.id
        and debit.direction == "debit"
        and not _has_reversal_language(debit)
        and debit.currency == transaction.currency
        and debit.amount == transaction.amount
        and (
            debit.transaction_date,
            debit.source_row_number,
            str(debit.id),
        )
        < (
            transaction.transaction_date,
            transaction.source_row_number,
            str(transaction.id),
        )
    ]
    if not prior_debits:
        return []

    tx_norm_ref = _normal_reference(transaction.reference_number)
    if tx_norm_ref:
        exact_ref_matches = [
            debit
            for debit in prior_debits
            if _normal_reference(debit.reference_number) == tx_norm_ref
        ]
        if exact_ref_matches:
            return exact_ref_matches

    tx_invoice_ids = {
        invoice.id
        for invoice in context.invoices
        if _reference_matches(transaction, invoice)
    }
    tx_codes = _extract_invoice_codes(transaction)
    tx_desc_upper = (transaction.description or "").upper()

    shared_ref_matches: list[BankTransaction] = []
    for debit in prior_debits:
        debit_norm_ref = _normal_reference(debit.reference_number)
        if (
            debit_norm_ref
            and tx_desc_upper
            and re.search(
                rf"(?<![A-Z0-9]){re.escape(debit_norm_ref)}(?![A-Z0-9])",
                tx_desc_upper,
            )
        ):
            shared_ref_matches.append(debit)
            continue
        if tx_invoice_ids and any(
            _reference_matches(debit, invoice)
            for invoice in context.invoices
            if invoice.id in tx_invoice_ids
        ):
            shared_ref_matches.append(debit)
            continue
        if tx_codes and (tx_codes & _extract_invoice_codes(debit)):
            shared_ref_matches.append(debit)
    if shared_ref_matches:
        return shared_ref_matches

    if (
        transaction.direction == "credit"
        and not tx_invoice_ids
        and not tx_codes
    ):
        window_matches = [
            debit
            for debit in prior_debits
            if 0
            <= (transaction.transaction_date - debit.transaction_date).days
            <= REVERSAL_WINDOW_DAYS
        ]
        if len(window_matches) == 1:
            return window_matches

    return []


def _detect_unexplained_refunds_or_reversals(
    context: DetectionContext,
) -> list[DetectionResult]:
    results: list[DetectionResult] = []
    for transaction in context.transactions:
        if not _has_reversal_language(transaction):
            continue
        matching_debits = _matching_prior_debits_for_reversal(context, transaction)
        if matching_debits:
            continue
        candidates = [
            item
            for item in context.candidates
            if item.bank_transaction_id == transaction.id
        ]
        candidate = candidates[-1] if candidates else None
        linked_invoice = (
            context.invoices_by_id.get(candidate.invoice_id)
            if candidate is not None and candidate.invoice_id is not None
            else None
        )
        refs = [
            _transaction_evidence(
                transaction,
                description=(
                    f"{transaction.direction.title()} narration explicitly mentions "
                    "refund/reversal language"
                ),
                source_field="description/reference_number/amount",
                observed_value=(
                    transaction.description or transaction.reference_number or ""
                ),
            ),
            *_document_evidence(context, transaction=transaction),
        ]
        if candidate is not None:
            refs.append(
                EvidenceReference(
                    source_type="reconciliation_candidate",
                    source_id=candidate.id,
                    description=f"Candidate rule: {candidate.matching_rule}",
                )
            )
        if linked_invoice is not None:
            refs.append(
                EvidenceReference(
                    source_type="invoice",
                    source_id=linked_invoice.id,
                    description=f"Referenced invoice {linked_invoice.invoice_number}",
                    source_field="invoice_number",
                )
            )
            refs.extend(_document_evidence(context, invoice=linked_invoice))
        results.append(
            _result(
                finding_type="refund_or_reversal_review",
                severity="medium",
                title="Refund or reversal requires review",
                description=(
                    "The transaction narration identifies a possible refund or "
                    "reversal, but no equal-amount debit with the same explicit "
                    "reference was found in the stored transaction history."
                ),
                rule_id="refund_or_reversal.unexplained_credit_or_debit",
                vendor_id=(
                    linked_invoice.vendor_id if linked_invoice is not None else None
                ),
                invoice_id=linked_invoice.id if linked_invoice is not None else None,
                bank_transaction_id=transaction.id,
                reconciliation_run_id=(
                    candidate.reconciliation_run_id if candidate is not None else None
                ),
                summary={
                    "direction": transaction.direction,
                    "amount": str(transaction.amount),
                    "currency": transaction.currency,
                    "matching_prior_debit_found": False,
                    "limitations": [
                        "Narration is supporting evidence only; the rule does not classify an unlabelled credit as a refund."
                    ],
                },
                record_ids=[
                    transaction.id,
                    *([linked_invoice.id] if linked_invoice is not None else []),
                ],
                evidence=refs,
            )
        )
    return results


def _detect_findings(
    context: DetectionContext,
    *,
    amount_tolerance: Decimal,
    minimum_vendor_history: int,
) -> tuple[list[DetectionResult], dict[str, Any]]:
    results = [
        *_detect_duplicate_invoices(context),
        *_detect_duplicate_payments(context),
        *_detect_amount_mismatches(context, amount_tolerance),
        *_detect_unmatched_payments(context),
        *_detect_overpayments(context, amount_tolerance),
        *_detect_unexplained_refunds_or_reversals(context),
    ]
    unusual, unusual_summary = _detect_unusual_payments(
        context, minimum_vendor_history
    )
    results.extend(unusual)
    results.sort(
        key=lambda item: (
            item.finding_type,
            item.rule_id,
            *(str(record_id) for record_id in item.record_ids),
        )
    )
    return results, {"unusual_payment": unusual_summary}


def _deduplication_key(result: DetectionResult) -> str:
    identity = "|".join(
        [
            result.finding_type,
            result.rule_id,
            RULE_VERSION,
            *(str(record_id) for record_id in result.record_ids),
        ]
    )
    return hashlib.sha256(identity.encode("utf-8")).hexdigest()


def _evidence_model(
    context: DetectionContext, finding_id: UUID, evidence: EvidenceReference
) -> FindingEvidence:
    source_column = _EVIDENCE_COLUMNS[evidence.source_type]
    source_document_id = evidence.source_document_id
    source_extraction_id = evidence.source_extraction_id
    if evidence.source_type == "invoice":
        invoice = context.invoices_by_id.get(evidence.source_id)
        if invoice is not None:
            source_document_id = source_document_id or invoice.source_document_id
            source_extraction_id = source_extraction_id or invoice.extraction_id
    elif evidence.source_type == "bank_transaction":
        transaction = context.transactions_by_id.get(evidence.source_id)
        if transaction is not None:
            source_document_id = source_document_id or transaction.source_document_id
            source_extraction_id = source_extraction_id or transaction.extraction_id
    elif evidence.source_type == "payment_allocation":
        allocation = next(
            (item for item in context.allocations if item.id == evidence.source_id),
            None,
        )
        invoice = (
            context.invoices_by_id.get(allocation.invoice_id)
            if allocation is not None
            else None
        )
        transaction = (
            context.transactions_by_id.get(allocation.bank_transaction_id)
            if allocation is not None
            else None
        )
        if invoice is not None:
            source_document_id = source_document_id or invoice.source_document_id
            source_extraction_id = source_extraction_id or invoice.extraction_id
        elif transaction is not None:
            source_document_id = source_document_id or transaction.source_document_id
            source_extraction_id = source_extraction_id or transaction.extraction_id
    elif evidence.source_type == "reconciliation_candidate":
        candidate = next(
            (item for item in context.candidates if item.id == evidence.source_id),
            None,
        )
        invoice = (
            context.invoices_by_id.get(candidate.invoice_id)
            if candidate is not None and candidate.invoice_id is not None
            else None
        )
        transaction = (
            context.transactions_by_id.get(candidate.bank_transaction_id)
            if candidate is not None
            else None
        )
        if invoice is not None:
            source_document_id = source_document_id or invoice.source_document_id
            source_extraction_id = source_extraction_id or invoice.extraction_id
        elif transaction is not None:
            source_document_id = source_document_id or transaction.source_document_id
            source_extraction_id = source_extraction_id or transaction.extraction_id
    elif evidence.source_type == "document":
        source_document_id = source_document_id or evidence.source_id
    elif evidence.source_type == "document_extraction":
        source_extraction_id = source_extraction_id or evidence.source_id
    extraction = context.extractions.get(source_extraction_id)
    if source_document_id is None and extraction is not None:
        source_document_id = extraction.document_id
    document = (
        context.documents.get(source_document_id)
        if source_document_id is not None
        else None
    )
    default_evidence_types = {
        "vendor": "vendor",
        "invoice": "invoice",
        "bank_transaction": "bank_transaction",
        "payment_allocation": "payment_allocation",
        "document": "source_document",
        "document_extraction": "extraction_result",
        "reconciliation_candidate": "reconciliation_candidate",
        "reconciliation_run": "reconciliation_run",
        "anomaly_detection_run": "anomaly_detection_run",
    }
    return FindingEvidence(
        finding_id=finding_id,
        source_type=evidence.source_type,
        **{source_column: evidence.source_id},
        description=evidence.description,
        evidence_type=evidence.evidence_type
        or default_evidence_types[evidence.source_type],
        source_field=evidence.source_field,
        page_number=evidence.page_number,
        source_row_number=evidence.source_row_number,
        quoted_text=evidence.quoted_text,
        structured_data=evidence.structured_data,
        source_document_id=source_document_id,
        source_extraction_id=source_extraction_id,
        source_document_hash=evidence.source_document_hash
        or (document.sha256_hash if document is not None else None),
        source_extraction_version=evidence.source_extraction_version
        or (extraction.extraction_version if extraction is not None else None),
        expected_value=evidence.expected_value,
        observed_value=evidence.observed_value,
    )


def _failure_details(error: Exception) -> dict[str, str]:
    return {"error_type": type(error).__name__}


def _mark_run_failed(
    db: Session, run_id: UUID, error: Exception
) -> None:
    try:
        run = db.get(AnomalyDetectionRun, run_id)
        if run is None:
            return
        run.status = "failed"
        run.completed_at = datetime.now(UTC)
        run.error_details = _failure_details(error)
        db.commit()
    except SQLAlchemyError:
        db.rollback()
        logger.exception("Could not persist failed anomaly detection run")


def run_anomaly_detection(
    db: Session, request: AnomalyDetectionRequest | None = None
) -> AnomalyDetectionRun:
    options = request or AnomalyDetectionRequest()
    run = AnomalyDetectionRun(
        status="running",
        rule_set_version=RULE_SET_VERSION,
        summary={},
    )
    db.add(run)
    try:
        db.commit()
    except SQLAlchemyError as exc:
        db.rollback()
        raise AnomalyDetectionPersistenceError from exc

    try:
        _begin_write(db)
        if db.get_bind().dialect.name == "postgresql":
            # Serialize rule runs so concurrent scans share one deduplication view.
            db.execute(select(func.pg_advisory_xact_lock(5497001395929020755)))
        context = _load_context(db)
        detections, rule_skips = _detect_findings(
            context,
            amount_tolerance=options.amount_tolerance,
            minimum_vendor_history=options.minimum_vendor_history,
        )
        counts: Counter[str] = Counter()
        new_count = 0
        existing_count = 0
        preserved_dismissed = 0
        for detection in detections:
            deduplication_key = _deduplication_key(detection)
            finding = db.scalar(
                select(Finding).where(
                    Finding.deduplication_key == deduplication_key
                )
            )
            if finding is None:
                finding = Finding(
                    finding_type=detection.finding_type,
                    severity=detection.severity,
                    status="open",
                    title=detection.title,
                    description=detection.description,
                    vendor_id=detection.vendor_id,
                    invoice_id=detection.invoice_id,
                    bank_transaction_id=detection.bank_transaction_id,
                    reconciliation_run_id=detection.reconciliation_run_id,
                    detection_run_id=run.id,
                    rule_id=detection.rule_id,
                    rule_version=RULE_VERSION,
                    deduplication_key=deduplication_key,
                    evidence_summary=detection.evidence_summary,
                )
                db.add(finding)
                db.flush()
                run_evidence = EvidenceReference(
                    source_type="anomaly_detection_run",
                    source_id=run.id,
                    evidence_type="detection_rule_output",
                    description="Deterministic rule output and detection context",
                    source_field="rule_id",
                    structured_data={
                        "rule_id": detection.rule_id,
                        "rule_version": RULE_VERSION,
                        "evidence_summary": detection.evidence_summary,
                    },
                )
                for evidence in (*detection.evidence, run_evidence):
                    db.add(_evidence_model(context, finding.id, evidence))
                new_count += 1
            else:
                existing_count += 1
                if finding.status == "dismissed":
                    preserved_dismissed += 1
            db.add(
                FindingOccurrence(
                    detection_run_id=run.id,
                    finding_id=finding.id,
                    context_snapshot={
                        "finding_type": detection.finding_type,
                        "rule_id": detection.rule_id,
                        "rule_version": RULE_VERSION,
                        "evidence_summary": detection.evidence_summary,
                    },
                )
            )
            counts[detection.finding_type] += 1
        run.status = "completed"
        run.completed_at = datetime.now(UTC)
        run.summary = {
            "finding_count": len(detections),
            "new_findings": new_count,
            "previously_detected_findings": existing_count,
            "dismissed_findings_preserved": preserved_dismissed,
            "findings_by_type": dict(sorted(counts.items())),
            "rule_skips": rule_skips,
        }
        db.commit()
        return run
    except (SQLAlchemyError, AnomalyDetectionError) as exc:
        db.rollback()
        _mark_run_failed(db, run.id, exc)
        raise AnomalyDetectionPersistenceError from exc


def get_finding(db: Session, finding_id: UUID) -> Finding | None:
    try:
        return db.scalar(
            select(Finding)
            .where(Finding.id == finding_id)
            .options(
                selectinload(Finding.evidence),
                selectinload(Finding.status_events),
                selectinload(Finding.occurrences),
            )
        )
    except SQLAlchemyError as exc:
        db.rollback()
        raise AnomalyDetectionPersistenceError from exc


def list_findings(
    db: Session,
    *,
    limit: int,
    offset: int,
    finding_type: str | None = None,
    severity: str | None = None,
    status: str | None = None,
    vendor_id: UUID | None = None,
) -> tuple[list[Finding], int]:
    filters = []
    if finding_type is not None:
        filters.append(Finding.finding_type == finding_type)
    if severity is not None:
        filters.append(Finding.severity == severity)
    if status is not None:
        filters.append(Finding.status == status)
    if vendor_id is not None:
        filters.append(Finding.vendor_id == vendor_id)
    try:
        total = db.scalar(
            select(func.count()).select_from(Finding).where(*filters)
        ) or 0
        items = list(
            db.scalars(
                select(Finding)
                .where(*filters)
                .options(
                    selectinload(Finding.evidence),
                    selectinload(Finding.status_events),
                    selectinload(Finding.occurrences),
                )
                .order_by(Finding.created_at.desc(), Finding.id)
                .limit(limit)
                .offset(offset)
            ).all()
        )
        return items, total
    except SQLAlchemyError as exc:
        db.rollback()
        raise AnomalyDetectionPersistenceError from exc


def list_anomaly_detection_runs(
    db: Session, *, limit: int, offset: int
) -> tuple[list[AnomalyDetectionRun], int]:
    try:
        total = db.scalar(
            select(func.count()).select_from(AnomalyDetectionRun)
        ) or 0
        items = list(
            db.scalars(
                select(AnomalyDetectionRun)
                .order_by(
                    AnomalyDetectionRun.started_at.desc(),
                    AnomalyDetectionRun.id,
                )
                .limit(limit)
                .offset(offset)
            ).all()
        )
        return items, total
    except SQLAlchemyError as exc:
        db.rollback()
        raise AnomalyDetectionPersistenceError from exc


def update_finding_status(
    db: Session,
    *,
    finding_id: UUID,
    request: FindingStatusUpdate,
) -> Finding | None:
    try:
        _begin_write(db)
        query = select(Finding).where(Finding.id == finding_id)
        if db.get_bind().dialect.name != "sqlite":
            query = query.with_for_update()
        finding = db.scalar(query)
        if finding is None:
            db.rollback()
            return None
        if request.status == finding.status:
            db.rollback()
            raise AnomalyDetectionConflictError(
                "Finding already has the requested status"
            )
        if request.status not in ALLOWED_STATUS_TRANSITIONS[finding.status]:
            db.rollback()
            raise AnomalyDetectionConflictError(
                f"Cannot change finding status from {finding.status} to {request.status}"
            )
        previous_status = finding.status
        finding.status = request.status
        db.add(
            FindingStatusEvent(
                finding_id=finding.id,
                from_status=previous_status,
                to_status=request.status,
                reviewer=request.reviewer,
                note=request.note,
            )
        )
        db.commit()
        return get_finding(db, finding_id)
    except (AnomalyDetectionConflictError, AnomalyDetectionPersistenceError):
        raise
    except SQLAlchemyError as exc:
        db.rollback()
        raise AnomalyDetectionPersistenceError from exc
