import hashlib
import json
from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from uuid import UUID, uuid4

import httpx
import pytest
from sqlalchemy import create_engine, event, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.auth.clerk import get_current_user
from app.core.config import Settings, get_settings
from app.db.base import Base
from app.db.session import get_db
from app.main import app
from app.models import (
    AnomalyDetectionRun,
    BankTransaction,
    Document,
    DocumentExtraction,
    Finding,
    FindingEvidence,
    FindingOccurrence,
    Invoice,
    PaymentAllocation,
    ReconciliationCandidate,
    ReconciliationRun,
    User,
    Vendor,
)
from app.schemas.anomaly import AnomalyDetectionRequest, FindingStatusUpdate
from app.schemas.reconciliation import CandidateReviewRequest
from app.services.anomaly_detection import (
    AnomalyDetectionConflictError,
    AnomalyDetectionError,
    AnomalyDetectionPersistenceError,
    list_findings,
    run_anomaly_detection,
    update_finding_status,
)
from app.services.audit import list_audit_events, list_finding_evidence
from app.services.reconciliation import review_candidate, run_reconciliation


@pytest.fixture
def api_database(tmp_path: Path) -> Iterator[sessionmaker[Session]]:
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    @event.listens_for(engine, "connect")
    def _enable_sqlite_foreign_keys(connection, _) -> None:
        cursor = connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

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
        vendors: dict[str, Vendor] = {}
        for item in invoices:
            vendor_name = item.get("vendor", "Asterline Industrial Supply")
            vendor = vendors.get(vendor_name)
            if vendor is None:
                vendor = Vendor(
                    normalized_name=vendor_name.casefold(),
                    display_name=vendor_name,
                )
                db.add(vendor)
                db.flush()
                vendors[vendor_name] = vendor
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
        extraction_id = uuid4()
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
                id=extraction_id,
                document_id=statement_id,
                extraction_version=1,
                extraction_status="completed",
                raw_extraction={},
                validation_errors=[],
                extracted_at=datetime.now(UTC),
            )
        )
        db.flush()
        for row_number, item in enumerate(transactions, start=2):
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
                    extraction_id=extraction_id,
                    source_row_number=row_number,
                )
            )
            transaction_ids[item["key"]] = transaction_id
        db.commit()
    return invoice_ids, transaction_ids


def _add_allocations(
    factory: sessionmaker[Session],
    invoice_ids: dict[str, UUID],
    transaction_ids: dict[str, UUID],
    allocations: list[tuple[str, str, str]],
) -> None:
    with factory() as db:
        run = ReconciliationRun(
            status="completed",
            algorithm_version="test",
            summary={},
        )
        db.add(run)
        db.flush()
        for invoice_key, transaction_key, amount in allocations:
            invoice = db.get(Invoice, invoice_ids[invoice_key])
            assert invoice is not None
            db.add(
                PaymentAllocation(
                    invoice_id=invoice.id,
                    bank_transaction_id=transaction_ids[transaction_key],
                    allocated_amount=Decimal(amount),
                    currency=invoice.currency,
                    allocation_type="manual",
                    reconciliation_run_id=run.id,
                )
            )
        db.commit()


def _synthetic_dataset(
    factory: sessionmaker[Session],
) -> tuple[dict[str, UUID], dict[str, UUID], list[dict], list[dict]]:
    base = Path(__file__).parents[1] / "data/synthetic"
    canonical = json.loads(
        (base / "canonical_data.json").read_text(encoding="utf-8")
    )
    ground_truth = json.loads(
        (base / "ground_truth.json").read_text(encoding="utf-8")
    )
    invoices = [
        {
            "key": row["invoice_id"],
            "number": row["invoice_number"],
            "amount": row["total_amount"],
            "currency": row["currency"],
            "date": date.fromisoformat(row["issue_date"]),
            "vendor": row["vendor_name"],
        }
        for row in canonical["invoices"]
    ]
    transactions = [
        {
            "key": row["transaction_id"],
            "amount": row["amount"],
            "currency": row["currency"],
            "date": date.fromisoformat(row["transaction_date"]),
            "description": row["description"],
            "reference": row["reference"],
            "direction": row["direction"],
        }
        for row in canonical["transactions"]
    ]
    invoice_ids, transaction_ids = _seed_records(
        factory, invoices=invoices, transactions=transactions
    )
    return invoice_ids, transaction_ids, canonical, ground_truth


async def _api_client() -> httpx.AsyncClient:
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
    )


def test_synthetic_ground_truth_metrics_and_evidence(
    api_database: sessionmaker[Session],
) -> None:
    invoice_ids, transaction_ids, _, ground_truth = _synthetic_dataset(api_database)
    with api_database() as db:
        run_reconciliation(db)
        run_anomaly_detection(db)
        findings, _ = list_findings(db, limit=100, offset=0)

        scenario_to_finding = {
            "duplicate_invoice": "duplicate_invoice",
            "duplicate_supplier_payment": "duplicate_payment",
            "invoice_amount_mismatch": "amount_mismatch",
            "unmatched_bank_payment": "unmatched_payment",
        }
        finding_types = {
            "duplicate_invoice",
            "duplicate_payment",
            "amount_mismatch",
            "unmatched_payment",
            "unusual_payment",
            "overpayment",
            "refund_or_reversal_review",
        }
        matched_finding_ids: set[UUID] = set()
        metrics: dict[str, dict[str, int | str]] = {}
        false_positive_examples: list[str] = []

        for finding_type in sorted(finding_types):
            expected_scenarios = [
                scenario
                for scenario in ground_truth
                if scenario["is_anomaly_candidate"]
                and scenario_to_finding.get(scenario["scenario_type"])
                == finding_type
            ]
            actual = [finding for finding in findings if finding.finding_type == finding_type]
            true_positives = 0
            for scenario in expected_scenarios:
                expected_invoices = {
                    invoice_ids[key] for key in scenario["related_invoice_ids"]
                }
                expected_transactions = {
                    transaction_ids[key]
                    for key in scenario["related_transaction_ids"]
                }
                if finding_type == "duplicate_invoice":
                    expected_transactions.clear()
                matching_finding = next(
                    (
                        finding
                        for finding in actual
                        if finding.id not in matched_finding_ids
                        and expected_invoices.issubset(
                            {
                                item.invoice_id
                                for item in finding.evidence
                                if item.invoice_id is not None
                            }
                            | ({finding.invoice_id} if finding.invoice_id else set())
                        )
                        and expected_transactions.issubset(
                            {
                                item.bank_transaction_id
                                for item in finding.evidence
                                if item.bank_transaction_id is not None
                            }
                            | (
                                {finding.bank_transaction_id}
                                if finding.bank_transaction_id
                                else set()
                            )
                        )
                    ),
                    None,
                )
                if matching_finding is not None:
                    matched_finding_ids.add(matching_finding.id)
                    true_positives += 1
            false_positives = len(actual) - true_positives
            false_negatives = len(expected_scenarios) - true_positives
            if false_positives:
                false_positive_examples.extend(
                    f"{finding.finding_type}: {finding.title}"
                    for finding in actual
                    if finding.id not in matched_finding_ids
                )
            precision = (
                Decimal(true_positives) / Decimal(true_positives + false_positives)
                if true_positives + false_positives
                else None
            )
            recall = (
                Decimal(true_positives) / Decimal(true_positives + false_negatives)
                if true_positives + false_negatives
                else None
            )
            f1 = (
                Decimal(2) * precision * recall / (precision + recall)
                if precision is not None
                and recall is not None
                and precision + recall
                else None
            )
            metrics[finding_type] = {
                "tp": true_positives,
                "fp": false_positives,
                "fn": false_negatives,
                "precision": str(precision) if precision is not None else "n/a",
                "recall": str(recall) if recall is not None else "n/a",
                "f1": str(f1) if f1 is not None else "n/a",
            }

        evidence_models = {
            "vendor": Vendor,
            "invoice": Invoice,
            "bank_transaction": BankTransaction,
            "payment_allocation": PaymentAllocation,
            "document": Document,
            "document_extraction": DocumentExtraction,
            "reconciliation_candidate": ReconciliationCandidate,
            "reconciliation_run": ReconciliationRun,
            "anomaly_detection_run": AnomalyDetectionRun,
        }
        for finding in findings:
            for evidence in finding.evidence:
                source_id = {
                    "vendor": evidence.vendor_id,
                    "invoice": evidence.invoice_id,
                    "bank_transaction": evidence.bank_transaction_id,
                    "payment_allocation": evidence.payment_allocation_id,
                    "document": evidence.document_id,
                    "document_extraction": evidence.document_extraction_id,
                    "reconciliation_candidate": evidence.reconciliation_candidate_id,
                    "reconciliation_run": evidence.reconciliation_run_id,
                    "anomaly_detection_run": evidence.anomaly_detection_run_id,
                }[evidence.source_type]
                assert source_id is not None
                assert (
                    db.get(evidence_models[evidence.source_type], source_id)
                    is not None
                )
                if evidence.bank_transaction_id is not None:
                    transaction = db.get(
                        BankTransaction, evidence.bank_transaction_id
                    )
                    assert transaction is not None
                    assert evidence.source_row_number == transaction.source_row_number
        assert not false_positive_examples
        assert {
            finding.finding_type for finding in findings
        } == {
            "duplicate_invoice",
            "duplicate_payment",
            "amount_mismatch",
            "unmatched_payment",
        }
        print(f"ANOMALY_METRICS={json.dumps(metrics, sort_keys=True)}")
        print(f"FALSE_POSITIVE_EXAMPLES={false_positive_examples}")


def test_unusual_payment_needs_history_and_uses_decimal_baseline(
    api_database: sessionmaker[Session],
) -> None:
    invoices = []
    transactions = []
    allocations = []
    start = date(2025, 1, 1)
    for index in range(9):
        key = f"history-{index}"
        amount = "100.00" if index < 8 else "1000.00"
        payment_date = start + timedelta(days=index)
        invoices.append(
            {
                "key": key,
                "number": f"HIST-{index:03d}",
                "amount": amount,
                "date": payment_date,
            }
        )
        transactions.append(
            {
                "key": key,
                "amount": amount,
                "date": payment_date,
                "reference": f"HIST-{index:03d}",
            }
        )
        allocations.append((key, key, amount))
    invoice_ids, transaction_ids = _seed_records(
        api_database, invoices=invoices, transactions=transactions
    )
    _add_allocations(api_database, invoice_ids, transaction_ids, allocations)

    with api_database() as db:
        run = run_anomaly_detection(
            db, AnomalyDetectionRequest(minimum_vendor_history=8)
        )
        findings = list(
            db.scalars(
                select(Finding).where(Finding.finding_type == "unusual_payment")
            ).all()
        )
        assert run.summary["rule_skips"]["unusual_payment"]["status"] == (
            "insufficient_history"
        )
        assert len(findings) == 1
        assert findings[0].bank_transaction_id == transaction_ids["history-8"]
        assert findings[0].evidence_summary["historical_median"] == "100.00"
        assert findings[0].evidence_summary["historical_payment_count"] == 8


def test_insufficient_vendor_history_is_reported_without_a_fabricated_baseline(
    api_database: sessionmaker[Session],
) -> None:
    invoices = [
        {
            "key": f"short-{index}",
            "number": f"SHORT-{index:03d}",
            "amount": "100.00",
            "date": date(2025, 1, 1) + timedelta(days=index),
        }
        for index in range(3)
    ]
    transactions = [
        {
            "key": f"short-{index}",
            "amount": "100.00",
            "date": date(2025, 1, 1) + timedelta(days=index),
            "reference": f"SHORT-{index:03d}",
        }
        for index in range(3)
    ]
    invoice_ids, transaction_ids = _seed_records(
        api_database, invoices=invoices, transactions=transactions
    )
    _add_allocations(
        api_database,
        invoice_ids,
        transaction_ids,
        [(f"short-{index}", f"short-{index}", "100.00") for index in range(3)],
    )

    with api_database() as db:
        run = run_anomaly_detection(db)
        assert run.summary["rule_skips"]["unusual_payment"] == {
            "status": "insufficient_history",
            "minimum_prior_payments": 8,
            "vendors_with_insufficient_history": 1,
            "reason": (
                "At least 8 prior allocated debit payments in the same currency "
                "are required per vendor."
            ),
        }
        assert db.scalar(
            select(Finding.id).where(Finding.finding_type == "unusual_payment")
        ) is None


def test_overpayment_and_supported_refund_narration_create_review_findings(
    api_database: sessionmaker[Session],
) -> None:
    invoice_ids, transaction_ids = _seed_records(
        api_database,
        invoices=[
            {"key": "over", "number": "OVER-1", "amount": "100.00"},
            {"key": "refund", "number": "REF-1", "amount": "50.00"},
        ],
        transactions=[
            {"key": "pay-1", "amount": "80.00", "reference": "OVER-1"},
            {"key": "pay-2", "amount": "50.00", "reference": "OVER-1"},
            {
                "key": "credit",
                "amount": "10.00",
                "reference": "UNLINKED-REFUND",
                "direction": "credit",
                "description": "REFUND FOR A PRIOR SUPPLIER PAYMENT",
            },
        ],
    )
    _add_allocations(
        api_database,
        invoice_ids,
        transaction_ids,
        [
            ("over", "pay-1", "80.00"),
            ("over", "pay-2", "50.00"),
        ],
    )

    with api_database() as db:
        run_anomaly_detection(db)
        findings = list(db.scalars(select(Finding)).all())
        assert {finding.finding_type for finding in findings} == {
            "overpayment",
            "refund_or_reversal_review",
        }
        assert {
            finding.bank_transaction_id
            for finding in findings
            if finding.finding_type == "refund_or_reversal_review"
        } == {transaction_ids["credit"]}


def test_repeated_runs_preserve_dismissed_findings_and_audit_reviews(
    api_database: sessionmaker[Session],
) -> None:
    _synthetic_dataset(api_database)
    with api_database() as db:
        run_reconciliation(db)
        first_run = run_anomaly_detection(db)
        finding = db.scalar(
            select(Finding).where(Finding.finding_type == "duplicate_invoice")
        )
        assert finding is not None
        original_evidence_count = len(finding.evidence)
        finding_id = finding.id
        db.commit()
        dismissed = update_finding_status(
            db,
            finding_id=finding.id,
            request=FindingStatusUpdate(
                status="dismissed",
                reviewer="analyst",
                note="Reviewed as a duplicate candidate.",
            ),
        )
        assert dismissed is not None
        assert dismissed.status == "dismissed"

        second_run = run_anomaly_detection(db)
        persisted = db.get(Finding, finding_id)
        assert persisted is not None
        assert persisted.status == "dismissed"
        assert len(persisted.evidence) == original_evidence_count
        assert db.scalar(
            select(func.count()).select_from(FindingOccurrence).where(
                FindingOccurrence.finding_id == finding_id
            )
        ) == 2
        assert len(persisted.status_events) == 1
        db.commit()
        assert first_run.id != second_run.id
        assert second_run.summary["dismissed_findings_preserved"] == 1
        with pytest.raises(AnomalyDetectionConflictError):
            update_finding_status(
                db,
                finding_id=finding_id,
                request=FindingStatusUpdate(status="confirmed"),
            )
        db.rollback()
        reopened = update_finding_status(
            db,
            finding_id=finding_id,
            request=FindingStatusUpdate(status="under_review"),
        )
        assert reopened is not None
        assert reopened.status == "under_review"
        assert len(reopened.status_events) == 2


def test_detection_failure_is_recorded_without_partial_findings(
    api_database: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.services import anomaly_detection

    def fail_detection(*args: object, **kwargs: object) -> tuple[list, dict]:
        assert args and kwargs
        raise AnomalyDetectionError("synthetic rule failure")

    monkeypatch.setattr(anomaly_detection, "_detect_findings", fail_detection)
    with api_database() as db:
        with pytest.raises(AnomalyDetectionPersistenceError):
            run_anomaly_detection(db)
        failed_run = db.scalar(
            select(AnomalyDetectionRun).order_by(AnomalyDetectionRun.started_at.desc())
        )
        assert failed_run is not None
        assert failed_run.status == "failed"
        assert failed_run.error_details == {"error_type": "AnomalyDetectionError"}
        assert db.scalar(select(Finding.id)) is None
        events, total = list_audit_events(
            db,
            limit=10,
            offset=0,
            event_type="detection_run.failed",
            entity_id=failed_run.id,
        )
        assert total == 1
        assert events[0].after["error_type"] == "AnomalyDetectionError"
        assert "error" not in events[0].after


@pytest.mark.anyio
async def test_anomaly_api_filters_status_and_run_listing(
    api_database: sessionmaker[Session],
) -> None:
    _synthetic_dataset(api_database)
    with api_database() as db:
        run_reconciliation(db)

    async with await _api_client() as client:
        run_response = await client.post("/api/v1/anomalies/detect", json={})
        assert run_response.status_code == 201
        run_id = run_response.json()["id"]
        list_response = await client.get(
            "/api/v1/anomalies",
            params={"finding_type": "duplicate_invoice", "status": "open"},
        )
        assert list_response.status_code == 200
        assert list_response.json()["total"] == 1
        finding_id = list_response.json()["items"][0]["id"]
        transition_response = await client.patch(
            f"/api/v1/anomalies/{finding_id}/status",
            json={"status": "under_review", "reviewer": "operator"},
        )
        assert transition_response.status_code == 200
        invalid_transition = await client.patch(
            f"/api/v1/anomalies/{finding_id}/status",
            json={"status": "under_review", "reviewer": "operator"},
        )
        assert invalid_transition.status_code == 409
        runs_response = await client.get("/api/v1/anomalies/runs")
        assert runs_response.status_code == 200
        assert runs_response.json()["items"][0]["id"] == run_id


@pytest.mark.anyio
async def test_invalid_detection_amount_tolerance_is_rejected(
    api_database: sessionmaker[Session],
) -> None:
    assert api_database is not None
    async with await _api_client() as client:
        response = await client.post(
            "/api/v1/anomalies/detect",
            json={"amount_tolerance": "-0.01"},
        )
    assert response.status_code == 422


def test_evidence_has_verified_source_citations_and_is_immutable(
    api_database: sessionmaker[Session],
) -> None:
    invoice_ids, transaction_ids = _seed_records(
        api_database,
        invoices=[{"key": "invoice", "number": "CITE-1", "amount": "100.00"}],
        transactions=[
            {
                "key": "first",
                "amount": "100.00",
                "reference": "CITE-1",
                "description": "Supplier payment",
            },
            {
                "key": "repeat",
                "amount": "100.00",
                "reference": "CITE-1",
                "description": "Supplier payment",
            },
        ],
    )
    _add_allocations(
        api_database, invoice_ids, transaction_ids, [("invoice", "first", "100.00")]
    )
    with api_database() as db:
        invoice = db.get(Invoice, invoice_ids["invoice"])
        transaction = db.get(BankTransaction, transaction_ids["first"])
        assert invoice is not None and transaction is not None
        invoice_extraction = db.get(DocumentExtraction, invoice.extraction_id)
        transaction_extraction = db.get(DocumentExtraction, transaction.extraction_id)
        assert invoice_extraction is not None and transaction_extraction is not None
        invoice_extraction.raw_extraction = {
            "text_pages": [{"page_number": 1, "text": "Invoice number CITE-1"}],
            "validated_extraction": {
                "field_evidence": [
                    {
                        "field_name": "invoice_number",
                        "page_number": 1,
                        "snippet": "CITE-1",
                    },
                    {
                        "field_name": "invoice_number",
                        "page_number": 2,
                        "snippet": "not on this page",
                    },
                ]
            },
        }
        transaction_extraction.raw_extraction = {
            "rows": [
                {"source_row_number": 2, "source_values": {"Reference": "CITE-1"}},
                {"source_row_number": 3, "source_values": {"Reference": "CITE-1"}},
            ]
        }
        db.commit()
        run_anomaly_detection(db)
        finding = db.scalar(
            select(Finding).where(Finding.finding_type == "duplicate_payment")
        )
        assert finding is not None
        evidence = list(
            db.scalars(
                select(FindingEvidence).where(
                    FindingEvidence.finding_id == finding.id
                )
            ).all()
        )
        pdf_citations = [
            item for item in evidence if item.evidence_type == "source_pdf_page"
        ]
        csv_rows = [
            item for item in evidence if item.evidence_type == "source_csv_row"
        ]
        rule_outputs = [
            item for item in evidence if item.evidence_type == "detection_rule_output"
        ]
        assert len(pdf_citations) == 1
        assert pdf_citations[0].page_number == 1
        assert pdf_citations[0].quoted_text == "CITE-1"
        assert pdf_citations[0].source_document_hash is not None
        assert pdf_citations[0].source_extraction_version == 1
        assert {item.source_row_number for item in csv_rows} == {2, 3}
        assert all(item.source_document_id is not None for item in csv_rows)
        assert len(rule_outputs) == 1
        assert rule_outputs[0].structured_data["rule_id"] == (
            "duplicate_payment.repeated_reference_amount"
        )
        finding_id = finding.id
        db.commit()
        update_finding_status(
            db,
            finding_id=finding_id,
            request=FindingStatusUpdate(
                status="under_review", reviewer="reviewer", note="Review started"
            ),
        )
        evidence[0].description = "attempted overwrite"
        with pytest.raises(ValueError, match="immutable"):
            db.commit()
        db.rollback()


@pytest.mark.anyio
async def test_evidence_and_audit_endpoints_paginate_and_filter(
    api_database: sessionmaker[Session],
) -> None:
    invoice_ids, transaction_ids = _seed_records(
        api_database,
        invoices=[{"key": "invoice", "number": "AUDIT-1", "amount": "100.00"}],
        transactions=[
            {
                "key": "first",
                "amount": "100.00",
                "reference": "AUDIT-1",
                "description": "Supplier payment",
            },
            {
                "key": "repeat",
                "amount": "100.00",
                "reference": "AUDIT-1",
                "description": "Supplier payment",
            },
        ],
    )
    _add_allocations(
        api_database, invoice_ids, transaction_ids, [("invoice", "first", "100.00")]
    )
    with api_database() as db:
        detection_run = run_anomaly_detection(db)
        finding = db.scalar(
            select(Finding).where(Finding.finding_type == "duplicate_payment")
        )
        assert finding is not None
        finding_id = finding.id
        assert list_finding_evidence(
            db, finding_id=finding_id, limit=1, offset=0
        )[1] > 1
        db.commit()
        update_finding_status(
            db,
            finding_id=finding_id,
            request=FindingStatusUpdate(
                status="under_review",
                reviewer="auditor",
                note="Checking source evidence",
            ),
        )
        reconciliation_run = ReconciliationRun(
            status="completed",
            algorithm_version="audit-test",
            summary={},
            completed_at=datetime.now(UTC),
        )
        db.add(reconciliation_run)
        db.flush()
        candidate = ReconciliationCandidate(
            reconciliation_run_id=reconciliation_run.id,
            candidate_key=f"audit:{transaction_ids['repeat']}",
            invoice_id=None,
            bank_transaction_id=transaction_ids["repeat"],
            proposed_amount=None,
            currency="INR",
            matching_reasons=["No supported invoice match"],
            matching_rule="unmatched",
            matching_score=0,
            ambiguity_warnings=[],
            status="pending",
        )
        db.add(candidate)
        db.commit()
        candidate_id = candidate.id
        review_candidate(
            db,
            candidate_id=candidate_id,
            request=CandidateReviewRequest(
                action="reject", reviewer="auditor", notes="No matching invoice"
            ),
        )
        filtered, count = list_audit_events(
            db,
            limit=100,
            offset=0,
            event_type="finding.status_changed",
            entity_id=finding_id,
        )
        assert count == 1
        assert filtered[0].before == {"status": "open"}
        assert filtered[0].after == {"status": "under_review"}
        candidate_events, candidate_count = list_audit_events(
            db,
            limit=10,
            offset=0,
            event_type="candidate.reviewed",
            entity_id=candidate_id,
        )
        assert candidate_count == 1
        assert candidate_events[0].after["action"] == "rejected"
        evidence_events, evidence_count = list_audit_events(
            db,
            limit=100,
            offset=0,
            event_type="finding.evidence_attached",
            entity_id=finding_id,
        )
        assert evidence_count > 0
        assert all(
            event.after["source_entity_id"] for event in evidence_events
        )
        detection_events, detection_count = list_audit_events(
            db,
            limit=10,
            offset=0,
            event_type="detection_run.completed",
            entity_id=detection_run.id,
        )
        assert detection_count == 1
        assert detection_events[0].after["status"] == "completed"
        reconciliation_events, reconciliation_count = list_audit_events(
            db,
            limit=10,
            offset=0,
            event_type="reconciliation_run.completed",
            entity_id=reconciliation_run.id,
        )
        assert reconciliation_count == 1
        assert reconciliation_events[0].after["status"] == "completed"
        db.commit()

    async with await _api_client() as client:
        evidence_response = await client.get(
            f"/api/v1/anomalies/{finding_id}/evidence",
            params={"limit": 1, "offset": 0},
        )
        assert evidence_response.status_code == 200
        evidence_page = evidence_response.json()
        assert evidence_page["total"] > 1
        assert len(evidence_page["items"]) == 1
        assert evidence_page["items"][0]["source_entity_id"]

        audit_response = await client.get(
            "/api/v1/audit/events",
            params={
                "event_type": "finding.status_changed",
                "entity_id": str(finding_id),
                "limit": 10,
                "offset": 0,
            },
        )
        assert audit_response.status_code == 200
        audit_page = audit_response.json()
        assert audit_page["total"] == 1
        assert audit_page["items"][0]["actor"] == "auditor"
        assert audit_page["items"][0]["reason"] == "Checking source evidence"
        assert audit_page["items"][0]["before"] == {"status": "open"}
        candidate_audit_response = await client.get(
            "/api/v1/audit/events",
            params={
                "event_type": "candidate.reviewed",
                "entity_id": str(candidate_id),
            },
        )
        assert candidate_audit_response.status_code == 200
        assert candidate_audit_response.json()["items"][0]["actor"] == "auditor"


def test_evidence_foreign_keys_reject_invalid_sources(
    api_database: sessionmaker[Session],
) -> None:
    _, _ = _seed_records(
        api_database,
        invoices=[
            {"key": "one", "number": "FK-1", "amount": "50.00"},
            {"key": "two", "number": "FK-1", "amount": "50.00"},
        ],
        transactions=[],
    )
    with api_database() as db:
        run_anomaly_detection(db)
        finding = db.scalar(select(Finding))
        assert finding is not None
        db.add(
            FindingEvidence(
                finding_id=finding.id,
                source_type="invoice",
                invoice_id=uuid4(),
                evidence_type="invoice",
                description="invalid invoice source",
            )
        )
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()


def test_equal_split_installments_with_remaining_balance_are_not_duplicate_payments(
    api_database: sessionmaker[Session],
) -> None:
    invoice_ids, transaction_ids = _seed_records(
        api_database,
        invoices=[
            {"key": "split_inv", "number": "SPLIT-100", "amount": "100.00"},
            {"key": "over_inv", "number": "DUP-200", "amount": "100.00"},
        ],
        transactions=[
            {
                "key": "split_p1",
                "reference": "TXN-1",
                "description": "FIRST INSTALLMENT FOR SPLIT-100",
                "amount": "50.00",
                "date": date(2026, 4, 1),
            },
            {
                "key": "split_p2_unalloc",
                "reference": "TXN-2",
                "description": "SECOND INSTALLMENT FOR SPLIT-100",
                "amount": "50.00",
                "date": date(2026, 4, 2),
            },
            {
                "key": "over_p1",
                "reference": "TXN-3",
                "description": "FIRST PAYMENT FOR DUP-200",
                "amount": "60.00",
                "date": date(2026, 4, 1),
            },
            {
                "key": "over_p2_unalloc",
                "reference": "TXN-4",
                "description": "REPEATED PAYMENT FOR DUP-200",
                "amount": "60.00",
                "date": date(2026, 4, 2),
            },
        ],
    )
    _add_allocations(
        api_database,
        invoice_ids,
        transaction_ids,
        [("split_inv", "split_p1", "50.00"), ("over_inv", "over_p1", "60.00")],
    )

    with api_database() as db:
        run_anomaly_detection(db)
        findings = list(db.scalars(select(Finding)).all())

    duplicate_findings = [
        item for item in findings if item.finding_type == "duplicate_payment"
    ]
    assert len(duplicate_findings) == 1
    assert duplicate_findings[0].invoice_id == invoice_ids["over_inv"]
    assert duplicate_findings[0].bank_transaction_id == transaction_ids["over_p2_unalloc"]

    # Adding a third equal split installment (exceeding cumulative invoice total) DOES flag.
    with api_database() as db:
        first_tx = db.get(BankTransaction, transaction_ids["split_p1"])
        assert first_tx is not None
        third_id = uuid4()
        db.add(
            BankTransaction(
                id=third_id,
                transaction_date=date(2026, 4, 3),
                description="THIRD INSTALLMENT FOR SPLIT-100",
                reference_number="TXN-5",
                direction="debit",
                amount=Decimal("50.00"),
                currency="INR",
                source_document_id=first_tx.source_document_id,
                extraction_id=first_tx.extraction_id,
                source_row_number=99,
            )
        )
        db.commit()

    with api_database() as db:
        run_anomaly_detection(db)
        split_dups = list(
            db.scalars(
                select(Finding).where(
                    Finding.finding_type == "duplicate_payment",
                    Finding.invoice_id == invoice_ids["split_inv"],
                )
            ).all()
        )
    assert len(split_dups) == 1
    assert split_dups[0].bank_transaction_id == third_id


def test_refund_reversal_detection_uses_reference_and_description_pairing(
    api_database: sessionmaker[Session],
) -> None:
    _, transaction_ids = _seed_records(
        api_database,
        invoices=[
            {"key": "inv_imp", "number": "IMP-2026-0001", "amount": "64472.66"},
            {"key": "inv_ast", "number": "AST-2026-0001", "amount": "500.00"},
        ],
        transactions=[
            {
                "key": "orig_imp_debit",
                "reference": "TXN-0094",
                "description": "NEFT PAYMENT TO Ironleaf FOR IMP-2026-0001",
                "amount": "64472.66",
                "direction": "debit",
                "date": date(2026, 6, 8),
            },
            {
                "key": "paired_unique_window_credit",
                "reference": "TXN-0100",
                "description": "BANK REVERSAL OF PRIOR PAYMENT",
                "amount": "64472.66",
                "direction": "credit",
                "date": date(2026, 6, 18),
            },
            {
                "key": "orig_ast_debit",
                "reference": "TXN-0200",
                "description": "NEFT PAYMENT FOR AST-2026-0001",
                "amount": "500.00",
                "direction": "debit",
                "date": date(2026, 6, 1),
            },
            {
                "key": "paired_shared_invoice_credit",
                "reference": "REV-900",
                "description": "REVERSAL FOR AST-2026-0001",
                "amount": "500.00",
                "direction": "credit",
                "date": date(2026, 6, 5),
            },
            {
                "key": "ordinary_equal_credit",
                "reference": "RCPT-0083",
                "description": "CUSTOMER RECEIPT DEMO-0083",
                "amount": "500.00",
                "direction": "credit",
                "date": date(2026, 6, 6),
            },
            {
                "key": "unexplained_ref_reversal",
                "reference": "REV-0042",
                "description": "INCOMING BANK ADJUSTMENT",
                "amount": "120.00",
                "direction": "credit",
                "date": date(2026, 6, 19),
            },
            {
                "key": "conflicting_invoice_reversal",
                "reference": "TXN-0300",
                "description": "REFUND FOR UNKNOWN-2026-9999",
                "amount": "500.00",
                "direction": "credit",
                "date": date(2026, 6, 20),
            },
        ],
    )

    with api_database() as db:
        run_anomaly_detection(db)
        reversal_findings = list(
            db.scalars(
                select(Finding).where(
                    Finding.finding_type == "refund_or_reversal_review"
                )
            ).all()
        )

    flagged_tx_ids = {item.bank_transaction_id for item in reversal_findings}
    assert flagged_tx_ids == {
        transaction_ids["unexplained_ref_reversal"],
        transaction_ids["conflicting_invoice_reversal"],
    }
