import logging
import re
from collections import Counter
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

from sqlalchemy import case, func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, selectinload

from app.models import (
    BankTransaction,
    CandidateReviewEvent,
    Invoice,
    PaymentAllocation,
    ReconciliationCandidate,
    ReconciliationRun,
)
from app.schemas.reconciliation import AllocationCreate, CandidateReviewRequest
from app.services.normalization import normalize_currency, normalize_invoice_number

logger = logging.getLogger(__name__)
ALGORITHM_VERSION = "deterministic-v1"
CENT = Decimal("0.01")
REFUND_REVERSAL_PATTERN = re.compile(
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


class ReconciliationNotFoundError(Exception):
    pass


class ReconciliationConflictError(Exception):
    pass


class ReconciliationPersistenceError(Exception):
    pass


def _begin_write(db: Session) -> None:
    if db.in_transaction():
        raise ReconciliationConflictError(
            "Reconciliation writes require a fresh database transaction"
        )
    if db.get_bind().dialect.name == "sqlite":
        db.connection().exec_driver_sql("BEGIN IMMEDIATE")
    else:
        db.begin()


def _lock_all_financial_rows(
    db: Session,
) -> tuple[list[Invoice], list[BankTransaction]]:
    invoice_query = select(Invoice).options(selectinload(Invoice.vendor)).order_by(
        Invoice.id
    )
    transaction_query = select(BankTransaction).order_by(BankTransaction.id)
    if db.get_bind().dialect.name != "sqlite":
        invoice_query = invoice_query.with_for_update()
        transaction_query = transaction_query.with_for_update()
    invoices = list(db.scalars(invoice_query).all())
    transactions = list(db.scalars(transaction_query).all())
    return invoices, transactions


def _lock_specific_financial_rows(
    db: Session, invoice_id: UUID, transaction_id: UUID
) -> tuple[Invoice | None, BankTransaction | None]:
    invoice_query = select(Invoice).where(Invoice.id == invoice_id)
    transaction_query = select(BankTransaction).where(
        BankTransaction.id == transaction_id
    )
    if db.get_bind().dialect.name != "sqlite":
        invoice_query = invoice_query.with_for_update()
        transaction_query = transaction_query.with_for_update()
    invoice = db.scalar(invoice_query)
    transaction = db.scalar(transaction_query)
    return invoice, transaction


def _allocated_totals(
    db: Session,
) -> tuple[dict[UUID, Decimal], dict[UUID, Decimal]]:
    invoice_totals: dict[UUID, Decimal] = {}
    transaction_totals: dict[UUID, Decimal] = {}
    rows = db.execute(
        select(
            PaymentAllocation.invoice_id,
            PaymentAllocation.bank_transaction_id,
            PaymentAllocation.allocated_amount,
        )
    )
    for invoice_id, transaction_id, amount in rows:
        invoice_totals[invoice_id] = (
            invoice_totals.get(invoice_id, Decimal("0.00")) + amount
        )
        transaction_totals[transaction_id] = (
            transaction_totals.get(transaction_id, Decimal("0.00")) + amount
        )
    return invoice_totals, transaction_totals


def _reference_match(text: str | None, invoice_number: str) -> bool:
    if not text:
        return False
    normalized_text = text.upper()
    escaped = re.escape(normalize_invoice_number(invoice_number))
    return re.search(
        rf"(?<![A-Z0-9]){escaped}(?![A-Z0-9])",
        normalized_text,
    ) is not None


def _vendor_match(text: str, vendor_name: str) -> bool:
    words = re.sub(r"[^A-Z0-9]+", " ", text.upper()).split()
    vendor_words = re.sub(r"[^A-Z0-9]+", " ", vendor_name.upper()).split()
    if not vendor_words:
        return False
    phrase = " ".join(vendor_words)
    return f" {' '.join(words)} ".find(f" {phrase} ") >= 0


def _description_similarity(text: str, vendor_name: str) -> bool:
    description_tokens = set(re.findall(r"[A-Z0-9]{3,}", text.upper()))
    vendor_tokens = set(re.findall(r"[A-Z0-9]{3,}", vendor_name.upper()))
    return bool(vendor_tokens) and (
        len(description_tokens & vendor_tokens) / len(vendor_tokens) >= 0.5
    )


def _transaction_text(transaction: BankTransaction) -> str:
    return " ".join(
        part
        for part in (transaction.reference_number, transaction.description)
        if part
    )


def _is_refund_or_reversal(transaction: BankTransaction) -> bool:
    text = _transaction_text(transaction)
    if not text:
        return False
    return REFUND_REVERSAL_PATTERN.search(text) is not None


def _date_within_window(
    transaction_date: date, invoice_date: date, date_window_days: int
) -> bool:
    return abs((transaction_date - invoice_date).days) <= date_window_days


def _make_candidate(
    *,
    run: ReconciliationRun,
    invoice: Invoice | None,
    transaction: BankTransaction,
    amount: Decimal | None,
    reasons: list[str],
    rule: str,
    score: int,
    warnings: list[str],
) -> ReconciliationCandidate:
    key = (
        f"{transaction.id}:{invoice.id}"
        if invoice is not None
        else f"{transaction.id}:unmatched"
    )
    return ReconciliationCandidate(
        reconciliation_run_id=run.id,
        candidate_key=key,
        invoice_id=invoice.id if invoice is not None else None,
        bank_transaction_id=transaction.id,
        proposed_amount=amount,
        currency=transaction.currency,
        matching_reasons=reasons,
        matching_rule=rule,
        matching_score=min(score, 100),
        ambiguity_warnings=warnings,
        status="pending",
    )


def _candidate_matches(
    transaction: BankTransaction,
    invoices: list[Invoice],
    invoice_remaining: dict[UUID, Decimal],
    transaction_remaining: Decimal,
    *,
    date_window_days: int,
) -> list[dict[str, Any]]:
    text = _transaction_text(transaction)
    references = [
        invoice
        for invoice in invoices
        if _reference_match(transaction.reference_number, invoice.invoice_number)
        or _reference_match(transaction.description, invoice.invoice_number)
    ]
    if references:
        matched = [(invoice, True) for invoice in references]
    elif transaction.direction == "debit":
        matched = []
        for invoice in invoices:
            if invoice.currency != transaction.currency:
                continue
            date_match = _date_within_window(
                transaction.transaction_date, invoice.invoice_date, date_window_days
            )
            if not date_match:
                continue
            amount_match = transaction_remaining in {
                invoice_remaining[invoice.id],
                invoice.total_amount,
            }
            vendor_match = _vendor_match(text, invoice.vendor.normalized_name)
            partial_amount = (
                vendor_match
                and transaction_remaining > 0
                and transaction_remaining < invoice_remaining[invoice.id]
            )
            if (
                not _is_refund_or_reversal(transaction)
                and (amount_match or vendor_match and partial_amount)
            ):
                matched.append((invoice, False))
    else:
        matched = []

    candidates: list[dict[str, Any]] = []
    for invoice, has_reference in matched:
        vendor_match = _vendor_match(text, invoice.vendor.normalized_name)
        date_match = _date_within_window(
            transaction.transaction_date, invoice.invoice_date, date_window_days
        )
        invoice_remaining_amount = invoice_remaining[invoice.id]
        amount_match = transaction_remaining in {
            invoice_remaining_amount,
            invoice.total_amount,
        }
        reasons: list[str] = []
        score = 80 if has_reference else 40
        if has_reference:
            reasons.append("exact_invoice_reference")
        if vendor_match:
            reasons.append("vendor_identity_match")
            score += 15
        if amount_match:
            reasons.append("exact_amount_match")
            score += 10
        if date_match:
            reasons.append("date_within_window")
            score += 10
        if _description_similarity(text, invoice.vendor.normalized_name):
            reasons.append("description_similarity_support")
            score += 5
        if _is_refund_or_reversal(transaction):
            reasons.append("refund_or_reversal")
            score -= 20
        rule = (
            "refund_or_reversal"
            if _is_refund_or_reversal(transaction)
            else "exact_invoice_reference"
            if has_reference
            else "vendor_amount_date"
            if vendor_match and amount_match
            else "vendor_date_partial"
            if vendor_match
            else "amount_date"
        )
        candidates.append(
            {
                "invoice": invoice,
                "reference": has_reference,
                "vendor_match": vendor_match,
                "date_match": date_match,
                "amount_match": amount_match,
                "reasons": reasons,
                "score": score,
                "rule": rule,
            }
        )
    return candidates


def _write_allocation(
    db: Session,
    *,
    invoice: Invoice,
    transaction: BankTransaction,
    amount: Decimal,
    currency: str,
    allocation_type: Literal["automatic", "approved", "manual"],
    run_id: UUID,
    invoice_totals: dict[UUID, Decimal],
    transaction_totals: dict[UUID, Decimal],
) -> PaymentAllocation:
    if not amount.is_finite() or amount <= 0 or amount.quantize(CENT) != amount:
        raise ReconciliationConflictError(
            "Allocation amount must be a positive amount with at most two decimal places"
        )
    try:
        normalized_currency = normalize_currency(currency)
    except ValueError as exc:
        raise ReconciliationConflictError(str(exc)) from exc
    if invoice.currency != transaction.currency or normalized_currency != invoice.currency:
        raise ReconciliationConflictError(
            "Invoice, transaction, and allocation currencies must match"
        )
    if transaction.direction != "debit":
        raise ReconciliationConflictError(
            "Only debit transactions can be allocated to invoices"
        )
    if amount > invoice.total_amount - invoice_totals.get(
        invoice.id, Decimal("0.00")
    ):
        raise ReconciliationConflictError(
            "Allocation exceeds the invoice's remaining payable amount"
        )
    if amount > transaction.amount - transaction_totals.get(
        transaction.id, Decimal("0.00")
    ):
        raise ReconciliationConflictError(
            "Allocation exceeds the transaction's remaining allocatable amount"
        )
    allocation = PaymentAllocation(
        invoice_id=invoice.id,
        bank_transaction_id=transaction.id,
        allocated_amount=amount,
        currency=normalized_currency,
        allocation_type=allocation_type,
        reconciliation_run_id=run_id,
    )
    db.add(allocation)
    db.flush()
    invoice_totals[invoice.id] = invoice_totals.get(
        invoice.id, Decimal("0.00")
    ) + amount
    transaction_totals[transaction.id] = transaction_totals.get(
        transaction.id, Decimal("0.00")
    ) + amount
    return allocation


def _transaction_status(
    transaction: BankTransaction,
    allocated_amount: Decimal,
    *,
    has_pending_candidate: bool,
) -> str:
    if transaction.direction != "debit":
        return "requires_review" if has_pending_candidate else "unallocated"
    if allocated_amount == transaction.amount:
        return "fully_allocated"
    if has_pending_candidate:
        return "requires_review"
    if allocated_amount == 0:
        return "unallocated"
    if allocated_amount < transaction.amount:
        return "partially_allocated"
    return "requires_review"


def _run_summary(
    db: Session,
    transactions: list[BankTransaction],
    *,
    run_id: UUID,
    automatic_allocation_count: int,
) -> dict[str, Any]:
    _, transaction_totals = _allocated_totals(db)
    pending_transaction_ids = set(
        db.scalars(
            select(ReconciliationCandidate.bank_transaction_id).where(
                ReconciliationCandidate.reconciliation_run_id == run_id,
                ReconciliationCandidate.status == "pending",
            )
        ).all()
    )
    states = Counter(
        _transaction_status(
            transaction,
            transaction_totals.get(transaction.id, Decimal("0.00")),
            has_pending_candidate=transaction.id in pending_transaction_ids,
        )
        for transaction in transactions
    )
    return {
        "candidate_count": db.scalar(
            select(func.count()).select_from(ReconciliationCandidate)
            .where(ReconciliationCandidate.reconciliation_run_id == run_id)
        )
        or 0,
        "automatic_allocation_count": automatic_allocation_count,
        "fully_allocated_transactions": states["fully_allocated"],
        "partially_allocated_transactions": states["partially_allocated"],
        "unallocated_transactions": states["unallocated"],
        "requires_review_transactions": states["requires_review"],
    }


def _mark_run_failed(db: Session, run_id: UUID, error: Exception) -> None:
    try:
        run = db.get(ReconciliationRun, run_id)
        if run is None:
            return
        run.status = "failed"
        run.completed_at = datetime.now(UTC)
        run.error_details = {"error_type": type(error).__name__}
        db.commit()
    except SQLAlchemyError:
        db.rollback()
        logger.exception("Could not persist failed reconciliation run")


def run_reconciliation(
    db: Session, *, date_window_days: int = 30
) -> ReconciliationRun:
    if date_window_days < 0 or date_window_days > 365:
        raise ValueError("date_window_days must be between 0 and 365")
    run = ReconciliationRun(
        status="running",
        algorithm_version=ALGORITHM_VERSION,
        summary={},
    )
    db.add(run)
    try:
        db.commit()
    except SQLAlchemyError as exc:
        db.rollback()
        raise ReconciliationPersistenceError from exc

    automatic_allocation_count = 0
    try:
        _begin_write(db)
        invoices, transactions = _lock_all_financial_rows(db)
        invoice_totals, transaction_totals = _allocated_totals(db)
        invoice_by_id = {invoice.id: invoice for invoice in invoices}
        for transaction in sorted(
            transactions,
            key=lambda item: (
                item.transaction_date,
                item.source_row_number,
                str(item.id),
            ),
        ):
            transaction_remaining = transaction.amount - transaction_totals.get(
                transaction.id, Decimal("0.00")
            )
            if transaction_remaining <= 0:
                continue
            matches = _candidate_matches(
                transaction,
                invoices,
                {
                    invoice.id: invoice.total_amount
                    - invoice_totals.get(invoice.id, Decimal("0.00"))
                    for invoice in invoices
                },
                transaction_remaining,
                date_window_days=date_window_days,
            )
            if not matches:
                if transaction.direction == "debit" or _is_refund_or_reversal(
                    transaction
                ):
                    is_refund_or_reversal = _is_refund_or_reversal(transaction)
                    db.add(
                        _make_candidate(
                            run=run,
                            invoice=None,
                            transaction=transaction,
                            amount=None,
                            reasons=(
                                ["refund_or_reversal"]
                                if is_refund_or_reversal
                                else ["no_eligible_invoice_match"]
                            ),
                            rule=(
                                "refund_or_reversal"
                                if is_refund_or_reversal
                                else "unmatched"
                            ),
                            score=0,
                            warnings=(
                                ["Refunds and reversals are not eligible for invoice allocations"]
                                if is_refund_or_reversal
                                else ["Transaction has no supported invoice match"]
                            ),
                        )
                    )
                continue

            ref_matches = [item for item in matches if item["reference"]]
            candidate_matches = ref_matches or matches
            same_reference_duplicates = len(
                {
                    (
                        item["invoice"].vendor_id,
                        item["invoice"].invoice_number,
                        item["invoice"].currency,
                    )
                    for item in candidate_matches
                }
            ) < len(candidate_matches)
            duplicate_invoice_reference = len(
                {item["invoice"].invoice_number for item in candidate_matches}
            ) < len(candidate_matches)
            invoice_balances = {
                item["invoice"].id: item["invoice"].total_amount
                - invoice_totals.get(item["invoice"].id, Decimal("0.00"))
                for item in candidate_matches
            }
            total_referenced_balance = sum(
                invoice_balances.values(), start=Decimal("0.00")
            )
            multi_invoice_underfunded = (
                len(candidate_matches) > 1
                and transaction_remaining < total_referenced_balance
            )
            can_suggest_multi = (
                len(candidate_matches) <= 1
                or transaction_remaining >= total_referenced_balance
            )
            candidate_rows: list[tuple[ReconciliationCandidate, dict[str, Any]]] = []
            for match in candidate_matches:
                invoice = match["invoice"]
                warnings: list[str] = []
                if same_reference_duplicates or duplicate_invoice_reference:
                    warnings.append(
                        "This invoice reference maps to multiple invoices"
                    )
                if not match["date_match"]:
                    warnings.append(
                        "Transaction date is outside the configured matching window"
                    )
                if _is_refund_or_reversal(transaction):
                    warnings.append(
                        "Refunds and reversals are not eligible for invoice allocations"
                    )
                elif transaction.direction != "debit":
                    warnings.append(
                        "Only debit transactions are eligible for invoice allocations"
                    )
                if transaction.currency != invoice.currency:
                    warnings.append("Transaction and invoice currencies do not match")
                if invoice_balances[invoice.id] <= 0:
                    warnings.append(
                        "Invoice is already fully allocated; this may be a duplicate payment"
                    )
                if match["vendor_match"] is False:
                    mentioned_vendor = any(
                        _vendor_match(
                            _transaction_text(transaction), vendor.normalized_name
                        )
                        for vendor in (item.vendor for item in invoices)
                    )
                    if mentioned_vendor:
                        warnings.append(
                            "Transaction narration identifies a different vendor"
                        )
                if (
                    len(candidate_matches) == 1
                    and transaction_remaining > invoice_balances[invoice.id]
                    and invoice_balances[invoice.id] > 0
                ):
                    warnings.append(
                        "Excess transaction balance will remain unapplied"
                    )
                if multi_invoice_underfunded:
                    warnings.append(
                        "Transaction amount cannot cover all referenced invoices; allocation needs review"
                    )
                proposed_amount: Decimal | None = None
                if (
                    transaction.direction == "debit"
                    and transaction.currency == invoice.currency
                    and invoice_balances[invoice.id] > 0
                    and can_suggest_multi
                ):
                    proposed_amount = min(
                        transaction_remaining, invoice_balances[invoice.id]
                    )
                candidate = _make_candidate(
                    run=run,
                    invoice=invoice,
                    transaction=transaction,
                    amount=proposed_amount,
                    reasons=match["reasons"],
                    rule=match["rule"],
                    score=match["score"],
                    warnings=warnings,
                )
                db.add(candidate)
                candidate_rows.append((candidate, match))
            db.flush()

            has_blocking_warning = any(
                warning
                for candidate, _ in candidate_rows
                for warning in candidate.ambiguity_warnings
                if warning
                not in {
                    "Excess transaction balance will remain unapplied",
                    "Transaction date is outside the configured matching window",
                }
            )
            can_auto_allocate = (
                transaction.direction == "debit"
                and not _is_refund_or_reversal(transaction)
                and bool(ref_matches)
                and not has_blocking_warning
                and not multi_invoice_underfunded
                and len(
                    {
                        item["invoice"].invoice_number
                        for item in candidate_matches
                    }
                )
                == len(candidate_matches)
            )
            if can_auto_allocate:
                for candidate, _ in candidate_rows:
                    if candidate.proposed_amount is None:
                        continue
                    invoice = invoice_by_id[candidate.invoice_id]
                    _write_allocation(
                        db,
                        invoice=invoice,
                        transaction=transaction,
                        amount=candidate.proposed_amount,
                        currency=candidate.currency,
                        allocation_type="automatic",
                        run_id=run.id,
                        invoice_totals=invoice_totals,
                        transaction_totals=transaction_totals,
                    )
                    candidate.status = "allocated"
                    automatic_allocation_count += 1

        db.flush()
        run.status = "completed"
        run.completed_at = datetime.now(UTC)
        run.summary = _run_summary(
            db,
            transactions,
            run_id=run.id,
            automatic_allocation_count=automatic_allocation_count,
        )
        db.commit()
        return run
    except SQLAlchemyError as exc:
        db.rollback()
        _mark_run_failed(db, run.id, exc)
        raise ReconciliationPersistenceError from exc


def list_reconciliation_runs(
    db: Session, *, limit: int, offset: int
) -> tuple[list[ReconciliationRun], int]:
    try:
        total = db.scalar(select(func.count()).select_from(ReconciliationRun)) or 0
        items = list(
            db.scalars(
                select(ReconciliationRun)
                .order_by(ReconciliationRun.started_at.desc(), ReconciliationRun.id)
                .limit(limit)
                .offset(offset)
            ).all()
        )
        return items, total
    except SQLAlchemyError as exc:
        raise ReconciliationPersistenceError from exc


def get_reconciliation_run(
    db: Session, run_id: UUID
) -> ReconciliationRun | None:
    try:
        return db.get(ReconciliationRun, run_id)
    except SQLAlchemyError as exc:
        raise ReconciliationPersistenceError from exc


def list_reconciliation_candidates(
    db: Session,
    *,
    limit: int,
    offset: int,
    run_id: UUID | None = None,
    status: str | None = None,
) -> tuple[list[ReconciliationCandidate], int]:
    filters = []
    if run_id is not None:
        filters.append(ReconciliationCandidate.reconciliation_run_id == run_id)
    if status is not None:
        filters.append(ReconciliationCandidate.status == status)
    try:
        if run_id is not None and db.get(ReconciliationRun, run_id) is None:
            raise ReconciliationNotFoundError("Reconciliation run not found")
        total = (
            db.scalar(
                select(func.count())
                .select_from(ReconciliationCandidate)
                .where(*filters)
            )
            or 0
        )
        has_invoice_order = case(
            (ReconciliationCandidate.invoice_id.is_not(None), 0),
            else_=1,
        )
        allocation_priority = case(
            (ReconciliationCandidate.status == "allocated", 0),
            (ReconciliationCandidate.status == "pending", 1),
            else_=2,
        )
        items = list(
            db.scalars(
                select(ReconciliationCandidate)
                .options(
                    selectinload(ReconciliationCandidate.invoice),
                    selectinload(ReconciliationCandidate.bank_transaction),
                    selectinload(ReconciliationCandidate.review_events),
                )
                .where(*filters)
                .order_by(
                    has_invoice_order.asc(),
                    allocation_priority.asc(),
                    ReconciliationCandidate.matching_score.desc(),
                    ReconciliationCandidate.created_at.desc(),
                    ReconciliationCandidate.id.asc(),
                )
                .limit(limit)
                .offset(offset)
            ).all()
        )
        return items, total
    except SQLAlchemyError as exc:
        raise ReconciliationPersistenceError from exc


def create_manual_allocation(
    db: Session, request: AllocationCreate
) -> PaymentAllocation:
    try:
        _begin_write(db)
        invoice, transaction = _lock_specific_financial_rows(
            db, request.invoice_id, request.bank_transaction_id
        )
        if invoice is None:
            raise ReconciliationNotFoundError("Invoice not found")
        if transaction is None:
            raise ReconciliationNotFoundError("Bank transaction not found")
        invoice_totals, transaction_totals = _allocated_totals(db)
        now = datetime.now(UTC)
        run = ReconciliationRun(
            status="completed",
            started_at=now,
            completed_at=now,
            algorithm_version="manual-v1",
            summary={"manual_allocations": 1},
        )
        db.add(run)
        db.flush()
        allocation = _write_allocation(
            db,
            invoice=invoice,
            transaction=transaction,
            amount=request.allocated_amount,
            currency=request.currency,
            allocation_type="manual",
            run_id=run.id,
            invoice_totals=invoice_totals,
            transaction_totals=transaction_totals,
        )
        db.commit()
        return allocation
    except ReconciliationNotFoundError:
        db.rollback()
        raise
    except ReconciliationConflictError:
        db.rollback()
        raise
    except SQLAlchemyError as exc:
        db.rollback()
        raise ReconciliationPersistenceError from exc


def review_candidate(
    db: Session,
    *,
    candidate_id: UUID,
    request: CandidateReviewRequest,
) -> tuple[ReconciliationCandidate, CandidateReviewEvent, PaymentAllocation | None]:
    if db.in_transaction():
        raise ReconciliationConflictError(
            "Candidate reviews require a fresh database transaction"
        )
    try:
        if db.get_bind().dialect.name == "sqlite":
            db.connection().exec_driver_sql("BEGIN IMMEDIATE")
        else:
            db.begin()
        candidate = db.scalar(
            select(ReconciliationCandidate).where(
                ReconciliationCandidate.id == candidate_id
            ).with_for_update()
        )
        if candidate is None:
            raise ReconciliationNotFoundError("Candidate not found")
        if candidate.status != "pending":
            raise ReconciliationConflictError(
                "Only pending candidates can be reviewed"
            )
        invoice: Invoice | None = None
        transaction: BankTransaction | None = None
        allocation: PaymentAllocation | None = None
        if request.action == "approve":
            if candidate.invoice_id is None:
                raise ReconciliationConflictError(
                    "An unmatched transaction candidate cannot be approved"
                )
            invoice, transaction = _lock_specific_financial_rows(
                db, candidate.invoice_id, candidate.bank_transaction_id
            )
            if invoice is None or transaction is None:
                raise ReconciliationNotFoundError(
                    "Candidate invoice or transaction no longer exists"
                )
            invoice_totals, transaction_totals = _allocated_totals(db)
            amount = request.allocated_amount or candidate.proposed_amount
            if amount is None:
                raise ReconciliationConflictError(
                    "An allocation amount is required for this candidate"
                )
            allocation = _write_allocation(
                db,
                invoice=invoice,
                transaction=transaction,
                amount=amount,
                currency=candidate.currency,
                allocation_type="approved",
                run_id=candidate.reconciliation_run_id,
                invoice_totals=invoice_totals,
                transaction_totals=transaction_totals,
            )
            candidate.status = "allocated"
            event_action = "approved"
        elif request.action == "reject":
            candidate.status = "rejected"
            event_action = "rejected"
        else:
            candidate.status = "left_unmatched"
            event_action = "left_unmatched"
        event = CandidateReviewEvent(
            candidate_id=candidate.id,
            action=event_action,
            reviewer=request.reviewer.strip(),
            notes=request.notes.strip() if request.notes else None,
            allocation_id=allocation.id if allocation is not None else None,
        )
        db.add(event)
        db.commit()
        return candidate, event, allocation
    except (ReconciliationNotFoundError, ReconciliationConflictError):
        db.rollback()
        raise
    except SQLAlchemyError as exc:
        db.rollback()
        raise ReconciliationPersistenceError from exc


def get_invoice_payments(db: Session, invoice_id: UUID) -> dict[str, Any] | None:
    try:
        invoice = db.get(Invoice, invoice_id)
        if invoice is None:
            return None
        allocations = list(
            db.scalars(
                select(PaymentAllocation)
                .where(PaymentAllocation.invoice_id == invoice_id)
                .order_by(PaymentAllocation.created_at, PaymentAllocation.id)
            ).all()
        )
        allocated_amount = sum(
            (item.allocated_amount for item in allocations), start=Decimal("0.00")
        )
        remaining_amount = invoice.total_amount - allocated_amount
        has_pending_candidate = (
            db.scalar(
                select(func.count())
                .select_from(ReconciliationCandidate)
                .where(
                    ReconciliationCandidate.invoice_id == invoice_id,
                    ReconciliationCandidate.status == "pending",
                )
            )
            or 0
        ) > 0
        if remaining_amount < 0:
            payment_status = "overpaid"
        elif has_pending_candidate:
            payment_status = "requires_review"
        elif allocated_amount == 0:
            payment_status = "unpaid"
        elif remaining_amount == 0:
            payment_status = "paid"
        else:
            payment_status = "partially_paid"
        return {
            "invoice_id": invoice.id,
            "invoice_amount": invoice.total_amount,
            "allocated_amount": allocated_amount,
            "remaining_amount": remaining_amount,
            "currency": invoice.currency,
            "payment_status": payment_status,
            "allocations": allocations,
        }
    except SQLAlchemyError as exc:
        raise ReconciliationPersistenceError from exc


def get_transaction_allocation_status(
    db: Session, transaction_id: UUID
) -> dict[str, Any] | None:
    try:
        transaction = db.get(BankTransaction, transaction_id)
        if transaction is None:
            return None
        allocated_amount = db.scalar(
            select(func.coalesce(func.sum(PaymentAllocation.allocated_amount), 0)).where(
                PaymentAllocation.bank_transaction_id == transaction_id
            )
        ) or Decimal("0.00")
        latest_run_id = db.scalar(
            select(ReconciliationRun.id)
            .where(
                ReconciliationRun.status == "completed",
                ReconciliationRun.algorithm_version != "manual-v1",
            )
            .order_by(
                ReconciliationRun.completed_at.desc(),
                ReconciliationRun.started_at.desc(),
                ReconciliationRun.id.desc(),
            )
            .limit(1)
        )
        pending_filters = [
            ReconciliationCandidate.bank_transaction_id == transaction_id,
            ReconciliationCandidate.status == "pending",
        ]
        if latest_run_id is not None:
            pending_filters.append(
                ReconciliationCandidate.reconciliation_run_id == latest_run_id
            )
        has_pending = (
            db.scalar(
                select(func.count())
                .select_from(ReconciliationCandidate)
                .where(*pending_filters)
            )
            or 0
        ) > 0
        return {
            "bank_transaction_id": transaction.id,
            "transaction_amount": transaction.amount,
            "allocated_amount": allocated_amount,
            "remaining_amount": transaction.amount - allocated_amount,
            "currency": transaction.currency,
            "allocation_status": _transaction_status(
                transaction,
                allocated_amount,
                has_pending_candidate=has_pending,
            ),
        }
    except SQLAlchemyError as exc:
        raise ReconciliationPersistenceError from exc
