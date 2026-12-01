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
from pydantic import SecretStr, ValidationError
from sqlalchemy import create_engine, event, func, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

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
    Invoice,
    PaymentAllocation,
    Vendor,
)
from app.schemas.investigation import (
    InvestigationCreate,
    InvestigationPlan,
    InvestigationReport,
    InvestigationReportDocument,
)
from app.services.investigation_tools import ToolTargets
from app.services.investigations import (
    InvestigationNotFoundError,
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
            "statement": "The stored candidate is supported by linked invoice and transaction records.",
            "evidence_ids": [str(evidence_id)] if cite and evidence_id else [],
            "record_ids": [str(ids["invoice_id"])] if cite and evidence_id else [
                str(ids["finding_id"])
            ],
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

    assert investigation.status == "completed"
    assert investigation.related_finding_ids == [ids["finding_id"]]
    assert investigation.model_name == provider.model_name
    assert investigation.workflow_version == "langgraph-investigation-v1"
    assert investigation.final_report is not None
    assert investigation.final_report["observations"][0]["evidence_ids"] == [
        str(ids["evidence_id"])
    ]
    assert investigation.execution_metadata["tool_call_count"] == 4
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

    assert investigation.status == "completed"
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

    assert investigation.status == "completed"
    report_prompts = [
        prompt for prompt, schema in zip(provider.prompts, provider.schema_calls)
        if schema is InvestigationReport
    ]
    assert len(report_prompts) == 2
    assert "Validation feedback to correct" in report_prompts[1]
    assert investigation.final_report["observations"][0]["evidence_ids"] == [
        str(ids["evidence_id"])
    ]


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
        assert response.json()["status"] == "completed"
        assert response.json()["related_finding_ids"] == [str(ids["finding_id"])]

        list_response = await client.get(
            "/api/v1/investigations",
            params={"status": "completed", "limit": 1, "offset": 0},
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
        def generate_content(self, **_: Any) -> None:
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
    assert seen == {"api_key": "test-key", "timeout": 7000, "closed": True}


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
