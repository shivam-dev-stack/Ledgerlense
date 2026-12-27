import hashlib
import json
from collections.abc import Iterator
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
from pydantic import BaseModel, ConfigDict, SecretStr, ValidationError
from pydantic.errors import PydanticInvalidForJsonSchema
from sqlalchemy import create_engine, event, func, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.auth.clerk import get_current_user
from app.core.config import Settings, get_settings
from app.db.base import Base
from app.db.session import get_db
from app.integrations import gemini_investigation
from app.integrations.gemini_investigation import (
    GeminiInvestigationError,
    GeminiInvestigationProvider,
)
from app.main import app
from app.models import (
    AnomalyDetectionRun,
    BankTransaction,
    Document,
    DocumentExtraction,
    Finding,
    FindingEvidence,
    Investigation,
    InvestigationFinding,
    InvestigationReportVersion,
    Invoice,
    PaymentAllocation,
    ReconciliationCandidate,
    ReconciliationRun,
    User,
    Vendor,
)
from app.schemas.investigation import (
    InvestigationCreate,
    InvestigationPlan,
    InvestigationReport,
    InvestigationReportDocument,
)
from app.services.investigation_tools import (
    MAX_CONTEXT_RECORDS,
    ToolTargets,
    execute_investigation_tool,
    related_tool_targets,
)
from app.services.anomaly_detection import get_finding
from app.services.audit import list_finding_evidence
from app.services.investigation_workflow import (
    InvestigationReportError,
    _compact_evidence,
    _compact_finding,
    _synthesis_prompt,
    _validate_report_references,
)
from app.services.investigations import (
    InvestigationNotFoundError,
    _persisted_investigation_status,
    create_investigation,
)
from app.services.investigation_reports import get_or_create_investigation_report
from app.api.v1.investigations import get_investigation_provider


class FakeProvider:
    model_name = "gemini-test-model"

    def __init__(
        self,
        *,
        plans: list[str | dict[str, Any] | Exception],
        reports: list[str | dict[str, Any] | Exception],
    ) -> None:
        self.plans = list(plans)
        self.reports = list(reports)
        self.prompts: list[str] = []
        self.schema_calls: list[type[Any]] = []

    def generate_json(self, *, prompt: str, response_schema: type[Any]) -> str:
        self.prompts.append(prompt)
        self.schema_calls.append(response_schema)
        responses = self.plans if response_schema is InvestigationPlan else self.reports
        if not responses:
            raise AssertionError(f"No mocked response for {response_schema.__name__}")
        response = responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response if isinstance(response, str) else json.dumps(response)


@pytest.fixture
def investigation_db(
    tmp_path: Path,
) -> Iterator[tuple[sessionmaker[Session], Settings]]:
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    @event.listens_for(engine, "connect")
    def _enable_foreign_keys(connection, _) -> None:
        cursor = connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    settings = Settings(
        postgres_db="test",
        postgres_user="test",
        postgres_password="test",
        gemini_api_key=None,
        upload_dir=tmp_path / "uploads",
    )

    def override_get_db() -> Iterator[Session]:
        with factory() as db:
            yield db

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_current_user] = lambda: User(
        id=uuid4(),
        clerk_user_id="clerk_test_user",
        email="tester@ledgerlens.test",
        first_name="Test",
        last_name="User",
        is_active=True,
    )
    try:
        yield factory, settings
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def _seed_finding(
    factory: sessionmaker[Session],
    *,
    with_evidence: bool = True,
) -> dict[str, UUID]:
    vendor_id = uuid4()
    document_id = uuid4()
    extraction_id = uuid4()
    invoice_id = uuid4()
    transaction_id = uuid4()
    finding_id = uuid4()
    evidence_id = uuid4() if with_evidence else None
    detection_run_id = uuid4()
    with factory() as db:
        db.add(
            Vendor(
                id=vendor_id,
                normalized_name="asterline supply",
                display_name="Asterline Supply",
            )
        )
        db.add(
            Document(
                id=document_id,
                original_filename="source.pdf",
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
        db.add(
            Invoice(
                id=invoice_id,
                vendor_id=vendor_id,
                invoice_number="INV-TEST-1",
                invoice_date=date(2026, 3, 10),
                due_date=None,
                currency="INR",
                total_amount=Decimal("100.00"),
                source_document_id=document_id,
                extraction_id=extraction_id,
            )
        )
        db.add(
            BankTransaction(
                id=transaction_id,
                transaction_date=date(2026, 3, 12),
                description="Supplier payment",
                reference_number="INV-TEST-1",
                direction="debit",
                amount=Decimal("100.00"),
                currency="INR",
                source_document_id=document_id,
                extraction_id=extraction_id,
                source_row_number=2,
            )
        )
        db.add(
            AnomalyDetectionRun(
                id=detection_run_id,
                status="completed",
                rule_set_version="test",
                summary={},
                completed_at=datetime.now(UTC),
            )
        )
        db.flush()
        db.add(
            Finding(
                id=finding_id,
                finding_type="duplicate_payment",
                severity="high",
                status="open",
                title="Potential repeated payment",
                description="Two referenced payments require review.",
                vendor_id=vendor_id,
                invoice_id=invoice_id,
                bank_transaction_id=transaction_id,
                detection_run_id=detection_run_id,
                rule_id="duplicate_payment.repeated_reference_amount",
                rule_version="1.0",
                deduplication_key=hashlib.sha256(finding_id.bytes).hexdigest(),
                evidence_summary={"invoice_amount": "100.00"},
            )
        )
        if evidence_id is not None:
            db.add(
                FindingEvidence(
                    id=evidence_id,
                    finding_id=finding_id,
                    source_type="invoice",
                    invoice_id=invoice_id,
                    evidence_type="invoice",
                    source_document_id=document_id,
                    source_extraction_id=extraction_id,
                    source_document_hash=hashlib.sha256(
                        document_id.bytes
                    ).hexdigest(),
                    source_extraction_version=1,
                    description="Invoice total supports the finding.",
                    source_field="total_amount",
                    expected_value="100.00",
                    observed_value="100.00",
                )
            )
        db.commit()
    return {
        "vendor_id": vendor_id,
        "invoice_id": invoice_id,
        "transaction_id": transaction_id,
        "finding_id": finding_id,
        "evidence_id": evidence_id,
    }


def _seed_reconciliation_context(
    factory: sessionmaker[Session], ids: dict[str, UUID]
) -> dict[str, UUID]:
    run_id = uuid4()
    allocation_id = uuid4()
    candidate_id = uuid4()
    with factory() as db:
        finding = db.get(Finding, ids["finding_id"])
        assert finding is not None
        db.add(
            ReconciliationRun(
                id=run_id,
                status="completed",
                algorithm_version="test-v1",
                summary={"candidate_count": 1},
                completed_at=datetime.now(UTC),
            )
        )
        db.flush()
        finding.reconciliation_run_id = run_id
        db.add(
            PaymentAllocation(
                id=allocation_id,
                invoice_id=ids["invoice_id"],
                bank_transaction_id=ids["transaction_id"],
                allocated_amount=Decimal("100.00"),
                currency="INR",
                allocation_type="approved",
                reconciliation_run_id=run_id,
            )
        )
        db.add(
            ReconciliationCandidate(
                id=candidate_id,
                reconciliation_run_id=run_id,
                candidate_key=f"test-{candidate_id.hex}",
                invoice_id=ids["invoice_id"],
                bank_transaction_id=ids["transaction_id"],
                proposed_amount=Decimal("100.00"),
                currency="INR",
                matching_reasons=["exact invoice reference"],
                matching_rule="exact_reference",
                matching_score=100,
                ambiguity_warnings=[],
                status="allocated",
            )
        )
        db.flush()
        db.add_all(
            [
                FindingEvidence(
                    finding_id=ids["finding_id"],
                    source_type="payment_allocation",
                    payment_allocation_id=allocation_id,
                    evidence_type="payment_allocation",
                    description="Stored payment allocation linked to the finding.",
                ),
                FindingEvidence(
                    finding_id=ids["finding_id"],
                    source_type="reconciliation_candidate",
                    reconciliation_candidate_id=candidate_id,
                    evidence_type="reconciliation_candidate",
                    description=(
                        "Stored reconciliation candidate linked to the finding."
                    ),
                ),
            ]
        )
        db.commit()
    return {
        "reconciliation_run_id": run_id,
        "allocation_id": allocation_id,
        "candidate_id": candidate_id,
    }


def _plan(finding_id: UUID, *tool_names: str) -> dict[str, Any]:
    return {
        "objective": "Verify the referenced payment candidate",
        "finding_ids": [str(finding_id)],
        "tool_calls": [
            {"tool_name": name, "finding_id": str(finding_id)}
            for name in tool_names
        ],
        "questions_to_verify": ["Do the source amounts and references agree?"],
        "evidence_required": ["Invoice and bank transaction records"],
    }


def _report(ids: dict[str, UUID], *, cite: bool = True) -> dict[str, Any]:
    evidence_id = ids["evidence_id"]
    return {
        "summary": {
            "statement": (
                "The stored candidate is linked to retrieved invoice and bank "
                "transaction records."
                if cite and evidence_id
                else "No financial conclusion can be established without "
                "attached finding evidence."
            ),
            "evidence_ids": [str(evidence_id)] if cite and evidence_id else [],
            "record_ids": (
                [str(ids["invoice_id"]), str(ids["transaction_id"])]
                if cite and evidence_id
                else [str(ids["finding_id"])]
            ),
        },
        "findings_reviewed": [
            {
                "finding_id": str(ids["finding_id"]),
                "status": "open",
                "assessment": "The finding remains a candidate for human review.",
            }
        ],
        "evidence_examined": (
            [
                {
                    "evidence_id": str(evidence_id),
                    "relevance": "Links the finding to the invoice total.",
                }
            ]
            if cite and evidence_id
            else []
        ),
        "observations": (
            [
                {
                    "statement": "The invoice record lists INR 100.00.",
                    "evidence_ids": [str(evidence_id)],
                    "record_ids": [str(ids["invoice_id"])],
                }
            ]
            if cite and evidence_id
            else []
        ),
        "possible_explanations": [],
        "unverified_hypotheses": [],
        "unresolved_questions": ["Confirm whether both debits settled the invoice."],
        "recommended_human_review_actions": [
            "Compare the original bank statement rows before making a decision."
        ],
        "limitations": ["The report does not determine intent."],
    }


def _run(
    factory: sessionmaker[Session],
    settings: Settings,
    provider: FakeProvider,
    ids: dict[str, UUID],
    *,
    finding_ids: list[UUID] | None = None,
) -> Investigation:
    with factory() as db:
        return create_investigation(
            db,
            request=InvestigationCreate(
                user_question="Review this potential duplicate payment",
                finding_ids=finding_ids or [ids["finding_id"]],
            ),
            settings=settings,
            provider=provider,
        )


def test_report_generation_persists_cited_json_and_markdown(
    investigation_db: tuple[sessionmaker[Session], Settings],
) -> None:
    factory, settings = investigation_db
    ids = _seed_finding(factory)
    investigation = _run(
        factory,
        settings,
        FakeProvider(plans=[_plan(ids["finding_id"])], reports=[_report(ids)]),
        ids,
    )
    assert investigation.execution_metadata["tool_call_count"] == 1
    assert investigation.execution_metadata["executed_tool_calls"][0][
        "tool_name"
    ] == "get_financial_record_context"
    assert str(ids["invoice_id"]) in investigation.execution_metadata[
        "retrieved_record_ids"
    ]
    with factory() as db:
        finding = db.get(Finding, ids["finding_id"])
        assert finding is not None
        finding.status = "under_review"
        finding.evidence_summary = {
            "expected_amount": "100.00",
            "observed_amount": "115.00",
            "currency": "INR",
        }
        db.commit()

        first = get_or_create_investigation_report(db, investigation.id)
        first_document = InvestigationReportDocument.model_validate(
            first.structured_report
        )
        first_markdown = first.markdown
        second = get_or_create_investigation_report(db, investigation.id)

    detail = first_document.detailed_finding_analysis[0]
    assert first.id == second.id
    assert second.version == 1
    assert detail.review_status == "under_review"
    assert detail.expected_amount == Decimal("100.00")
    assert detail.observed_amount == Decimal("115.00")
    assert detail.difference_amount == Decimal("15.00")
    assert detail.currency == "INR"
    assert detail.evidence_ids == [ids["evidence_id"]]
    assert ids["finding_id"] in detail.record_ids
    assert first_document.evidence_references[0].source_page_number is None
    assert first_document.evidence_references[0].source_row_number is None
    assert "# Financial Investigation Report" in first_markdown
    assert "[evidence:" in first_markdown
    assert "page None" not in first_markdown
    assert second.structured_report == first.structured_report
    assert second.markdown == first_markdown
    invalid_report = dict(first.structured_report)
    invalid_report["executive_summary"] = {
        "statement": "Uncited material claim",
        "evidence_ids": [],
        "record_ids": [],
    }
    with pytest.raises(ValidationError):
        InvestigationReportDocument.model_validate(invalid_report)


def test_report_marks_missing_evidence_and_unverified_hypotheses(
    investigation_db: tuple[sessionmaker[Session], Settings],
) -> None:
    factory, settings = investigation_db
    ids = _seed_finding(factory, with_evidence=False)
    investigation = _run(
        factory,
        settings,
        FakeProvider(
            plans=[_plan(ids["finding_id"])],
            reports=[_report(ids, cite=False)],
        ),
        ids,
    )
    with factory() as db:
        persisted = db.get(Investigation, investigation.id)
        assert persisted is not None
        source = dict(persisted.final_report)
        source["unverified_hypotheses"] = [
            {
                "statement": "A timing delay might explain the discrepancy.",
                "evidence_ids": [],
                "record_ids": [str(ids["finding_id"])],
            }
        ]
        source["possible_explanations"] = [
            {
                "statement": "An unsupported explanation should not be published.",
                "evidence_ids": [str(uuid4())],
                "record_ids": [str(ids["finding_id"])],
            }
        ]
        persisted.final_report = source
        db.commit()

        version = get_or_create_investigation_report(db, investigation.id)
    document = InvestigationReportDocument.model_validate(version.structured_report)
    detail = document.detailed_finding_analysis[0]
    assert detail.verification_status == "evidence_unavailable"
    assert detail.evidence_ids == []
    assert "could not be independently verified" in detail.review_explanation
    assert document.unverified_hypotheses[0].record_ids == [ids["finding_id"]]
    assert document.potential_explanations == []
    assert any(
        "claims referencing unavailable evidence" in item
        for item in document.limitations_and_disclaimers
    )
    assert any("no attached evidence" in item for item in document.limitations_and_disclaimers)


def test_synthesis_reports_evidence_backed_potential_duplicate(
    investigation_db: tuple[sessionmaker[Session], Settings],
) -> None:
    factory, settings = investigation_db
    ids = _seed_finding(factory)
    second_transaction_id = uuid4()
    second_evidence_id = uuid4()
    with factory() as db:
        original = db.get(BankTransaction, ids["transaction_id"])
        assert original is not None
        db.add(
            BankTransaction(
                id=second_transaction_id,
                transaction_date=date(2026, 3, 13),
                description="Supplier payment repeated",
                reference_number=original.reference_number,
                direction="debit",
                amount=Decimal("100.00"),
                currency="INR",
                source_document_id=original.source_document_id,
                extraction_id=original.extraction_id,
                source_row_number=3,
            )
        )
        db.flush()
        db.add(
            FindingEvidence(
                id=second_evidence_id,
                finding_id=ids["finding_id"],
                source_type="bank_transaction",
                bank_transaction_id=second_transaction_id,
                evidence_type="bank_transaction",
                description="Second debit with the same invoice reference.",
            )
        )
        db.commit()
    report = _report(ids)
    report["summary"] = {
        "statement": (
            "Two retrieved debits share the invoice reference and amount; "
            "this is a potential duplicate payment for human review."
        ),
        "evidence_ids": [str(ids["evidence_id"]), str(second_evidence_id)],
        "record_ids": [
            str(ids["invoice_id"]),
            str(ids["transaction_id"]),
            str(second_transaction_id),
        ],
    }
    report["observations"] = [
        {
            "statement": (
                "The two debits are dated March 12 and March 13 and each "
                "records INR 100.00 against the same invoice reference."
            ),
            "evidence_ids": [str(second_evidence_id)],
            "record_ids": [
                str(ids["transaction_id"]),
                str(second_transaction_id),
            ],
        }
    ]
    provider = FakeProvider(
        plans=[_plan(ids["finding_id"])],
        reports=[report],
    )

    investigation = _run(factory, settings, provider, ids)

    assert investigation.status == "completed_with_evidence"
    assert investigation.final_report["summary"]["record_ids"] == [
        str(ids["invoice_id"]),
        str(ids["transaction_id"]),
        str(second_transaction_id),
    ]
    synthesis_prompt = provider.prompts[-1]
    assert "same currency, direction" in synthesis_prompt
    assert "Analyze dates and transaction timelines" in synthesis_prompt
    assert "similar amounts alone do not establish duplication" in synthesis_prompt
    assert str(second_transaction_id) in synthesis_prompt


def test_synthesis_does_not_conflate_similar_payments_for_distinct_invoices(
    investigation_db: tuple[sessionmaker[Session], Settings],
) -> None:
    factory, settings = investigation_db
    ids = _seed_finding(factory)
    second_invoice_id = uuid4()
    second_transaction_id = uuid4()
    second_evidence_ids = [uuid4(), uuid4()]
    extraction_id = uuid4()
    run_id = uuid4()
    allocation_ids = [uuid4(), uuid4()]
    with factory() as db:
        original_invoice = db.get(Invoice, ids["invoice_id"])
        original_transaction = db.get(BankTransaction, ids["transaction_id"])
        assert original_invoice is not None
        assert original_transaction is not None
        db.add(
            DocumentExtraction(
                id=extraction_id,
                document_id=original_invoice.source_document_id,
                extraction_version=2,
                extraction_status="completed",
                raw_extraction={},
                validation_errors=[],
                extracted_at=datetime.now(UTC),
            )
        )
        db.flush()
        db.add(
            Invoice(
                id=second_invoice_id,
                vendor_id=original_invoice.vendor_id,
                invoice_number="INV-TEST-2",
                invoice_date=date(2026, 3, 11),
                due_date=None,
                currency="INR",
                total_amount=Decimal("99.00"),
                source_document_id=original_invoice.source_document_id,
                extraction_id=extraction_id,
            )
        )
        db.add(
            BankTransaction(
                id=second_transaction_id,
                transaction_date=date(2026, 3, 14),
                description="Payment for INV-TEST-2",
                reference_number="INV-TEST-2",
                direction="debit",
                amount=Decimal("99.00"),
                currency="INR",
                source_document_id=original_transaction.source_document_id,
                extraction_id=original_transaction.extraction_id,
                source_row_number=3,
            )
        )
        db.add(
            ReconciliationRun(
                id=run_id,
                status="completed",
                algorithm_version="test-v1",
                summary={},
                completed_at=datetime.now(UTC),
            )
        )
        db.flush()
        db.add_all(
            [
                PaymentAllocation(
                    id=allocation_ids[0],
                    invoice_id=ids["invoice_id"],
                    bank_transaction_id=ids["transaction_id"],
                    allocated_amount=Decimal("100.00"),
                    currency="INR",
                    allocation_type="approved",
                    reconciliation_run_id=run_id,
                ),
                PaymentAllocation(
                    id=allocation_ids[1],
                    invoice_id=second_invoice_id,
                    bank_transaction_id=second_transaction_id,
                    allocated_amount=Decimal("99.00"),
                    currency="INR",
                    allocation_type="approved",
                    reconciliation_run_id=run_id,
                ),
                FindingEvidence(
                    id=second_evidence_ids[0],
                    finding_id=ids["finding_id"],
                    source_type="invoice",
                    invoice_id=second_invoice_id,
                    evidence_type="invoice",
                    description="Separate invoice with a similar amount.",
                ),
                FindingEvidence(
                    id=second_evidence_ids[1],
                    finding_id=ids["finding_id"],
                    source_type="bank_transaction",
                    bank_transaction_id=second_transaction_id,
                    evidence_type="bank_transaction",
                    description="Payment referencing the second invoice.",
                ),
            ]
        )
        db.commit()
    cited_record_ids = [
        str(ids["invoice_id"]),
        str(second_invoice_id),
        str(ids["transaction_id"]),
        str(second_transaction_id),
        *(str(item) for item in allocation_ids),
    ]
    report = _report(ids)
    report["summary"] = {
        "statement": (
            "The INR 100.00 and INR 99.00 debits are allocated to two distinct "
            "invoice references; similar amounts alone do not show duplication."
        ),
        "evidence_ids": [
            str(ids["evidence_id"]),
            *(str(item) for item in second_evidence_ids),
        ],
        "record_ids": cited_record_ids,
    }
    report["observations"] = [
        {
            "statement": (
                "Each retrieved debit is allocated to its separately referenced "
                "invoice, with amounts of INR 100.00 and INR 99.00."
            ),
            "evidence_ids": [str(item) for item in second_evidence_ids],
            "record_ids": cited_record_ids,
        }
    ]
    provider = FakeProvider(
        plans=[_plan(ids["finding_id"])],
        reports=[report],
    )

    investigation = _run(factory, settings, provider, ids)

    assert investigation.status == "completed_with_evidence"
    assert "two distinct invoice references" in (
        investigation.final_report["summary"]["statement"]
    )
    assert "allocations" in provider.prompts[-1]
    assert str(allocation_ids[0]) in provider.prompts[-1]
    assert str(allocation_ids[1]) in provider.prompts[-1]


@pytest.mark.parametrize(
    ("tool_name", "target_field"),
    [
        ("get_invoice_details", "invoice_ids"),
        ("get_bank_transaction_details", "transaction_ids"),
    ],
)
def test_missing_financial_record_ids_cannot_be_cited_as_retrieved(
    investigation_db: tuple[sessionmaker[Session], Settings],
    tool_name: str,
    target_field: str,
) -> None:
    factory, _ = investigation_db
    ids = _seed_finding(factory, with_evidence=False)
    missing_record_id = uuid4()
    with factory() as db:
        finding = get_finding(db, ids["finding_id"])
        assert finding is not None
        targets = ToolTargets(
            finding_id=ids["finding_id"],
            **{target_field: [missing_record_id]},
        )
        result = execute_investigation_tool(
            db,
            tool_name=tool_name,
            targets=targets,
        )
        state = {
            "investigation_id": str(uuid4()),
            "user_question": "Review this missing record",
            "investigation_plan": {},
            "retrieved_findings": [_compact_finding(finding)],
            "retrieved_evidence": [],
            "tool_results": [result.model_dump(mode="json")],
        }

    assert result.record_ids == []
    assert result.data["not_found"] == [str(missing_record_id)]
    assert str(missing_record_id) in _synthesis_prompt(state, None)
    report = _report(ids, cite=False)
    report["observations"] = [
        {
            "statement": "The missing record contains a payment of INR 100.00.",
            "evidence_ids": [],
            "record_ids": [str(missing_record_id)],
        }
    ]
    with pytest.raises(
        InvestigationReportError,
        match="unavailable or unretrieved records",
    ):
        _validate_report_references(
            InvestigationReport.model_validate(report),
            state,
        )


def test_synthesis_explicitly_withholds_conclusion_when_finding_evidence_is_empty(
    investigation_db: tuple[sessionmaker[Session], Settings],
) -> None:
    factory, settings = investigation_db
    ids = _seed_finding(factory, with_evidence=False)
    report = _report(ids, cite=False)
    provider = FakeProvider(
        plans=[_plan(ids["finding_id"], "get_finding_evidence")],
        reports=[report],
    )

    investigation = _run(factory, settings, provider, ids)

    assert investigation.status == "completed_insufficient_evidence"
    assert investigation.final_report["evidence_examined"] == []
    assert investigation.final_report["observations"] == []
    assert "No financial conclusion can be established" in (
        investigation.final_report["summary"]["statement"]
    )
    assert "no financial conclusion can be established" in provider.prompts[-1]


def test_synthesis_calls_out_conflicting_invoice_and_payment_amounts(
    investigation_db: tuple[sessionmaker[Session], Settings],
) -> None:
    factory, settings = investigation_db
    ids = _seed_finding(factory)
    conflicting_transaction_id = uuid4()
    conflicting_evidence_id = uuid4()
    with factory() as db:
        original = db.get(BankTransaction, ids["transaction_id"])
        assert original is not None
        db.add(
            BankTransaction(
                id=conflicting_transaction_id,
                transaction_date=date(2026, 3, 13),
                description="Conflicting supplier debit",
                reference_number=original.reference_number,
                direction="debit",
                amount=Decimal("115.00"),
                currency="INR",
                source_document_id=original.source_document_id,
                extraction_id=original.extraction_id,
                source_row_number=3,
            )
        )
        db.add(
            FindingEvidence(
                id=conflicting_evidence_id,
                finding_id=ids["finding_id"],
                source_type="bank_transaction",
                bank_transaction_id=conflicting_transaction_id,
                evidence_type="bank_transaction",
                description="Additional debit whose amount conflicts with invoice.",
            )
        )
        db.commit()
    report = _report(ids)
    report["summary"] = {
        "statement": (
            "The retrieved invoice total is INR 100.00, but the additional "
            "referenced debit is INR 115.00; no financial conclusion can be "
            "established until this conflict is reviewed."
        ),
        "evidence_ids": [str(ids["evidence_id"]), str(conflicting_evidence_id)],
        "record_ids": [
            str(ids["invoice_id"]),
            str(ids["transaction_id"]),
            str(conflicting_transaction_id),
        ],
    }
    report["observations"] = [
        {
            "statement": (
                "The retrieved invoice amount and referenced debit amount "
                "conflict."
            ),
            "evidence_ids": [str(conflicting_evidence_id)],
            "record_ids": [
                str(ids["invoice_id"]),
                str(conflicting_transaction_id),
            ],
        }
    ]
    provider = FakeProvider(
        plans=[_plan(ids["finding_id"])],
        reports=[report],
    )

    investigation = _run(factory, settings, provider, ids)

    assert investigation.status == "completed_with_evidence"
    assert "no financial conclusion can be established" in (
        investigation.final_report["summary"]["statement"]
    )
    assert str(conflicting_transaction_id) in provider.prompts[-1]


def test_report_preserves_actual_bank_csv_row_citation(
    investigation_db: tuple[sessionmaker[Session], Settings],
) -> None:
    factory, settings = investigation_db
    ids = _seed_finding(factory)
    investigation = _run(
        factory,
        settings,
        FakeProvider(plans=[_plan(ids["finding_id"])], reports=[_report(ids)]),
        ids,
    )
    csv_evidence_id = uuid4()
    with factory() as db:
        db.add(
            FindingEvidence(
                id=csv_evidence_id,
                finding_id=ids["finding_id"],
                source_type="bank_transaction",
                bank_transaction_id=ids["transaction_id"],
                evidence_type="source_csv_row",
                source_row_number=2,
                description="Bank transaction from the stored statement row.",
            )
        )
        db.commit()
        version = get_or_create_investigation_report(db, investigation.id)

    document = InvestigationReportDocument.model_validate(version.structured_report)
    citation = next(
        item
        for item in document.evidence_references
        if item.evidence_id == csv_evidence_id
    )
    assert citation.source_row_number == 2
    assert citation.source_page_number is None
    assert f"row 2" in version.markdown


def test_workflow_completes_with_cited_report_and_read_only_tools(
    investigation_db: tuple[sessionmaker[Session], Settings],
) -> None:
    factory, settings = investigation_db
    ids = _seed_finding(factory)
    provider = FakeProvider(
        plans=[
            _plan(
                ids["finding_id"],
                "get_invoice_details",
                "get_bank_transaction_details",
                "get_payment_allocations",
                "compare_related_transactions",
            )
        ],
        reports=[_report(ids)],
    )

    investigation = _run(factory, settings, provider, ids)

    assert investigation.status == "completed_with_evidence"
    assert investigation.related_finding_ids == [ids["finding_id"]]
    assert investigation.model_name == provider.model_name
    assert investigation.workflow_version == "langgraph-investigation-v1"
    assert investigation.final_report is not None
    assert investigation.final_report["observations"][0]["evidence_ids"] == [
        str(ids["evidence_id"])
    ]
    assert investigation.execution_metadata["tool_call_count"] == 2
    assert investigation.execution_metadata["retrieved_evidence_ids"] == [
        str(ids["evidence_id"])
    ]
    assert investigation.execution_metadata["evidence_count"] == 1
    assert set(investigation.execution_metadata["retrieved_record_ids"]).issuperset(
        {str(ids["invoice_id"]), str(ids["transaction_id"])}
    )
    assert investigation.execution_metadata["tool_call_limit"] == (
        settings.investigation_max_tool_calls + 1
    )
    assert [
        item["tool_name"]
        for item in investigation.execution_metadata["executed_tool_calls"]
    ] == ["get_financial_record_context", "compare_related_transactions"]
    assert [
        item["returned_item_count"]
        for item in investigation.execution_metadata["executed_tool_calls"]
    ] == [2, 0]
    assert investigation.execution_metadata["financial_record_counts_by_finding"] == {
        str(ids["finding_id"]): 2
    }
    assert investigation.execution_metadata["completed_nodes"] == [
        "validate",
        "plan",
        "retrieve_findings",
        "retrieve_evidence",
        "execute_tools",
        "synthesize",
        "validate_result",
        "complete",
    ]
    assert InvestigationReport.model_validate(investigation.final_report)
    with factory() as db:
        assert db.scalar(select(func.count()).select_from(PaymentAllocation)) == 0


def test_financial_context_retrieves_seeded_invoice_payment_and_reconciliation_records(
    investigation_db: tuple[sessionmaker[Session], Settings],
) -> None:
    factory, _ = investigation_db
    ids = _seed_finding(factory, with_evidence=False)
    related_ids = _seed_reconciliation_context(factory, ids)

    with factory() as db:
        finding = db.get(Finding, ids["finding_id"])
        assert finding is not None
        finding.vendor_id = None
        finding.invoice_id = None
        finding.bank_transaction_id = None
        db.commit()

    with factory() as db:
        finding = get_finding(db, ids["finding_id"])
        assert finding is not None
        evidence_result = list_finding_evidence(
            db, finding_id=ids["finding_id"], limit=100, offset=0
        )
        assert evidence_result is not None
        evidence_rows, _ = evidence_result
        targets = related_tool_targets(
            finding_id=ids["finding_id"],
            finding=_compact_finding(finding),
            evidence=[_compact_evidence(row) for row in evidence_rows],
        )
        result = execute_investigation_tool(
            db,
            tool_name="get_financial_record_context",
            targets=targets,
        )
        reconciliation_result = execute_investigation_tool(
            db,
            tool_name="get_reconciliation_records",
            targets=targets,
        )

    context = result.data
    assert context["invoices"]["items"][0]["id"] == str(ids["invoice_id"])
    assert context["invoices"]["items"][0]["amount"] == "100.00"
    assert context["bank_transactions"]["items"][0]["id"] == str(
        ids["transaction_id"]
    )
    assert context["bank_transactions"]["items"][0]["direction"] == "debit"
    assert context["allocations"]["items"][0]["id"] == str(
        related_ids["allocation_id"]
    )
    assert context["reconciliation"]["runs"][0]["id"] == str(
        related_ids["reconciliation_run_id"]
    )
    assert context["reconciliation"]["candidates"][0]["id"] == str(
        related_ids["candidate_id"]
    )
    assert str(related_ids["candidate_id"]) in {
        str(record_id) for record_id in reconciliation_result.record_ids
    }
    assert {
        ids["invoice_id"],
        ids["transaction_id"],
        related_ids["allocation_id"],
        related_ids["reconciliation_run_id"],
        related_ids["candidate_id"],
    }.issubset(set(result.record_ids))


def test_empty_financial_context_fails_before_synthesis_without_inventing_records(
    investigation_db: tuple[sessionmaker[Session], Settings],
) -> None:
    factory, settings = investigation_db
    ids = _seed_finding(factory, with_evidence=False)
    with factory() as db:
        finding = db.get(Finding, ids["finding_id"])
        assert finding is not None
        finding.vendor_id = None
        finding.invoice_id = None
        finding.bank_transaction_id = None
        db.commit()
        targets = related_tool_targets(
            finding_id=ids["finding_id"],
            finding=_compact_finding(finding),
            evidence=[],
        )
        context = execute_investigation_tool(
            db,
            tool_name="get_financial_record_context",
            targets=targets,
        )
        assert context.data["invoices"]["items"] == []
        assert context.data["bank_transactions"]["items"] == []
        assert context.data["allocations"]["items"] == []
        assert context.data["reconciliation"]["runs"] == []
        assert context.data["reconciliation"]["candidates"] == []
        assert context.record_ids == []
    provider = FakeProvider(
        plans=[_plan(ids["finding_id"])],
        reports=[],
    )

    investigation = _run(factory, settings, provider, ids)

    assert investigation.status == "failed"
    assert investigation.error_summary == {
        "code": "no_financial_evidence",
        "error_type": "InvestigationEvidenceError",
        "detail": (
            "No financial conclusion can be established because linked source "
            "financial records were not retrieved."
        ),
    }
    assert investigation.execution_metadata["tool_call_count"] == 1
    assert investigation.execution_metadata["executed_tool_calls"][0][
        "record_ids"
    ] == []
    assert len(provider.prompts) == 1
    assert provider.schema_calls == [InvestigationPlan]


def test_missing_invoice_tool_result_does_not_report_the_requested_id_as_found(
    investigation_db: tuple[sessionmaker[Session], Settings],
) -> None:
    factory, _ = investigation_db
    ids = _seed_finding(factory)
    missing_invoice_id = uuid4()
    with factory() as db:
        result = execute_investigation_tool(
            db,
            tool_name="get_invoice_details",
            targets=ToolTargets(
                finding_id=ids["finding_id"],
                invoice_ids=[missing_invoice_id],
            ),
        )

    assert result.data["items"] == []
    assert result.data["not_found"] == [str(missing_invoice_id)]
    assert result.record_ids == []


def test_payment_allocation_tool_limits_returned_records(
    investigation_db: tuple[sessionmaker[Session], Settings],
) -> None:
    factory, _ = investigation_db
    ids = _seed_finding(factory, with_evidence=False)
    run_ids = [uuid4() for _ in range(MAX_CONTEXT_RECORDS + 1)]
    with factory() as db:
        db.add_all(
            [
                ReconciliationRun(
                    id=run_id,
                    status="completed",
                    algorithm_version="test-v1",
                    summary={},
                    completed_at=datetime.now(UTC),
                )
                for run_id in run_ids
            ]
        )
        db.flush()
        db.add_all(
            [
                PaymentAllocation(
                    invoice_id=ids["invoice_id"],
                    bank_transaction_id=ids["transaction_id"],
                    allocated_amount=Decimal("1.00"),
                    currency="INR",
                    allocation_type="approved",
                    reconciliation_run_id=run_id,
                )
                for run_id in run_ids
            ]
        )
        db.commit()
        result = execute_investigation_tool(
            db,
            tool_name="get_payment_allocations",
            targets=ToolTargets(
                finding_id=ids["finding_id"],
                invoice_ids=[ids["invoice_id"]],
            ),
        )

    assert len(result.data["items"]) == MAX_CONTEXT_RECORDS
    assert result.data["not_found"] == []
    assert len(result.record_ids) == 2 + 2 * MAX_CONTEXT_RECORDS


def test_each_selected_finding_needs_retrieved_financial_records(
    investigation_db: tuple[sessionmaker[Session], Settings],
) -> None:
    factory, settings = investigation_db
    first_ids = _seed_finding(factory)
    second_finding_id = uuid4()
    with factory() as db:
        first_finding = db.get(Finding, first_ids["finding_id"])
        assert first_finding is not None
        db.add(
            Finding(
                id=second_finding_id,
                finding_type="unmatched_payment",
                severity="medium",
                status="open",
                title="Unlinked payment finding",
                description="This finding has no canonical financial references.",
                detection_run_id=first_finding.detection_run_id,
                rule_id="test.unlinked",
                rule_version="1.0",
                deduplication_key=hashlib.sha256(
                    second_finding_id.bytes
                ).hexdigest(),
                evidence_summary={},
            )
        )
        db.commit()

    plan = _plan(first_ids["finding_id"])
    plan["finding_ids"] = [
        str(first_ids["finding_id"]),
        str(second_finding_id),
    ]
    provider = FakeProvider(plans=[plan], reports=[])
    investigation = _run(
        factory,
        settings,
        provider,
        first_ids,
        finding_ids=[first_ids["finding_id"], second_finding_id],
    )

    assert investigation.status == "partially_investigated"
    assert investigation.error_summary["code"] == "no_financial_evidence"
    assert investigation.execution_metadata["financial_record_counts_by_finding"] == {
        str(first_ids["finding_id"]): 2,
        str(second_finding_id): 0,
    }
    assert investigation.execution_metadata["tool_call_count"] == 2
    assert provider.schema_calls == [InvestigationPlan]


def test_investigation_without_available_findings_fails_before_planning(
    investigation_db: tuple[sessionmaker[Session], Settings],
) -> None:
    factory, settings = investigation_db
    provider = FakeProvider(plans=[], reports=[])
    with factory() as db:
        investigation = create_investigation(
            db,
            request=InvestigationCreate(user_question="Review recent discrepancies"),
            settings=settings,
            provider=provider,
        )

    assert investigation.status == "failed"
    assert investigation.error_summary == {
        "code": "no_findings_available",
        "error_type": "InvestigationEvidenceError",
    }
    assert provider.prompts == []



def test_missing_evidence_is_reported_without_invented_citations(
    investigation_db: tuple[sessionmaker[Session], Settings],
) -> None:
    factory, settings = investigation_db
    ids = _seed_finding(factory, with_evidence=False)
    empty_report = _report(ids, cite=False)
    empty_report["limitations"] = [
        "No evidence records are attached to this finding."
    ]
    provider = FakeProvider(
        plans=[_plan(ids["finding_id"], "get_finding_evidence")],
        reports=[empty_report],
    )

    investigation = _run(factory, settings, provider, ids)

    assert investigation.status == "completed_insufficient_evidence"
    assert investigation.final_report["evidence_examined"] == []
    assert investigation.final_report["observations"] == []
    assert investigation.execution_metadata["evidence_count"] == 0


def test_invalid_planner_output_retries_once_then_persists_failure(
    investigation_db: tuple[sessionmaker[Session], Settings],
) -> None:
    factory, settings = investigation_db
    ids = _seed_finding(factory)
    provider = FakeProvider(
        plans=["not-json", "still-not-json"],
        reports=[],
    )

    investigation = _run(factory, settings, provider, ids)

    assert investigation.status == "failed"
    assert investigation.error_summary == {
        "code": "invalid_planner_output",
        "error_type": "InvestigationPlanError",
    }
    assert len(provider.prompts) == 2
    assert "Validation feedback to correct" in provider.prompts[1]
    assert investigation.final_report is None


def test_tool_call_limit_is_enforced_and_graph_terminates(
    investigation_db: tuple[sessionmaker[Session], Settings],
) -> None:
    factory, settings = investigation_db
    settings.investigation_max_tool_calls = 1
    ids = _seed_finding(factory)
    over_limit = _plan(
        ids["finding_id"], "get_invoice_details", "get_bank_transaction_details"
    )
    provider = FakeProvider(plans=[over_limit, over_limit], reports=[])

    investigation = _run(factory, settings, provider, ids)

    assert investigation.status == "failed"
    assert investigation.error_summary["code"] == "invalid_planner_output"
    assert investigation.execution_metadata["completed_nodes"] == [
        "validate",
        "plan",
        "failed",
    ]
    assert len(provider.prompts) == 2


def test_report_validation_retries_invalid_evidence_reference(
    investigation_db: tuple[sessionmaker[Session], Settings],
) -> None:
    factory, settings = investigation_db
    ids = _seed_finding(factory)
    invalid_report = _report(ids)
    invalid_report["observations"][0]["evidence_ids"] = [str(uuid4())]
    provider = FakeProvider(
        plans=[_plan(ids["finding_id"])],
        reports=[invalid_report, _report(ids)],
    )

    investigation = _run(factory, settings, provider, ids)

    assert investigation.status == "completed_with_evidence"
    report_prompts = [
        prompt for prompt, schema in zip(provider.prompts, provider.schema_calls)
        if schema is InvestigationReport
    ]
    assert len(report_prompts) == 2
    assert "Validation feedback to correct" in report_prompts[1]
    assert "claim referenced unavailable evidence" in report_prompts[1]
    assert "Every MaterialClaim must cite at least one exact ID" in report_prompts[0]
    assert "investigation_id" in report_prompts[0]
    assert investigation.final_report["observations"][0]["evidence_ids"] == [
        str(ids["evidence_id"])
    ]


def test_investigation_id_is_not_accepted_as_a_record_citation(
    investigation_db: tuple[sessionmaker[Session], Settings],
) -> None:
    factory, _ = investigation_db
    ids = _seed_finding(factory, with_evidence=False)
    investigation_id = uuid4()
    report_data = _report(ids, cite=False)
    report_data["summary"]["record_ids"] = [str(investigation_id)]
    with factory() as db:
        finding = get_finding(db, ids["finding_id"])
        assert finding is not None
        state = {
            "investigation_id": str(investigation_id),
            "retrieved_findings": [_compact_finding(finding)],
            "retrieved_evidence": [],
            "tool_results": [],
        }

    with pytest.raises(
        InvestigationReportError,
        match="unavailable or unretrieved records",
    ):
        _validate_report_references(
            InvestigationReport.model_validate(report_data),
            state,
        )


def test_invalid_synthesis_persists_sanitized_reason_after_retry(
    investigation_db: tuple[sessionmaker[Session], Settings],
) -> None:
    factory, settings = investigation_db
    ids = _seed_finding(factory)
    invalid_report = _report(ids)
    invalid_evidence_id = uuid4()
    invalid_report["observations"][0]["evidence_ids"] = [
        str(invalid_evidence_id)
    ]
    provider = FakeProvider(
        plans=[_plan(ids["finding_id"])],
        reports=[invalid_report, invalid_report],
    )

    investigation = _run(factory, settings, provider, ids)

    assert investigation.status == "partially_investigated"
    assert investigation.error_summary == {
        "code": "invalid_synthesis_output",
        "error_type": "InvestigationReportError",
        "detail": (
            "invalid synthesis output after retry (InvestigationReportError): "
            "claim referenced unavailable evidence"
        ),
    }
    report_prompts = [
        prompt for prompt, schema in zip(provider.prompts, provider.schema_calls)
        if schema is InvestigationReport
    ]
    assert len(report_prompts) == 2
    assert "claim referenced unavailable evidence" in report_prompts[1]
    assert str(invalid_evidence_id) not in report_prompts[1]
    assert str(invalid_evidence_id) not in json.dumps(investigation.error_summary)


def test_provider_failure_is_persisted_without_exception_details(
    investigation_db: tuple[sessionmaker[Session], Settings],
) -> None:
    factory, settings = investigation_db
    ids = _seed_finding(factory)
    provider = FakeProvider(
        plans=[GeminiInvestigationError("provider_error")],
        reports=[],
    )

    investigation = _run(factory, settings, provider, ids)

    assert investigation.status == "failed"
    assert investigation.error_summary == {
        "code": "provider_error",
        "error_type": "GeminiInvestigationError",
    }
    assert "secret" not in json.dumps(investigation.error_summary)


def test_failure_after_retrieval_is_partially_investigated(
    investigation_db: tuple[sessionmaker[Session], Settings],
) -> None:
    factory, settings = investigation_db
    ids = _seed_finding(factory)
    provider = FakeProvider(
        plans=[_plan(ids["finding_id"])],
        reports=[GeminiInvestigationError("provider_error")],
    )

    investigation = _run(factory, settings, provider, ids)

    assert investigation.status == "partially_investigated"
    assert investigation.execution_metadata["tool_call_count"] == 1
    assert investigation.execution_metadata["evidence_count"] == 1
    assert investigation.final_report is None
    assert investigation.error_summary == {
        "code": "provider_error",
        "error_type": "GeminiInvestigationError",
    }


@pytest.mark.parametrize(
    ("workflow_status", "metadata", "expected_status"),
    [
        (
            "completed",
            {"tool_call_count": 1, "evidence_count": 1},
            "completed_with_evidence",
        ),
        (
            "completed",
            {"tool_call_count": 1, "evidence_count": 0},
            "completed_insufficient_evidence",
        ),
        (
            "completed",
            {"tool_call_count": 0, "evidence_count": 0},
            "completed_insufficient_evidence",
        ),
        (
            "failed",
            {
                "tool_call_count": 1,
                "evidence_count": 0,
                "retrieved_record_ids": [str(uuid4())],
            },
            "partially_investigated",
        ),
        ("failed", {"tool_call_count": 1, "evidence_count": 0}, "failed"),
        ("failed", {"tool_call_count": 0, "evidence_count": 0}, "failed"),
    ],
)
def test_persisted_status_uses_workflow_and_retrieval_counts(
    workflow_status: str,
    metadata: dict[str, object],
    expected_status: str,
) -> None:
    assert (
        _persisted_investigation_status(workflow_status, metadata)
        == expected_status
    )


def test_requested_missing_finding_fails_before_persistence(
    investigation_db: tuple[sessionmaker[Session], Settings],
) -> None:
    factory, settings = investigation_db
    provider = FakeProvider(plans=[], reports=[])
    with factory() as db:
        with pytest.raises(InvestigationNotFoundError):
            create_investigation(
                db,
                request=InvestigationCreate(
                    user_question="Review a missing finding",
                    finding_ids=[uuid4()],
                ),
                settings=settings,
                provider=provider,
            )
        assert db.scalar(select(func.count()).select_from(Investigation)) == 0
    assert provider.prompts == []


@pytest.mark.anyio
async def test_investigation_api_create_list_get_and_report(
    investigation_db: tuple[sessionmaker[Session], Settings],
) -> None:
    factory, _ = investigation_db
    ids = _seed_finding(factory)
    provider = FakeProvider(
        plans=[_plan(ids["finding_id"])],
        reports=[_report(ids)],
    )
    app.dependency_overrides[get_investigation_provider] = lambda: provider
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://test"
    ) as client:
        response = await client.post(
            "/api/v1/investigations",
            json={
                "user_question": "Review this candidate",
                "finding_ids": [str(ids["finding_id"])],
            },
        )
        assert response.status_code == 201
        investigation_id = response.json()["id"]
        assert response.json()["status"] == "completed_with_evidence"
        assert response.json()["related_finding_ids"] == [str(ids["finding_id"])]

        list_response = await client.get(
            "/api/v1/investigations",
            params={
                "status": "completed_with_evidence",
                "limit": 1,
                "offset": 0,
            },
        )
        assert list_response.status_code == 200
        assert list_response.json()["total"] == 1

        get_response = await client.get(
            f"/api/v1/investigations/{investigation_id}"
        )
        assert get_response.status_code == 200

        report_response = await client.get(
            f"/api/v1/investigations/{investigation_id}/report"
        )
        assert report_response.status_code == 200
        report_body = report_response.json()["report"]
        assert report_body["title"] == "Financial Investigation Report"
        assert report_body["executive_summary"]["record_ids"]
        assert report_body["verified_observations"]
        assert report_body["detailed_finding_analysis"][0]["evidence_ids"]

        markdown_response = await client.get(
            f"/api/v1/investigations/{investigation_id}/report/markdown"
        )
        assert markdown_response.status_code == 200
        assert markdown_response.headers["content-type"].startswith("text/markdown")
        assert "# Financial Investigation Report" in markdown_response.text

        audit_response = await client.get(
            "/api/v1/audit/events",
            params={
                "event_type": "investigation.completed",
                "entity_id": investigation_id,
            },
        )
        assert audit_response.status_code == 200
        assert audit_response.json()["total"] == 1
        report_audit = await client.get(
            "/api/v1/audit/events",
            params={
                "event_type": "investigation.report_generated",
                "entity_id": investigation_id,
            },
        )
        assert report_audit.status_code == 200
        assert report_audit.json()["total"] == 1

        running = Investigation(
            user_question="Wait for completion",
            status="running",
            workflow_version="test",
            model_name="test-model",
            execution_metadata={},
            finding_links=[],
        )
        with factory() as db:
            db.add(running)
            db.commit()
            running_id = running.id
        incomplete = await client.get(
            f"/api/v1/investigations/{running_id}/report"
        )
        assert incomplete.status_code == 409
        incomplete_markdown = await client.get(
            f"/api/v1/investigations/{running_id}/report/markdown"
        )
        assert incomplete_markdown.status_code == 409
        missing_id = uuid4()
        missing_report = await client.get(
            f"/api/v1/investigations/{missing_id}/report"
        )
        assert missing_report.status_code == 404
        missing_markdown = await client.get(
            f"/api/v1/investigations/{missing_id}/report/markdown"
        )
        assert missing_markdown.status_code == 404


@pytest.mark.anyio
async def test_investigation_api_insufficient_evidence_persists_final_report_and_serves_report(
    investigation_db: tuple[sessionmaker[Session], Settings],
) -> None:
    factory, _ = investigation_db
    ids = _seed_finding(factory, with_evidence=False)
    empty_report = _report(ids, cite=False)
    empty_report["limitations"] = [
        "No evidence records are attached to this finding."
    ]
    provider = FakeProvider(
        plans=[_plan(ids["finding_id"], "get_finding_evidence")],
        reports=[empty_report],
    )
    app.dependency_overrides[get_investigation_provider] = lambda: provider
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://test"
    ) as client:
        response = await client.post(
            "/api/v1/investigations",
            json={
                "user_question": "Review finding without stored evidence",
                "finding_ids": [str(ids["finding_id"])],
            },
        )
        assert response.status_code == 201
        body = response.json()
        assert body["status"] == "completed_insufficient_evidence"
        assert body["final_report"] is not None

        investigation_id = body["id"]
        report_response = await client.get(
            f"/api/v1/investigations/{investigation_id}/report"
        )
        assert report_response.status_code == 200
        assert (
            report_response.json()["report"]["detailed_finding_analysis"][0][
                "verification_status"
            ]
            == "evidence_unavailable"
        )

        markdown_response = await client.get(
            f"/api/v1/investigations/{investigation_id}/report/markdown"
        )
        assert markdown_response.status_code == 200


@pytest.mark.anyio
async def test_investigation_api_without_available_findings_persists_failed_record(
    investigation_db: tuple[sessionmaker[Session], Settings],
) -> None:
    provider = FakeProvider(plans=[], reports=[])
    app.dependency_overrides[get_investigation_provider] = lambda: provider
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://test"
    ) as client:
        response = await client.post(
            "/api/v1/investigations",
            json={"user_question": "Review recent discrepancies"},
        )
        assert response.status_code == 201
        body = response.json()
        assert body["status"] == "failed"
        assert body["final_report"] is None
        assert body["error_summary"] == {
            "code": "no_findings_available",
            "error_type": "InvestigationEvidenceError",
        }
        assert provider.prompts == []

        report_response = await client.get(
            f"/api/v1/investigations/{body['id']}/report"
        )
        assert report_response.status_code == 409


def test_tool_id_schema_rejects_invalid_ids_and_plan_tool_names(
) -> None:
    with pytest.raises(ValidationError):
        ToolTargets(finding_id=uuid4(), invoice_ids=["not-a-uuid"])
    with pytest.raises(ValidationError):
        InvestigationPlan.model_validate(
            {
                "objective": "Read records",
                "finding_ids": [str(uuid4())],
                "tool_calls": [
                    {"tool_name": "run_arbitrary_sql", "finding_id": str(uuid4())}
                ],
            }
        )


def test_gemini_provider_uses_configured_timeout_and_maps_transport_errors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = Settings(
        postgres_db="test",
        postgres_user="test",
        postgres_password="test",
        gemini_api_key=SecretStr("test-key"),
        investigation_model="test-model",
        investigation_timeout_seconds=7,
    )
    seen: dict[str, Any] = {}

    class FakeModels:
        def generate_content(self, **kwargs: Any) -> None:
            config = kwargs["config"]
            seen["temperature"] = config.temperature
            raise httpx.TimeoutException("private transport detail")

    class FakeClient:
        models = FakeModels()

        def __init__(self, *, api_key: str, http_options: Any) -> None:
            seen["api_key"] = api_key
            seen["timeout"] = http_options.timeout
            self.closed = False

        def close(self) -> None:
            self.closed = True
            seen["closed"] = True

    monkeypatch.setattr(gemini_investigation.genai, "Client", FakeClient)
    provider = GeminiInvestigationProvider(settings)

    with pytest.raises(GeminiInvestigationError) as error:
        provider.generate_json(
            prompt="A bounded test prompt",
            response_schema=InvestigationReport,
        )

    assert error.value.code == "provider_error"
    assert provider.model_name == "test-model"
    assert seen == {
        "api_key": "test-key",
        "timeout": 7000,
        "temperature": None,
        "closed": True,
    }


def test_gemini_provider_generates_with_sanitized_structured_schema(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = Settings(
        postgres_db="test",
        postgres_user="test",
        postgres_password="test",
        gemini_api_key=SecretStr("test-key"),
        investigation_model="test-model",
    )
    seen: dict[str, Any] = {}

    class FakeModels:
        def generate_content(self, **kwargs: Any) -> Any:
            seen["model"] = kwargs["model"]
            seen["contents"] = kwargs["contents"]
            seen["config"] = kwargs["config"]
            return type("Response", (), {"text": '{"summary": "ok"}'})()

    class FakeClient:
        models = FakeModels()

        def __init__(self, *, api_key: str, http_options: Any) -> None:
            seen["client_created"] = api_key == "test-key"
            seen["timeout"] = http_options.timeout

        def close(self) -> None:
            seen["closed"] = True

    monkeypatch.setattr(gemini_investigation.genai, "Client", FakeClient)
    provider = GeminiInvestigationProvider(settings)

    result = provider.generate_json(
        prompt="A synthetic test prompt",
        response_schema=InvestigationReport,
    )

    assert result == '{"summary": "ok"}'
    assert seen["model"] == "test-model"
    assert seen["contents"] == "A synthetic test prompt"
    assert seen["client_created"] is True
    assert seen["timeout"] == 30000
    assert seen["closed"] is True
    config = seen["config"]
    assert config.response_mime_type == "application/json"
    assert config.response_schema is None
    schema = config.response_json_schema

    def assert_supported_schema_keywords(value: Any) -> None:
        if isinstance(value, dict):
            assert "additionalProperties" not in value
            assert "maxItems" not in value
            for child in value.values():
                assert_supported_schema_keywords(child)
        elif isinstance(value, list):
            for child in value:
                assert_supported_schema_keywords(child)

    assert_supported_schema_keywords(schema)
    assert schema["properties"]["summary"]["$ref"] == "#/$defs/MaterialClaim"
    assert "summary" in schema["required"]
    material_claim_required = schema["$defs"]["MaterialClaim"]["required"]
    assert "evidence_ids" in material_claim_required
    assert "record_ids" in material_claim_required


def test_gemini_provider_rejects_schema_pydantic_cannot_export(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class UnsupportedValue:
        pass

    class InvalidResponseSchema(BaseModel):
        model_config = ConfigDict(arbitrary_types_allowed=True)
        value: UnsupportedValue

    def unexpected_client(**_: Any) -> None:
        pytest.fail("Gemini client should not be created for an invalid schema")

    settings = Settings(
        postgres_db="test",
        postgres_user="test",
        postgres_password=SecretStr("test"),
        gemini_api_key=SecretStr("test-key"),
        investigation_model="test-model",
    )
    monkeypatch.setattr(gemini_investigation.genai, "Client", unexpected_client)

    with pytest.raises(PydanticInvalidForJsonSchema):
        GeminiInvestigationProvider(settings).generate_json(
            prompt="A synthetic test prompt",
            response_schema=InvalidResponseSchema,
        )


def test_gemini_provider_rejects_empty_response(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = Settings(
        postgres_db="test",
        postgres_user="test",
        postgres_password="test",
        gemini_api_key=SecretStr("test-key"),
        investigation_model="test-model",
    )

    class FakeModels:
        def generate_content(self, **_: Any) -> Any:
            return type("Response", (), {"text": ""})()

    class FakeClient:
        models = FakeModels()

        def __init__(self, **_: Any) -> None:
            pass

        def close(self) -> None:
            pass

    monkeypatch.setattr(gemini_investigation.genai, "Client", FakeClient)

    with pytest.raises(GeminiInvestigationError) as error:
        GeminiInvestigationProvider(settings).generate_json(
            prompt="A synthetic test prompt",
            response_schema=InvestigationReport,
        )

    assert error.value.code == "empty_provider_response"


def test_gemini_api_error_logs_provider_message_without_prompt_or_key(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    settings = Settings(
        postgres_db="test",
        postgres_user="test",
        postgres_password="test",
        gemini_api_key=SecretStr("test-key"),
        investigation_model="test-model",
    )

    class FakeModels:
        def generate_content(self, **_: Any) -> None:
            raise gemini_investigation.errors.ClientError(
                400,
                {
                    "error": {
                        "status": "INVALID_ARGUMENT",
                        "message": "private provider details",
                    }
                },
            )

    class FakeClient:
        models = FakeModels()

        def __init__(self, **_: Any) -> None:
            pass

        def close(self) -> None:
            pass

    monkeypatch.setattr(gemini_investigation.genai, "Client", FakeClient)
    provider = GeminiInvestigationProvider(settings)

    with caplog.at_level("WARNING"), pytest.raises(GeminiInvestigationError):
        provider.generate_json(
            prompt="private prompt",
            response_schema=InvestigationReport,
        )

    assert "http_status=400" in caplog.text
    assert "provider_status=INVALID_ARGUMENT" in caplog.text
    assert "private provider details" in caplog.text
    assert "private prompt" not in caplog.text
    assert "test-key" not in caplog.text


def test_missing_gemini_key_is_a_controlled_provider_failure(
    investigation_db: tuple[sessionmaker[Session], Settings],
) -> None:
    _, settings = investigation_db
    provider = GeminiInvestigationProvider(settings)
    with pytest.raises(GeminiInvestigationError) as error:
        provider.generate_json(
            prompt="No request should leave the process",
            response_schema=InvestigationReport,
        )
    assert error.value.code == "missing_api_key"


@pytest.mark.parametrize(
    ("status_code", "provider_status", "expected_category"),
    [
        (429, "RESOURCE_EXHAUSTED", "rate_limited"),
        (500, "INTERNAL", "provider_internal_error"),
        (502, "BAD_GATEWAY", "provider_bad_gateway"),
        (503, "UNAVAILABLE", "provider_unavailable"),
        (504, "DEADLINE_EXCEEDED", "provider_timeout"),
    ],
)
def test_gemini_provider_retries_transient_errors_and_succeeds(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    status_code: int,
    provider_status: str,
    expected_category: str,
) -> None:
    settings = Settings(
        postgres_db="test",
        postgres_user="test",
        postgres_password="test",
        gemini_api_key=SecretStr("super-secret-gemini-key"),
        investigation_model="gemini-3.5-flash-lite",
        investigation_timeout_seconds=15,
    )
    attempts = 0
    delays: list[float] = []

    class FakeModels:
        def generate_content(self, **_: Any) -> Any:
            nonlocal attempts
            attempts += 1
            if attempts < 3:
                raise gemini_investigation.errors.ServerError(
                    status_code,
                    {
                        "error": {
                            "status": provider_status,
                            "message": "temporary upstream error",
                        }
                    },
                )
            return type("Response", (), {"text": '{"summary": "ok"}'})()

    class FakeClient:
        models = FakeModels()

        def __init__(self, **_: Any) -> None:
            pass

        def close(self) -> None:
            pass

    monkeypatch.setattr(gemini_investigation.genai, "Client", FakeClient)
    provider = GeminiInvestigationProvider(
        settings,
        base_backoff_seconds=0.5,
        max_backoff_seconds=4.0,
        sleep_fn=delays.append,
        jitter_fn=lambda _low, _high: 0.75,
    )

    with caplog.at_level("INFO"):
        result = provider.generate_json(
            prompt="SENSITIVE PROMPT DATA 15219.03",
            response_schema=InvestigationReport,
        )

    assert result == '{"summary": "ok"}'
    assert attempts == 3
    assert delays == [0.375, 0.75]
    assert "attempt=1/3" in caplog.text
    assert "attempt=2/3" in caplog.text
    assert "attempt=3/3" in caplog.text
    assert "latency_ms=" in caplog.text
    assert f"provider_status={provider_status}" in caplog.text
    assert f"error_category={expected_category}" in caplog.text
    assert "provider_status=OK" in caplog.text
    assert "super-secret-gemini-key" not in caplog.text
    assert "SENSITIVE PROMPT DATA" not in caplog.text


@pytest.mark.parametrize(
    ("status_code", "provider_status", "expected_category"),
    [
        (401, "UNAUTHENTICATED", "authentication_error"),
        (403, "PERMISSION_DENIED", "authentication_error"),
        (400, "INVALID_ARGUMENT", "invalid_request"),
    ],
)
def test_gemini_provider_does_not_retry_permanent_errors(
    monkeypatch: pytest.MonkeyPatch,
    status_code: int,
    provider_status: str,
    expected_category: str,
) -> None:
    settings = Settings(
        postgres_db="test",
        postgres_user="test",
        postgres_password="test",
        gemini_api_key=SecretStr("bad-key"),
        investigation_model="gemini-3.5-flash-lite",
    )
    attempts = 0
    delays: list[float] = []

    class FakeModels:
        def generate_content(self, **_: Any) -> None:
            nonlocal attempts
            attempts += 1
            raise gemini_investigation.errors.ClientError(
                status_code,
                {"error": {"status": provider_status, "message": "rejected"}},
            )

    class FakeClient:
        models = FakeModels()

        def __init__(self, **_: Any) -> None:
            pass

        def close(self) -> None:
            pass

    monkeypatch.setattr(gemini_investigation.genai, "Client", FakeClient)
    provider = GeminiInvestigationProvider(settings, sleep_fn=delays.append)

    with pytest.raises(GeminiInvestigationError) as error:
        provider.generate_json(
            prompt="A synthetic test prompt",
            response_schema=InvestigationReport,
        )

    assert attempts == 1
    assert delays == []
    assert error.value.code == "provider_error"
    assert error.value.retryable is False
    assert error.value.http_status == status_code
    assert error.value.provider_status == provider_status
    assert error.value.error_category == expected_category
    assert error.value.attempts == 1


def test_gemini_provider_exhausts_retries_and_allows_retry_of_existing_investigation(
    investigation_db: tuple[sessionmaker[Session], Settings],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    factory, base_settings = investigation_db
    settings = base_settings.model_copy(
        update={
            "gemini_api_key": SecretStr("secret-api-key"),
            "investigation_model": "gemini-3.5-flash-lite",
        }
    )
    ids = _seed_finding(factory)
    delays: list[float] = []
    call_count = 0

    class FakeModels:
        def generate_content(self, **_: Any) -> Any:
            nonlocal call_count
            call_count += 1
            if call_count <= 3:
                raise gemini_investigation.errors.ServerError(
                    503,
                    {
                        "error": {
                            "status": "UNAVAILABLE",
                            "message": "model overloaded",
                        }
                    },
                )
            if call_count == 4:
                return type(
                    "Response",
                    (),
                    {"text": json.dumps(_plan(ids["finding_id"]))},
                )()
            return type(
                "Response", (), {"text": json.dumps(_report(ids))}
            )()

    class FakeClient:
        models = FakeModels()

        def __init__(self, **_: Any) -> None:
            pass

        def close(self) -> None:
            pass

    monkeypatch.setattr(gemini_investigation.genai, "Client", FakeClient)
    provider = GeminiInvestigationProvider(
        settings,
        base_backoff_seconds=0.25,
        max_backoff_seconds=2.0,
        sleep_fn=delays.append,
        jitter_fn=lambda _low, _high: 1.0,
    )
    app.dependency_overrides[get_investigation_provider] = lambda: provider
    app.dependency_overrides[get_settings] = lambda: settings

    import asyncio

    async def exercise() -> tuple[dict[str, Any], dict[str, Any], dict[str, Any], dict[str, Any]]:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            created = await client.post(
                "/api/v1/investigations",
                json={
                    "user_question": "Why did invoice 50 fail?",
                    "finding_ids": [str(ids["finding_id"])],
                },
            )
            assert created.status_code == 201
            created_body = created.json()

            retried = await client.post(
                f"/api/v1/investigations/{created_body['id']}/retry"
            )
            assert retried.status_code == 200
            retried_body = retried.json()

            report_resp = await client.get(
                f"/api/v1/investigations/{created_body['id']}/report"
            )
            assert report_resp.status_code == 200

            conflict_resp = await client.post(
                f"/api/v1/investigations/{created_body['id']}/retry"
            )
            assert conflict_resp.status_code == 409
            return created_body, retried_body, report_resp.json(), conflict_resp.json()

    created_body, retried_body, _report_body, _conflict = asyncio.run(exercise())

    assert call_count == 5
    assert delays == [0.25, 0.5]
    assert created_body["status"] == "failed"
    assert created_body["error_summary"] == {
        "code": "provider_error",
        "error_type": "GeminiInvestigationError",
        "failure_status": "retryable_provider_failure",
        "retryable": True,
        "error_category": "provider_unavailable",
        "provider_status": "UNAVAILABLE",
        "http_status": 503,
        "attempts": 3,
    }

    assert retried_body["id"] == created_body["id"]
    assert retried_body["status"] == "completed_with_evidence"
    assert retried_body["error_summary"] is None
    assert retried_body["execution_metadata"]["retry_count"] == 1
    assert retried_body["related_finding_ids"] == [str(ids["finding_id"])]

    with factory() as db:
        inv_count = db.scalar(select(func.count()).select_from(Investigation))
        link_count = db.scalar(select(func.count()).select_from(InvestigationFinding))
        finding_count = db.scalar(select(func.count()).select_from(Finding))
        report_count = db.scalar(
            select(func.count()).select_from(InvestigationReportVersion)
        )
        assert inv_count == 1
        assert link_count == 1
        assert finding_count == 1
        assert report_count == 1
