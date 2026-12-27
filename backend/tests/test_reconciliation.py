import asyncio
import hashlib
import json
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from threading import Barrier
from uuid import UUID, uuid4

import httpx
import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.auth.clerk import get_current_user
from app.core.config import Settings, get_settings
from app.db.base import Base
from app.db.session import get_db
from app.main import app
from app.models import (
    BankTransaction,
    CandidateReviewEvent,
    Document,
    DocumentExtraction,
    Invoice,
    PaymentAllocation,
    ReconciliationCandidate,
    User,
    Vendor,
)
from app.schemas.reconciliation import AllocationCreate, CandidateReviewRequest
from app.services.reconciliation import (
    ReconciliationConflictError,
    create_manual_allocation,
    get_invoice_payments,
    get_transaction_allocation_status,
    list_reconciliation_candidates,
    review_candidate,
    run_reconciliation,
)


@pytest.fixture
def api_database(tmp_path: Path) -> Iterator[sessionmaker[Session]]:
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)

    def override_get_db() -> Iterator[Session]:
        with factory() as db:
            yield db

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_current_user] = lambda: User(
        id=uuid4(),
        clerk_user_id="clerk_test_user",
        email="tester@ledgerlens.test",
        first_name="Test",
        last_name="User",
        is_active=True,
    )
    app.dependency_overrides[get_settings] = lambda: Settings(
        postgres_db="test",
        postgres_user="test",
        postgres_password="test",
        upload_dir=tmp_path / "uploads",
    )
    try:
        yield factory
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def _seed_records(
    factory: sessionmaker[Session],
    *,
    invoices: list[dict],
    transactions: list[dict],
) -> tuple[dict[str, UUID], dict[str, UUID]]:
    invoice_ids: dict[str, UUID] = {}
    transaction_ids: dict[str, UUID] = {}
    with factory() as db:
        vendor_by_name: dict[str, Vendor] = {}
        for item in invoices:
            vendor_name = item.get("vendor", "Asterline Industrial Supply")
            vendor = vendor_by_name.get(vendor_name)
            if vendor is None:
                vendor = Vendor(
                    normalized_name=vendor_name.casefold(),
                    display_name=vendor_name,
                )
                db.add(vendor)
                db.flush()
                vendor_by_name[vendor_name] = vendor
            document_id = uuid4()
            extraction_id = uuid4()
            db.add(
                Document(
                    id=document_id,
                    original_filename=f"{item['key']}.pdf",
                    storage_key=document_id.hex,
                    document_type="invoice_pdf",
                    file_size=20,
                    mime_type="application/pdf",
                    sha256_hash=hashlib.sha256(document_id.bytes).hexdigest(),
                    processing_status="completed",
                )
            )
            db.add(
                DocumentExtraction(
                    id=extraction_id,
                    document_id=document_id,
                    extraction_version=1,
                    extraction_status="completed",
                    raw_extraction={},
                    validation_errors=[],
                    extracted_at=datetime.now(UTC),
                )
            )
            db.flush()
            invoice_id = uuid4()
            db.add(
                Invoice(
                    id=invoice_id,
                    vendor_id=vendor.id,
                    invoice_number=item["number"],
                    invoice_date=item.get("date", date(2026, 3, 10)),
                    due_date=None,
                    currency=item.get("currency", "INR"),
                    total_amount=Decimal(item["amount"]),
                    source_document_id=document_id,
                    extraction_id=extraction_id,
                )
            )
            invoice_ids[item["key"]] = invoice_id

        statement_id = uuid4()
        statement_extraction_id = uuid4()
        db.add(
            Document(
                id=statement_id,
                original_filename="statement.csv",
                storage_key=statement_id.hex,
                document_type="bank_statement_csv",
                file_size=20,
                mime_type="text/csv",
                sha256_hash=hashlib.sha256(statement_id.bytes).hexdigest(),
                processing_status="completed",
            )
        )
        db.add(
            DocumentExtraction(
                id=statement_extraction_id,
                document_id=statement_id,
                extraction_version=1,
                extraction_status="completed",
                raw_extraction={},
                validation_errors=[],
                extracted_at=datetime.now(UTC),
            )
        )
        db.flush()
        for index, item in enumerate(transactions, start=2):
            transaction_id = uuid4()
            db.add(
                BankTransaction(
                    id=transaction_id,
                    transaction_date=item.get("date", date(2026, 3, 12)),
                    description=item.get("description"),
                    reference_number=item.get("reference"),
                    direction=item.get("direction", "debit"),
                    amount=Decimal(item["amount"]),
                    currency=item.get("currency", "INR"),
                    source_document_id=statement_id,
                    extraction_id=statement_extraction_id,
                    source_row_number=index,
                )
            )
            transaction_ids[item["key"]] = transaction_id
        db.commit()
    return invoice_ids, transaction_ids


def _dataset_factory(
    factory: sessionmaker[Session],
) -> tuple[dict[str, UUID], dict[str, UUID], dict, list[dict]]:
    data_path = Path(__file__).parents[1] / "data/synthetic/canonical_data.json"
    ground_truth_path = Path(__file__).parents[1] / "data/synthetic/ground_truth.json"
    canonical = json.loads(data_path.read_text(encoding="utf-8"))
    ground_truth = json.loads(ground_truth_path.read_text(encoding="utf-8"))
    invoice_data = [
        {
            "key": item["invoice_id"],
            "number": item["invoice_number"],
            "amount": item["total_amount"],
            "currency": item["currency"],
            "date": date.fromisoformat(item["issue_date"]),
            "vendor": item["vendor_name"],
        }
        for item in canonical["invoices"]
    ]
    transaction_data = [
        {
            "key": item["transaction_id"],
            "amount": item["amount"],
            "currency": item["currency"],
            "date": date.fromisoformat(item["transaction_date"]),
            "description": item["description"],
            "reference": item["reference"],
            "direction": item["direction"],
        }
        for item in canonical["transactions"]
    ]
    invoice_ids, transaction_ids = _seed_records(
        factory,
        invoices=invoice_data,
        transactions=transaction_data,
    )
    return invoice_ids, transaction_ids, canonical, ground_truth


def test_synthetic_ground_truth_matching_precision_recall_and_false_positives(
    api_database: sessionmaker[Session],
) -> None:
    invoice_ids, transaction_ids, canonical, ground_truth = _dataset_factory(
        api_database
    )
    with api_database() as db:
        run = run_reconciliation(db)
        actual = {
            (
                next(key for key, value in invoice_ids.items() if value == row.invoice_id),
                next(
                    key
                    for key, value in transaction_ids.items()
                    if value == row.bank_transaction_id
                ),
                row.allocated_amount,
            )
            for row in db.scalars(select(PaymentAllocation)).all()
        }
        expected = {
            (
                row["invoice_id"],
                row["transaction_id"],
                Decimal(row["amount"]),
            )
            for row in canonical["payment_allocations"]
        }
        true_positives = actual & expected
        false_positives = actual - expected
        false_negatives = expected - actual
        precision = Decimal(len(true_positives)) / Decimal(len(actual))
        recall = Decimal(len(true_positives)) / Decimal(len(expected))

        scenario_by_type = {item["scenario_type"]: item for item in ground_truth}
        prohibited_transactions = {
            scenario_by_type["unmatched_bank_payment"]["related_transaction_ids"][0],
            scenario_by_type["duplicate_supplier_payment"]["related_transaction_ids"][1],
            scenario_by_type["refund_or_reversal"]["related_transaction_ids"][1],
        }
        actual_transaction_keys = {item[1] for item in actual}
        assert not prohibited_transactions & actual_transaction_keys
        assert run.status == "completed"
        assert precision == Decimal("1")
        assert len(false_positives) == 0
        assert len(false_negatives) == 1
        assert false_negatives == {
            ("INV-0001", "TXN-0002", Decimal("29201.79"))
        }
        assert recall == Decimal(len(expected) - 1) / Decimal(len(expected))
        assert run.summary["automatic_allocation_count"] == len(actual)
        amount_mismatch_tx = get_transaction_allocation_status(
            db, transaction_ids["TXN-0159"]
        )
        assert amount_mismatch_tx is not None
        assert amount_mismatch_tx["allocation_status"] == "partially_allocated"
        assert amount_mismatch_tx["remaining_amount"] == Decimal("12.34")
        print(
            "Synthetic allocation evaluation: "
            f"precision={precision:.4f}, recall={recall:.4f}, "
            f"false_positives={len(false_positives)}, "
            f"false_negatives={len(false_negatives)}"
        )


def test_exact_reference_partial_split_and_many_to_many_allocations(
    api_database: sessionmaker[Session],
) -> None:
    invoice_ids, transaction_ids = _seed_records(
        api_database,
        invoices=[
            {"key": "split", "number": "AP-100", "amount": "100.00"},
            {"key": "first", "number": "AP-200", "amount": "40.00"},
            {
                "key": "second",
                "number": "BP-200",
                "amount": "60.00",
                "vendor": "Harborlight Cleaning Supply",
            },
        ],
        transactions=[
            {"key": "part_one", "reference": "AP-100", "amount": "40.00"},
            {"key": "part_two", "reference": "AP-100", "amount": "60.00"},
            {
                "key": "bulk",
                "reference": "BULK-AP-200-BP-200",
                "description": "BULK SETTLEMENT AP-200 AND BP-200",
                "amount": "100.00",
            },
        ],
    )
    with api_database() as db:
        run = run_reconciliation(db)
        allocations = db.scalars(select(PaymentAllocation)).all()
        split_payment = get_invoice_payments(db, invoice_ids["split"])
        transaction_status = get_transaction_allocation_status(
            db, transaction_ids["bulk"]
        )

    assert run.status == "completed"
    assert len(allocations) == 4
    assert split_payment is not None
    assert split_payment["allocated_amount"] == Decimal("100.00")
    assert split_payment["payment_status"] == "paid"
    assert transaction_status is not None
    assert transaction_status["allocation_status"] == "fully_allocated"
    assert {
        row.invoice_id for row in allocations if row.bank_transaction_id == transaction_ids["bulk"]
    } == {invoice_ids["first"], invoice_ids["second"]}
    assert {
        row.bank_transaction_id
        for row in allocations
        if row.invoice_id == invoice_ids["split"]
    } == {transaction_ids["part_one"], transaction_ids["part_two"]}


def test_partial_payment_calculates_invoice_status_from_allocations(
    api_database: sessionmaker[Session],
) -> None:
    invoice_ids, _ = _seed_records(
        api_database,
        invoices=[{"key": "partial", "number": "AP-150", "amount": "100.00"}],
        transactions=[{"key": "partial_tx", "reference": "AP-150", "amount": "40.00"}],
    )
    with api_database() as db:
        run_reconciliation(db)
        payment = get_invoice_payments(db, invoice_ids["partial"])

    assert payment is not None
    assert payment["allocated_amount"] == Decimal("40.00")
    assert payment["remaining_amount"] == Decimal("60.00")
    assert payment["payment_status"] == "partially_paid"


def test_amount_date_vendor_evidence_stays_candidate_only(
    api_database: sessionmaker[Session],
) -> None:
    invoice_ids, transaction_ids = _seed_records(
        api_database,
        invoices=[
            {"key": "amount", "number": "AP-300", "amount": "25.00"},
            {
                "key": "vendor",
                "number": "BP-301",
                "amount": "30.00",
                "vendor": "Harborlight Cleaning Supply",
            },
        ],
        transactions=[
            {
                "key": "amount_match",
                "reference": "UTR-1",
                "amount": "25.00",
                "date": date(2026, 3, 11),
                "description": "SUPPLIER PAYMENT",
            },
            {
                "key": "vendor_conflict",
                "reference": "AP-300",
                "amount": "25.00",
                "date": date(2026, 3, 12),
                "description": "PAYMENT TO HARBORLIGHT CLEANING SUPPLY FOR AP-300",
            },
        ],
    )
    with api_database() as db:
        run = run_reconciliation(db)
        candidates, total = list_reconciliation_candidates(
            db, limit=20, offset=0, run_id=run.id
        )
        allocations = db.scalars(select(PaymentAllocation)).all()

    amount_candidate = next(
        item for item in candidates if item.bank_transaction_id == transaction_ids["amount_match"]
    )
    vendor_candidate = next(
        item
        for item in candidates
        if item.bank_transaction_id == transaction_ids["vendor_conflict"]
    )
    with api_database() as db:
        amount_payment_status = get_invoice_payments(db, invoice_ids["amount"])
    assert total == 2
    assert allocations == []
    assert amount_payment_status is not None
    assert amount_payment_status["payment_status"] == "requires_review"
    assert amount_candidate.matching_rule == "amount_date"
    assert "exact_amount_match" in amount_candidate.matching_reasons
    assert vendor_candidate.invoice_id == invoice_ids["amount"]
    assert any("different vendor" in warning for warning in vendor_candidate.ambiguity_warnings)


def test_duplicate_candidate_refund_and_currency_mismatch_are_not_allocated(
    api_database: sessionmaker[Session],
) -> None:
    _, transaction_ids = _seed_records(
        api_database,
        invoices=[
            {"key": "paid", "number": "AP-400", "amount": "100.00"},
            {
                "key": "currency",
                "number": "AP-401",
                "amount": "50.00",
                "currency": "INR",
            },
        ],
        transactions=[
            {"key": "original", "reference": "AP-400", "amount": "100.00"},
            {"key": "duplicate", "reference": "AP-400", "amount": "100.00"},
            {
                "key": "refund",
                "reference": "AP-400",
                "amount": "100.00",
                "direction": "credit",
                "description": "REVERSAL OF AP-400",
                "date": date(2026, 3, 20),
            },
            {
                "key": "debit_reversal",
                "reference": "AP-400",
                "amount": "100.00",
                "direction": "debit",
                "description": "REVERSAL OF AP-400",
                "date": date(2026, 3, 21),
            },
            {
                "key": "currency_mismatch",
                "reference": "AP-401",
                "amount": "50.00",
                "currency": "USD",
            },
        ],
    )
    with api_database() as db:
        run = run_reconciliation(db)
        candidates, _ = list_reconciliation_candidates(
            db, limit=20, offset=0, run_id=run.id
        )
        allocations = db.scalars(select(PaymentAllocation)).all()

    assert len(allocations) == 1
    assert allocations[0].bank_transaction_id == transaction_ids["original"]
    duplicate = next(
        item for item in candidates if item.bank_transaction_id == transaction_ids["duplicate"]
    )
    refund = next(
        item for item in candidates if item.bank_transaction_id == transaction_ids["refund"]
    )
    debit_reversal = next(
        item
        for item in candidates
        if item.bank_transaction_id == transaction_ids["debit_reversal"]
    )
    mismatch = next(
        item
        for item in candidates
        if item.bank_transaction_id == transaction_ids["currency_mismatch"]
    )
    assert any("duplicate payment" in warning for warning in duplicate.ambiguity_warnings)
    assert "refund_or_reversal" == refund.matching_rule
    assert refund.status == "pending"
    assert any("not eligible" in warning for warning in refund.ambiguity_warnings)
    assert debit_reversal.matching_rule == "refund_or_reversal"
    assert debit_reversal.status == "pending"
    assert mismatch.proposed_amount is None
    assert any("currencies do not match" in warning for warning in mismatch.ambiguity_warnings)


def test_ambiguous_candidates_can_be_approved_or_rejected_with_audit(
    api_database: sessionmaker[Session],
) -> None:
    invoice_ids, _ = _seed_records(
        api_database,
        invoices=[
            {"key": "first", "number": "AP-500", "amount": "50.00"},
            {"key": "second", "number": "AP-501", "amount": "80.00"},
        ],
        transactions=[
            {
                "key": "ambiguous",
                "reference": "UTR-500",
                "amount": "50.00",
                "description": "PAYMENT TO ASTERLINE INDUSTRIAL SUPPLY",
                "date": date(2026, 3, 11),
            },
            {
                "key": "unmatched",
                "reference": "UTR-UNMATCHED",
                "amount": "15.00",
                "description": "UTILITY AUTOPAY",
                "date": date(2026, 3, 12),
            },
        ],
    )
    with api_database() as db:
        run = run_reconciliation(db)
        candidates, _ = list_reconciliation_candidates(
            db, limit=20, offset=0, run_id=run.id
        )
        assert len(candidates) == 3
        first_candidate = next(
            item for item in candidates if item.invoice_id == invoice_ids["first"]
        )
        second_candidate = next(
            item for item in candidates if item.invoice_id == invoice_ids["second"]
        )
        unmatched_candidate = next(item for item in candidates if item.invoice_id is None)
        db.commit()

        async def submit_reviews() -> tuple[
            httpx.Response, httpx.Response, httpx.Response
        ]:
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app),
                base_url="http://test",
            ) as client:
                approved_response = await client.post(
                    f"/api/v1/reconciliation/candidates/{first_candidate.id}/review",
                    json={
                        "action": "approve",
                        "allocated_amount": "50.00",
                        "reviewer": "finance operator",
                        "notes": "Confirmed against remittance advice",
                    },
                )
                rejected_response = await client.post(
                    f"/api/v1/reconciliation/candidates/{second_candidate.id}/review",
                    json={"action": "reject", "notes": "Wrong invoice"},
                )
                unmatched_response = await client.post(
                    f"/api/v1/reconciliation/candidates/{unmatched_candidate.id}/review",
                    json={"action": "leave_unmatched"},
                )
            return approved_response, rejected_response, unmatched_response

        approved_response, rejected_response, unmatched_response = asyncio.run(
            submit_reviews()
        )
        events = db.scalars(
            select(CandidateReviewEvent).order_by(CandidateReviewEvent.created_at)
        ).all()

    approved_result = approved_response.json()
    rejected_result = rejected_response.json()
    assert approved_response.status_code == 200
    assert approved_result["candidate"]["status"] == "allocated"
    assert approved_result["allocation"]["invoice_id"] == str(invoice_ids["first"])
    assert approved_result["action"] == "approved"
    assert approved_result["candidate"]["review_events"][0]["reviewer"] == "finance operator"
    assert rejected_response.status_code == 200
    assert rejected_result["candidate"]["status"] == "rejected"
    assert rejected_result["action"] == "rejected"
    assert unmatched_response.status_code == 200
    assert unmatched_response.json()["candidate"]["status"] == "left_unmatched"
    assert unmatched_response.json()["action"] == "left_unmatched"
    assert [item.action for item in events] == [
        "approved",
        "rejected",
        "left_unmatched",
    ]


def test_repeated_runs_do_not_duplicate_allocations_and_api_exposes_payment_status(
    api_database: sessionmaker[Session],
) -> None:
    invoice_ids, transaction_ids = _seed_records(
        api_database,
        invoices=[{"key": "api", "number": "AP-600", "amount": "75.00"}],
        transactions=[{"key": "api_tx", "reference": "AP-600", "amount": "75.00"}],
    )

    async def request_api() -> tuple[
        httpx.Response,
        httpx.Response,
        httpx.Response,
        httpx.Response,
        httpx.Response,
        httpx.Response,
    ]:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test",
        ) as client:
            started = await client.post("/api/v1/reconciliation/run")
            run_id = started.json()["id"]
            detail = await client.get(f"/api/v1/reconciliation/runs/{run_id}")
            payments = await client.get(
                f"/api/v1/invoices/{invoice_ids['api']}/payments"
            )
            runs = await client.get("/api/v1/reconciliation/runs?limit=10")
            candidates = await client.get(
                f"/api/v1/reconciliation/candidates?run_id={run_id}"
            )
            transaction_status = await client.get(
                f"/api/v1/reconciliation/transactions/{transaction_ids['api_tx']}/status"
            )
        return started, detail, payments, runs, candidates, transaction_status

    started, detail, payments, runs, candidates, transaction_status_response = (
        asyncio.run(request_api())
    )
    with api_database() as db:
        repeated_run = run_reconciliation(db)
        allocation_count = db.scalar(
            select(func.count()).select_from(PaymentAllocation)
        )
        transaction_status = get_transaction_allocation_status(
            db, transaction_ids["api_tx"]
        )

    assert started.status_code == 201
    assert detail.status_code == 200
    assert payments.status_code == 200
    assert payments.json()["payment_status"] == "paid"
    assert runs.status_code == 200
    assert runs.json()["total"] == 1
    assert candidates.status_code == 200
    assert candidates.json()["total"] == 1
    assert transaction_status_response.status_code == 200
    assert transaction_status_response.json()["allocation_status"] == "fully_allocated"
    assert repeated_run.summary["candidate_count"] == 0
    assert allocation_count == 1
    assert transaction_status is not None
    assert transaction_status["allocation_status"] == "fully_allocated"


def test_manual_allocation_rejects_currency_and_overallocation(
    api_database: sessionmaker[Session],
) -> None:
    invoice_ids, transaction_ids = _seed_records(
        api_database,
        invoices=[{"key": "limited", "number": "AP-700", "amount": "60.00"}],
        transactions=[{"key": "limited_tx", "reference": "AP-700", "amount": "50.00"}],
    )
    with api_database() as db:
        with pytest.raises(ReconciliationConflictError, match="currencies must match"):
            create_manual_allocation(
                db,
                AllocationCreate(
                    invoice_id=invoice_ids["limited"],
                    bank_transaction_id=transaction_ids["limited_tx"],
                    allocated_amount=Decimal("10.00"),
                    currency="USD",
                ),
            )
        with pytest.raises(ReconciliationConflictError, match="transaction's remaining"):
            create_manual_allocation(
                db,
                AllocationCreate(
                    invoice_id=invoice_ids["limited"],
                    bank_transaction_id=transaction_ids["limited_tx"],
                    allocated_amount=Decimal("60.00"),
                    currency="INR",
                ),
            )
        assert db.scalar(select(func.count()).select_from(PaymentAllocation)) == 0

    async def create_allocation() -> httpx.Response:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test",
        ) as client:
            return await client.post(
                "/api/v1/reconciliation/allocations",
                json={
                    "invoice_id": str(invoice_ids["limited"]),
                    "bank_transaction_id": str(transaction_ids["limited_tx"]),
                    "allocated_amount": "50.00",
                    "currency": "INR",
                },
            )

    response = asyncio.run(create_allocation())
    assert response.status_code == 201
    assert response.json()["allocation"]["allocated_amount"] == "50.00"


def test_concurrent_allocations_serialize_and_cannot_overpay(
    tmp_path: Path,
) -> None:
    engine = create_engine(
        f"sqlite+pysqlite:///{tmp_path / 'reconciliation.sqlite'}",
        connect_args={"check_same_thread": False, "timeout": 30},
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    invoice_ids, transaction_ids = _seed_records(
        factory,
        invoices=[{"key": "concurrent", "number": "AP-800", "amount": "100.00"}],
        transactions=[
            {"key": "tx1", "reference": "AP-800", "amount": "75.00"},
            {"key": "tx2", "reference": "AP-800", "amount": "75.00"},
        ],
    )
    barrier = Barrier(2)

    def allocate(transaction_key: str) -> str:
        barrier.wait()
        with factory() as db:
            try:
                create_manual_allocation(
                    db,
                    AllocationCreate(
                        invoice_id=invoice_ids["concurrent"],
                        bank_transaction_id=transaction_ids[transaction_key],
                        allocated_amount=Decimal("75.00"),
                        currency="INR",
                    ),
                )
            except ReconciliationConflictError:
                return "conflict"
            return "allocated"

    try:
        with ThreadPoolExecutor(max_workers=2) as executor:
            results = list(executor.map(allocate, ["tx1", "tx2"]))
        with factory() as db:
            allocated = db.scalar(
                select(func.sum(PaymentAllocation.allocated_amount))
            )
        assert sorted(results) == ["allocated", "conflict"]
        assert allocated == Decimal("75.00")
    finally:
        engine.dispose()


def test_autoflush_false_summary_consistency_and_credit_classification(
    tmp_path: Path,
) -> None:
    engine = create_engine(
        f"sqlite+pysqlite:///{tmp_path / 'autoflush_false.sqlite'}",
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    try:
        invoice_ids, transaction_ids = _seed_records(
            factory,
            invoices=[
                {
                    "key": "jvg",
                    "number": "JVG-2026-0005",
                    "amount": "15219.03",
                    "date": date(2026, 5, 3),
                    "vendor": "Juniper Vale Facility Goods",
                }
            ],
            transactions=[
                {
                    "key": "unmatched_debit_before",
                    "reference": "TXN-0001",
                    "description": "UTILITY AUTOPAY DEMO-0001",
                    "amount": "450.00",
                    "direction": "debit",
                    "date": date(2026, 5, 1),
                },
                {
                    "key": "receipt_credit",
                    "reference": "RCPT-0083",
                    "description": "CUSTOMER RECEIPT DEMO-0083",
                    "amount": "694.44",
                    "direction": "credit",
                    "date": date(2026, 5, 2),
                },
                {
                    "key": "ref_prefix_credit",
                    "reference": "REF-502",
                    "description": "CUSTOMER DEPOSIT REF-502",
                    "amount": "250.00",
                    "direction": "credit",
                    "date": date(2026, 5, 4),
                },
                {
                    "key": "matched_jvg",
                    "reference": "TXN-0067",
                    "description": "NEFT PAYMENT TO Juniper Vale Facility Goods FOR JVG-2026-0005",
                    "amount": "15219.03",
                    "direction": "debit",
                    "date": date(2026, 5, 11),
                },
                {
                    "key": "credit_refund_desc",
                    "reference": "TXN-0100",
                    "description": "BANK REVERSAL OF PRIOR PAYMENT",
                    "amount": "800.00",
                    "direction": "credit",
                    "date": date(2026, 5, 12),
                },
                {
                    "key": "credit_refund_ref",
                    "reference": "REV-0042",
                    "description": "INCOMING BANK ADJUSTMENT",
                    "amount": "120.00",
                    "direction": "credit",
                    "date": date(2026, 5, 13),
                },
                {
                    "key": "debit_reversal",
                    "reference": "TXN-0101",
                    "description": "REVERSAL OF PRIOR CHARGE",
                    "amount": "300.00",
                    "direction": "debit",
                    "date": date(2026, 5, 14),
                },
                {
                    "key": "unmatched_debit_after",
                    "reference": "TXN-0102",
                    "description": "UTILITY AUTOPAY DEMO-0057",
                    "amount": "199.99",
                    "direction": "debit",
                    "date": date(2026, 5, 15),
                },
            ],
        )

        with factory() as db:
            run = run_reconciliation(db)

        with factory() as db:
            persisted_candidates = list(
                db.scalars(
                    select(ReconciliationCandidate).where(
                        ReconciliationCandidate.reconciliation_run_id == run.id
                    )
                ).all()
            )
            persisted_allocations = list(
                db.scalars(
                    select(PaymentAllocation).where(
                        PaymentAllocation.reconciliation_run_id == run.id
                    )
                ).all()
            )
            matched_tx_status = get_transaction_allocation_status(
                db, transaction_ids["matched_jvg"]
            )
            receipt_status = get_transaction_allocation_status(
                db, transaction_ids["receipt_credit"]
            )

        candidates_by_tx = {
            item.bank_transaction_id: item for item in persisted_candidates
        }

        # Ordinary incoming customer credits do not generate refund review candidates.
        assert transaction_ids["receipt_credit"] not in candidates_by_tx
        assert transaction_ids["ref_prefix_credit"] not in candidates_by_tx
        assert receipt_status is not None
        assert receipt_status["allocation_status"] == "unallocated"

        # Genuine refunds/reversals from description or reference are still flagged.
        for key in ("credit_refund_desc", "credit_refund_ref", "debit_reversal"):
            cand = candidates_by_tx[transaction_ids[key]]
            assert cand.invoice_id is None
            assert cand.matching_rule == "refund_or_reversal"
            assert cand.status == "pending"

        # Exact invoice reference automatically allocates and clears pending status.
        matched_cand = candidates_by_tx[transaction_ids["matched_jvg"]]
        assert matched_cand.invoice_id == invoice_ids["jvg"]
        assert matched_cand.status == "allocated"
        assert len(persisted_allocations) == 1
        assert persisted_allocations[0].allocation_type == "automatic"
        assert persisted_allocations[0].allocated_amount == Decimal("15219.03")
        assert matched_tx_status is not None
        assert matched_tx_status["allocation_status"] == "fully_allocated"

        # Unmatched debits both before and after the match are persisted & counted.
        assert candidates_by_tx[transaction_ids["unmatched_debit_before"]].matching_rule == "unmatched"
        assert candidates_by_tx[transaction_ids["unmatched_debit_after"]].matching_rule == "unmatched"

        # Summary counts match persisted database state even under autoflush=False.
        assert len(persisted_candidates) == 6
        assert run.summary == {
            "candidate_count": 6,
            "automatic_allocation_count": 1,
            "fully_allocated_transactions": 1,
            "partially_allocated_transactions": 0,
            "requires_review_transactions": 5,
            "unallocated_transactions": 2,
        }
    finally:
        engine.dispose()


def test_credit_referencing_invoice_without_refund_wording_never_allocates(
    api_database: sessionmaker[Session],
) -> None:
    invoice_ids, transaction_ids = _seed_records(
        api_database,
        invoices=[{"key": "inv", "number": "INV-900", "amount": "120.00"}],
        transactions=[
            {
                "key": "credit_with_ref",
                "reference": "INV-900",
                "description": "CUSTOMER SETTLEMENT INV-900",
                "amount": "120.00",
                "direction": "credit",
            }
        ],
    )
    with api_database() as db:
        run = run_reconciliation(db)
        candidates, total = list_reconciliation_candidates(
            db, limit=20, offset=0, run_id=run.id
        )
        allocations = db.scalars(select(PaymentAllocation)).all()

    assert total == 1
    assert allocations == []
    assert candidates[0].invoice_id == invoice_ids["inv"]
    assert candidates[0].bank_transaction_id == transaction_ids["credit_with_ref"]
    assert candidates[0].proposed_amount is None
    assert candidates[0].status == "pending"
    assert any("Only debit transactions" in w for w in candidates[0].ambiguity_warnings)
    assert run.summary == {
        "candidate_count": 1,
        "automatic_allocation_count": 0,
        "fully_allocated_transactions": 0,
        "partially_allocated_transactions": 0,
        "requires_review_transactions": 1,
        "unallocated_transactions": 0,
    }


def test_previous_run_pending_candidates_do_not_inflate_current_summary_and_preserve_history(
    tmp_path: Path,
) -> None:
    engine = create_engine(
        f"sqlite+pysqlite:///{tmp_path / 'multi_run_summary.sqlite'}",
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    try:
        invoice_ids, transaction_ids = _seed_records(
            factory,
            invoices=[
                {
                    "key": "inv1",
                    "number": "INV-100",
                    "amount": "100.00",
                    "date": date(2026, 5, 1),
                    "vendor": "Juniper Vale Facility Goods",
                }
            ],
            transactions=[
                {
                    "key": "tx_paid",
                    "reference": "TXN-1",
                    "description": "PAYMENT FOR INV-100",
                    "amount": "100.00",
                    "direction": "debit",
                    "date": date(2026, 5, 2),
                },
                {
                    "key": "tx_later_matched",
                    "reference": "TXN-2",
                    "description": "PAYMENT FOR INV-200",
                    "amount": "200.00",
                    "direction": "debit",
                    "date": date(2026, 5, 3),
                },
                {
                    "key": "tx_receipt",
                    "reference": "RCPT-1",
                    "description": "CUSTOMER RECEIPT DEMO-1",
                    "amount": "50.00",
                    "direction": "credit",
                    "date": date(2026, 5, 4),
                },
            ],
        )

        with factory() as db:
            run1 = run_reconciliation(db)
            # Simulate a legacy pending candidate from run1 on an ordinary credit receipt
            # plus confirm tx_later_matched left a pending unmatched candidate in run1.
            legacy_credit_cand = ReconciliationCandidate(
                reconciliation_run_id=run1.id,
                candidate_key=f"{transaction_ids['tx_receipt']}:unmatched",
                invoice_id=None,
                bank_transaction_id=transaction_ids["tx_receipt"],
                proposed_amount=None,
                currency="INR",
                matching_reasons=["refund_or_reversal"],
                matching_rule="refund_or_reversal",
                matching_score=0,
                ambiguity_warnings=["Legacy pre-fix credit candidate"],
                status="pending",
            )
            db.add(legacy_credit_cand)
            db.commit()

        # Later, INV-200 is normalized into the canonical catalog and run2 executes.
        with factory() as db:
            vendor = db.scalar(select(Vendor))
            assert vendor is not None
            doc_id = uuid4()
            ext_id = uuid4()
            db.add(
                Document(
                    id=doc_id,
                    original_filename="inv2.pdf",
                    storage_key=doc_id.hex,
                    document_type="invoice_pdf",
                    file_size=20,
                    mime_type="application/pdf",
                    sha256_hash=hashlib.sha256(doc_id.bytes).hexdigest(),
                    processing_status="completed",
                )
            )
            db.add(
                DocumentExtraction(
                    id=ext_id,
                    document_id=doc_id,
                    extraction_version=1,
                    extraction_status="completed",
                    raw_extraction={},
                    validation_errors=[],
                    extracted_at=datetime.now(UTC),
                )
            )
            db.flush()
            inv2_id = uuid4()
            db.add(
                Invoice(
                    id=inv2_id,
                    vendor_id=vendor.id,
                    invoice_number="INV-200",
                    invoice_date=date(2026, 5, 1),
                    due_date=None,
                    currency="INR",
                    total_amount=Decimal("200.00"),
                    source_document_id=doc_id,
                    extraction_id=ext_id,
                )
            )
            db.commit()

        with factory() as db:
            run2 = run_reconciliation(db)

        with factory() as db:
            run1_candidates = list(
                db.scalars(
                    select(ReconciliationCandidate).where(
                        ReconciliationCandidate.reconciliation_run_id == run1.id
                    )
                ).all()
            )
            run2_candidates = list(
                db.scalars(
                    select(ReconciliationCandidate).where(
                        ReconciliationCandidate.reconciliation_run_id == run2.id
                    )
                ).all()
            )
            all_allocations = list(db.scalars(select(PaymentAllocation)).all())
            paid_status = get_transaction_allocation_status(
                db, transaction_ids["tx_paid"]
            )
            later_matched_status = get_transaction_allocation_status(
                db, transaction_ids["tx_later_matched"]
            )
            receipt_status = get_transaction_allocation_status(
                db, transaction_ids["tx_receipt"]
            )

        # Historical candidates and allocations from run1 are preserved untouched.
        assert len(run1_candidates) == 3
        assert any(
            c.bank_transaction_id == transaction_ids["tx_later_matched"]
            and c.status == "pending"
            for c in run1_candidates
        )
        assert len(all_allocations) == 2
        assert {a.invoice_id for a in all_allocations} == {invoice_ids["inv1"], inv2_id}

        # Run2 only creates the new allocation candidate and does not inflate requires_review.
        assert len(run2_candidates) == 1
        assert run2_candidates[0].invoice_id == inv2_id
        assert run2_candidates[0].status == "allocated"
        assert run2.summary == {
            "candidate_count": 1,
            "automatic_allocation_count": 1,
            "fully_allocated_transactions": 2,
            "partially_allocated_transactions": 0,
            "requires_review_transactions": 0,
            "unallocated_transactions": 1,
        }

        assert paid_status is not None and paid_status["allocation_status"] == "fully_allocated"
        assert later_matched_status is not None
        assert later_matched_status["allocation_status"] == "fully_allocated"
        assert receipt_status is not None
        assert receipt_status["allocation_status"] == "unallocated"
    finally:
        engine.dispose()


def test_candidate_listing_prioritizes_allocated_and_matched_scores_across_pages(
    api_database: sessionmaker[Session],
) -> None:
    unmatched_debits = [
        {
            "key": f"unmatched_{idx}",
            "reference": f"TXN-UNM-{idx:03d}",
            "description": f"UTILITY AUTOPAY DEMO-{idx:03d}",
            "amount": f"{500 + idx}.00",
            "date": date(2026, 5, 1),
        }
        for idx in range(25)
    ]
    invoice_ids, transaction_ids = _seed_records(
        api_database,
        invoices=[
            {
                "key": "jvg",
                "number": "JVG-2026-0005",
                "amount": "15219.03",
                "date": date(2026, 5, 3),
                "vendor": "Juniper Vale Facility Goods",
            },
            {
                "key": "pending_high",
                "number": "AST-2026-0001",
                "amount": "400.00",
                "date": date(2026, 5, 2),
                "vendor": "Asterline Industrial Supply",
            },
            {
                "key": "pending_low",
                "number": "BLF-2026-0002",
                "amount": "333.33",
                "date": date(2026, 5, 2),
                "vendor": "Bluefern Office Materials",
            },
            {
                "key": "rejected_match",
                "number": "CPE-2026-0003",
                "amount": "222.22",
                "date": date(2026, 5, 2),
                "vendor": "Cedar Peak Electrical",
            },
        ],
        transactions=[
            *unmatched_debits,
            {
                "key": "tx_amount_only",
                "reference": "UTR-LOW",
                "description": "SUPPLIER WIRE",
                "amount": "333.33",
                "date": date(2026, 5, 5),
            },
            {
                "key": "tx_rejected_amount",
                "reference": "UTR-REJ",
                "description": "PAYMENT TO CEDAR PEAK ELECTRICAL",
                "amount": "222.22",
                "date": date(2026, 5, 5),
            },
            {
                "key": "tx_vendor_amount",
                "reference": "UTR-HIGH",
                "description": "PAYMENT TO ASTERLINE INDUSTRIAL SUPPLY",
                "amount": "400.00",
                "date": date(2026, 5, 5),
            },
            {
                "key": "tx_allocated",
                "reference": "TXN-0067",
                "description": "NEFT PAYMENT TO Juniper Vale Facility Goods FOR JVG-2026-0005",
                "amount": "15219.03",
                "date": date(2026, 5, 11),
            },
        ],
    )

    with api_database() as db:
        run = run_reconciliation(db)
        to_reject = db.scalar(
            select(ReconciliationCandidate).where(
                ReconciliationCandidate.reconciliation_run_id == run.id,
                ReconciliationCandidate.bank_transaction_id
                == transaction_ids["tx_rejected_amount"],
            )
        )
        assert to_reject is not None
        candidate_to_reject_id = to_reject.id
        db.commit()

    with api_database() as db:
        review_candidate(
            db,
            candidate_id=candidate_to_reject_id,
            request=CandidateReviewRequest(action="reject", notes="Wrong item"),
        )

    with api_database() as db:
        page1, total1 = list_reconciliation_candidates(
            db, limit=10, offset=0, run_id=run.id
        )
        page2, total2 = list_reconciliation_candidates(
            db, limit=10, offset=10, run_id=run.id
        )
        page3, total3 = list_reconciliation_candidates(
            db, limit=10, offset=20, run_id=run.id
        )
        all_rows, total_all = list_reconciliation_candidates(
            db, limit=100, offset=0, run_id=run.id
        )

    assert total1 == total2 == total3 == total_all == 29
    assert [row.id for row in [*page1, *page2, *page3]] == [row.id for row in all_rows]

    # Allocated candidate is first on page 1, followed by pending matched scores desc,
    # then rejected matched candidates, then all unmatched placeholders.
    assert page1[0].invoice_id == invoice_ids["jvg"]
    assert page1[0].status == "allocated"
    assert page1[0].matching_score == 100

    assert page1[1].invoice_id == invoice_ids["pending_high"]
    assert page1[1].status == "pending"
    assert page1[1].matching_score > page1[2].matching_score

    assert page1[2].invoice_id == invoice_ids["pending_low"]
    assert page1[2].status == "pending"

    assert page1[3].invoice_id == invoice_ids["rejected_match"]
    assert page1[3].status == "rejected"

    assert all(row.invoice_id is None and row.matching_score == 0 for row in page1[4:])
    assert all(row.invoice_id is None and row.matching_score == 0 for row in page2)
    assert all(row.invoice_id is None and row.matching_score == 0 for row in page3)

