import re
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, selectinload
from pydantic import ValidationError

from app.models import (
    AnomalyDetectionRun,
    BankTransaction,
    CandidateReviewEvent,
    Document,
    DocumentExtraction,
    Finding,
    FindingEvidence,
    Investigation,
    InvestigationReportVersion,
    Invoice,
    PaymentAllocation,
    ReconciliationCandidate,
    ReconciliationRun,
    Vendor,
)
from app.schemas.investigation import (
    COMPLETED_INVESTIGATION_STATUSES,
    InvestigationEvidenceCitation,
    InvestigationFindingAnalysis,
    InvestigationFindingOverview,
    InvestigationReport,
    InvestigationReportDocument,
    MaterialClaim,
    ReportRecordReference,
)
from app.services.anomaly_detection import AnomalyDetectionPersistenceError
from app.services.audit import list_finding_evidence


class InvestigationReportNotFoundError(Exception):
    pass


class InvestigationReportNotReadyError(Exception):
    pass


class InvestigationReportPersistenceError(Exception):
    pass


_RECORD_MODELS = (
    AnomalyDetectionRun,
    BankTransaction,
    CandidateReviewEvent,
    Document,
    DocumentExtraction,
    Finding,
    FindingEvidence,
    Investigation,
    Invoice,
    PaymentAllocation,
    ReconciliationCandidate,
    ReconciliationRun,
    Vendor,
)


def _existing_record_ids(db: Session, candidate_ids: set[UUID]) -> set[UUID]:
    existing: set[UUID] = set()
    if not candidate_ids:
        return existing
    for model in _RECORD_MODELS:
        existing.update(
            db.scalars(select(model.id).where(model.id.in_(candidate_ids))).all()
        )
    return existing


def _supported_claims(
    claims: list[MaterialClaim],
    *,
    evidence_ids: set[UUID],
    record_ids: set[UUID],
) -> tuple[list[MaterialClaim], int]:
    supported: list[MaterialClaim] = []
    omitted = 0
    for claim in claims:
        if (
            set(claim.evidence_ids).issubset(evidence_ids)
            and set(claim.record_ids).issubset(record_ids)
        ):
            supported.append(claim)
        else:
            omitted += 1
    return supported, omitted


def _parse_amount(value: object) -> Decimal | None:
    if not isinstance(value, str):
        return None
    try:
        return Decimal(value)
    except InvalidOperation:
        return None


def _finding_amounts(
    finding: Finding,
) -> tuple[Decimal | None, Decimal | None, Decimal | None, str | None, list[str]]:
    summary = finding.evidence_summary
    amount_keys = {
        "duplicate_payment": ("expected_amount", "observed_amount"),
        "amount_mismatch": (
            "expected_invoice_amount",
            "observed_transaction_amount",
        ),
        "unmatched_payment": (None, "transaction_amount"),
        "unusual_payment": ("historical_median", "observed_amount"),
        "overpayment": ("invoice_amount", "allocated_amount"),
        "refund_or_reversal_review": (None, "amount"),
        "duplicate_invoice": (None, None),
    }
    expected_key, observed_key = amount_keys.get(finding.finding_type, (None, None))
    expected_raw = summary.get(expected_key) if expected_key else None
    observed_raw = summary.get(observed_key) if observed_key else None
    expected = _parse_amount(expected_raw)
    observed = _parse_amount(observed_raw)
    currency = summary.get("currency")
    currency = currency if isinstance(currency, str) else None
    limitations = []
    if expected_raw is not None and expected is None:
        limitations.append("The stored expected amount could not be parsed.")
    if observed_raw is not None and observed is None:
        limitations.append("The stored observed amount could not be parsed.")
    difference = (
        observed - expected
        if observed is not None and expected is not None and currency is not None
        else None
    )
    return expected, observed, difference, currency, limitations


def _record_references(
    db: Session,
    findings: list[Finding],
    evidence_by_finding: dict[UUID, list[FindingEvidence]],
) -> dict[UUID, ReportRecordReference]:
    vendor_ids: set[UUID] = set()
    invoice_ids: set[UUID] = set()
    transaction_ids: set[UUID] = set()
    for finding in findings:
        if finding.vendor_id:
            vendor_ids.add(finding.vendor_id)
        if finding.invoice_id:
            invoice_ids.add(finding.invoice_id)
        if finding.bank_transaction_id:
            transaction_ids.add(finding.bank_transaction_id)
        for evidence in evidence_by_finding.get(finding.id, []):
            if evidence.source_type == "vendor":
                vendor_ids.add(evidence.source_entity_id)
            elif evidence.source_type == "invoice":
                invoice_ids.add(evidence.source_entity_id)
            elif evidence.source_type == "bank_transaction":
                transaction_ids.add(evidence.source_entity_id)

    references: dict[UUID, ReportRecordReference] = {}
    if vendor_ids:
        vendors = db.scalars(select(Vendor).where(Vendor.id.in_(vendor_ids))).all()
        references.update(
            {
                vendor.id: ReportRecordReference(
                    record_type="vendor",
                    record_id=vendor.id,
                    label=vendor.display_name,
                )
                for vendor in vendors
            }
        )
    if invoice_ids:
        invoices = db.scalars(
            select(Invoice)
            .where(Invoice.id.in_(invoice_ids))
            .options(selectinload(Invoice.vendor))
        ).all()
        references.update(
            {
                invoice.id: ReportRecordReference(
                    record_type="invoice",
                    record_id=invoice.id,
                    label=f"Invoice {invoice.invoice_number}",
                    amount=invoice.total_amount,
                    currency=invoice.currency,
                )
                for invoice in invoices
            }
        )
    if transaction_ids:
        transactions = db.scalars(
            select(BankTransaction).where(
                BankTransaction.id.in_(transaction_ids)
            )
        ).all()
        references.update(
            {
                transaction.id: ReportRecordReference(
                    record_type="bank_transaction",
                    record_id=transaction.id,
                    label=(
                        f"{transaction.direction.title()} transaction "
                        f"{transaction.reference_number or transaction.id}"
                    ),
                    amount=transaction.amount,
                    currency=transaction.currency,
                    transaction_date=transaction.transaction_date,
                    direction=transaction.direction,
                    source_row_number=transaction.source_row_number,
                )
                for transaction in transactions
            }
        )
    return references


def _evidence_citation(evidence: FindingEvidence) -> InvestigationEvidenceCitation:
    return InvestigationEvidenceCitation(
        evidence_id=evidence.id,
        finding_id=evidence.finding_id,
        evidence_type=evidence.evidence_type,
        source_entity_type=evidence.source_entity_type,
        source_entity_id=evidence.source_entity_id,
        source_document_id=evidence.source_document_id,
        source_extraction_id=evidence.source_extraction_id,
        source_page_number=evidence.page_number,
        source_row_number=evidence.source_row_number,
        description=evidence.description,
        source_field=evidence.source_field,
        expected_value=evidence.expected_value,
        observed_value=evidence.observed_value,
        quoted_text=evidence.quoted_text[:1000] if evidence.quoted_text else None,
    )


def _finding_analysis(
    finding: Finding,
    evidence: list[FindingEvidence],
    records: dict[UUID, ReportRecordReference],
    *,
    include_no_evidence_explanation: bool,
) -> InvestigationFindingAnalysis:
    expected, observed, difference, currency, _ = _finding_amounts(finding)
    record_ids = {finding.id}
    for record_id in (finding.vendor_id, finding.invoice_id, finding.bank_transaction_id):
        if record_id is not None:
            record_ids.add(record_id)
    for item in evidence:
        record_ids.add(item.source_entity_id)
        if item.source_document_id:
            record_ids.add(item.source_document_id)
        if item.source_extraction_id:
            record_ids.add(item.source_extraction_id)
    linked_currencies = {
        records[item].currency
        for item in record_ids
        if item in records and records[item].currency is not None
    }
    if currency is None and len(linked_currencies) == 1:
        currency = next(iter(linked_currencies))
        if expected is not None and observed is not None:
            difference = observed - expected
    related = [records[item] for item in sorted(record_ids) if item in records]
    explanation = finding.description
    if include_no_evidence_explanation and not evidence:
        explanation = (
            "No supporting evidence is attached; the recorded discrepancy "
            "could not be independently verified."
        )

    return InvestigationFindingAnalysis(
        finding_id=finding.id,
        title=finding.title,
        finding_type=finding.finding_type,
        severity=finding.severity,
        review_status=finding.status,
        rule_id=finding.rule_id,
        rule_version=finding.rule_version,
        review_explanation=explanation,
        related_records=related,
        expected_amount=expected,
        observed_amount=observed,
        difference_amount=difference,
        currency=currency,
        evidence_ids=[item.id for item in evidence],
        record_ids=sorted(record_ids),
        verification_status="evidence_cited" if evidence else "evidence_unavailable",
    )


def _md_escape(value: str) -> str:
    normalized = value.replace("\r\n", "\n").replace("\r", "\n").replace("\n", " ")
    return re.sub(r"([\\`*_{}\[\]<>#+.!|()~-])", r"\\\1", normalized)


def _claim_markdown(claim: MaterialClaim) -> str:
    citations = [
        *(f"evidence:{item}" for item in claim.evidence_ids),
        *(f"record:{item}" for item in claim.record_ids),
    ]
    refs = " ".join(f"`[{_md_escape(item)}]`" for item in citations)
    return f"{_md_escape(claim.statement)} {refs}".rstrip()


def render_investigation_report_markdown(
    report: InvestigationReportDocument,
) -> str:
    lines = [
        f"# {_md_escape(report.title)}",
        "",
        f"- **Investigation ID:** `{report.investigation_id}`",
        f"- **Report version:** {report.version}",
        f"- **Generated:** {report.generated_at.isoformat()}",
        "",
        "## Investigation objective",
        "",
        _md_escape(report.investigation_objective),
        "",
        "## Executive summary",
        "",
        _claim_markdown(report.executive_summary),
        "",
        "## Verified observations",
        "",
    ]
    if report.verified_observations:
        lines.extend(
            f"- {_claim_markdown(claim)}"
            for claim in report.verified_observations
        )
    else:
        lines.append("No verified observations were recorded.")
    lines.extend(["## Findings overview", ""])
    if report.findings_overview:
        for finding in report.findings_overview:
            lines.append(
                f"- {_md_escape(finding.title)} — {finding.finding_type}, "
                f"{finding.severity} severity, status {finding.review_status}; "
                f"`[record:{finding.finding_id}]`"
            )
    else:
        lines.append("No findings were linked to this investigation.")

    lines.extend(["", "## Detailed finding analysis", ""])
    if not report.detailed_finding_analysis:
        lines.append("No detailed finding analysis is available.")
    for finding in report.detailed_finding_analysis:
        lines.extend(
            [
                f"### {_md_escape(finding.title)}",
                "",
                f"- **Finding:** `{finding.finding_id}` ({finding.finding_type})",
                f"- **Severity / review status:** {finding.severity} / "
                f"{finding.review_status}",
                f"- **Rule:** `{_md_escape(finding.rule_id)}` "
                f"(version {_md_escape(finding.rule_version)})",
                f"- **Why review is needed:** "
                f"{_md_escape(finding.review_explanation)} "
                f"`[record:{finding.finding_id}]`",
            ]
        )
        if finding.currency and (
            finding.expected_amount is not None
            or finding.observed_amount is not None
        ):
            amount_parts = []
            if finding.expected_amount is not None:
                amount_parts.append(
                    f"expected {finding.expected_amount} {finding.currency}"
                )
            if finding.observed_amount is not None:
                amount_parts.append(
                    f"observed {finding.observed_amount} {finding.currency}"
                )
            if finding.difference_amount is not None:
                amount_parts.append(
                    f"difference {finding.difference_amount} {finding.currency}"
                )
            amount_refs = [
                *(f"evidence:{item}" for item in finding.evidence_ids),
                *(f"record:{item}" for item in finding.record_ids),
            ]
            refs = " ".join(f"`[{_md_escape(item)}]`" for item in amount_refs)
            lines.append(f"- **Amounts:** {'; '.join(amount_parts)} {refs}".rstrip())
        for record in finding.related_records:
            lines.append(
                f"- **Related {record.record_type}:** {_md_escape(record.label)} "
                f"`[record:{record.record_id}]`"
            )
        if finding.evidence_ids:
            lines.append("- **Evidence:**")
            for citation in report.evidence_references:
                if citation.finding_id != finding.finding_id:
                    continue
                location = []
                if citation.source_page_number is not None:
                    location.append(f"page {citation.source_page_number}")
                if citation.source_row_number is not None:
                    location.append(f"row {citation.source_row_number}")
                location_text = f" ({', '.join(location)})" if location else ""
                lines.append(
                    f"  - {_md_escape(citation.description)} "
                    f"`[evidence:{citation.evidence_id}]` "
                    f"`[record:{citation.source_entity_id}]`{location_text}"
                )
        else:
            lines.append(
                "- **Evidence:** No evidence attached; the discrepancy could not "
                f"be independently verified. `[record:{finding.finding_id}]`"
            )

    lines.extend(["", "## Evidence references", ""])
    if report.evidence_references:
        for citation in report.evidence_references:
            location = []
            if citation.source_page_number is not None:
                location.append(f"page {citation.source_page_number}")
            if citation.source_row_number is not None:
                location.append(f"row {citation.source_row_number}")
            location_text = f" ({', '.join(location)})" if location else ""
            lines.append(
                f"- `{citation.evidence_id}` — {_md_escape(citation.description)}; "
                f"{citation.source_entity_type} `{citation.source_entity_id}`"
                f"{location_text}"
            )
    else:
        lines.append("No evidence records were attached to the reviewed findings.")

    lines.extend(["", "## Potential explanations", ""])
    if report.potential_explanations:
        lines.extend(
            f"- {_claim_markdown(claim)}"
            for claim in report.potential_explanations
        )
    else:
        lines.append("No evidence-backed possible explanations were recorded.")

    lines.extend(["", "## Unverified hypotheses", ""])
    if report.unverified_hypotheses:
        lines.extend(
            f"- {_claim_markdown(claim)}"
            for claim in report.unverified_hypotheses
        )
    else:
        lines.append("No unverified hypotheses were recorded.")

    lines.extend(["", "## Unresolved questions", ""])
    lines.extend(
        f"- {_md_escape(question)}" for question in report.unresolved_questions
    ) if report.unresolved_questions else lines.append("None recorded.")

    lines.extend(["", "## Recommended human review actions", ""])
    lines.extend(
        f"- {_md_escape(action)}"
        for action in report.recommended_human_review_actions
    ) if report.recommended_human_review_actions else lines.append("None recorded.")

    lines.extend(["", "## Limitations and disclaimers", ""])
    lines.extend(
        f"- {_md_escape(item)}"
        for item in report.limitations_and_disclaimers
    )
    return "\n".join(lines) + "\n"


def _build_report(
    db: Session,
    investigation: Investigation,
    generated_at: datetime,
) -> InvestigationReportDocument:
    try:
        source_report = InvestigationReport.model_validate(
            investigation.final_report
        )
    except ValidationError as exc:
        raise InvestigationReportNotReadyError(
            "Investigation has no valid structured result"
        ) from exc

    finding_ids = [item.finding_id for item in investigation.finding_links]
    if {item.finding_id for item in source_report.findings_reviewed} != set(finding_ids):
        raise InvestigationReportNotReadyError(
            "Investigation finding links do not match its stored result"
        )
    findings = list(
        db.scalars(
            select(Finding)
            .where(Finding.id.in_(finding_ids))
            .order_by(Finding.id)
        ).all()
    ) if finding_ids else []
    findings_by_id = {item.id: item for item in findings}
    if set(findings_by_id) != set(finding_ids):
        raise InvestigationReportNotReadyError(
            "One or more investigation findings are unavailable"
        )

    evidence_by_finding: dict[UUID, list[FindingEvidence]] = {}
    evidence_totals: dict[UUID, int] = {}
    for finding_id in finding_ids:
        result = list_finding_evidence(
            db, finding_id=finding_id, limit=500, offset=0
        )
        if result is None:
            raise InvestigationReportNotReadyError(
                "One or more investigation findings are unavailable"
            )
        evidence_by_finding[finding_id] = result[0]
        evidence_totals[finding_id] = result[1]
    evidence_rows = [
        item
        for finding_id in finding_ids
        for item in evidence_by_finding[finding_id]
    ]
    evidence_ids = {item.id for item in evidence_rows}
    cited_record_ids = {
        item
        for claim in (
            source_report.summary,
            *source_report.observations,
            *source_report.possible_explanations,
            *source_report.unverified_hypotheses,
        )
        for item in claim.record_ids
    }
    cited_record_ids.update(
        item
        for finding in findings
        for item in (
            finding.id,
            finding.vendor_id,
            finding.invoice_id,
            finding.bank_transaction_id,
        )
        if item is not None
    )
    cited_record_ids.update(item.source_entity_id for item in evidence_rows)
    cited_record_ids.update(
        item
        for evidence in evidence_rows
        for item in (evidence.source_document_id, evidence.source_extraction_id)
        if item is not None
    )
    cited_record_ids.add(investigation.id)
    valid_record_ids = _existing_record_ids(db, cited_record_ids)
    record_refs = _record_references(db, findings, evidence_by_finding)

    executive_summary, summary_omitted = _supported_claims(
        [source_report.summary],
        evidence_ids=evidence_ids,
        record_ids=valid_record_ids,
    )
    limitations = []
    if source_report.limitations:
        limitations.append(
            "Narrative synthesis limitations were not copied because they do "
            "not carry independently validated source citations."
        )
    if summary_omitted:
        limitations.append(
            "The original executive summary cited unavailable source records; "
            "a scope-only summary is shown instead."
        )
        summary = MaterialClaim(
            statement=(
                f"The completed investigation reviewed {len(findings)} "
                "stored finding(s). See the detailed analysis and evidence "
                "availability below."
            ),
            record_ids=[item.id for item in findings] or [investigation.id],
        )
    else:
        summary = executive_summary[0]

    potential_explanations, omitted_explanations = _supported_claims(
        source_report.possible_explanations,
        evidence_ids=evidence_ids,
        record_ids=valid_record_ids,
    )
    verified_observations, omitted_observations = _supported_claims(
        source_report.observations,
        evidence_ids=evidence_ids,
        record_ids=valid_record_ids,
    )
    unverified_hypotheses, omitted_hypotheses = _supported_claims(
        source_report.unverified_hypotheses,
        evidence_ids=evidence_ids,
        record_ids=valid_record_ids,
    )
    if omitted_explanations + omitted_hypotheses + omitted_observations:
        limitations.append(
            "One or more synthesis claims referencing unavailable evidence or "
            "records were omitted."
        )

    citations = [_evidence_citation(item) for item in evidence_rows]
    detailed = []
    for finding in findings:
        finding_evidence = evidence_by_finding[finding.id]
        analysis = _finding_analysis(
            finding,
            finding_evidence,
            record_refs,
            include_no_evidence_explanation=True,
        )
        detailed.append(analysis)
        _, _, _, _, amount_limitations = _finding_amounts(finding)
        limitations.extend(amount_limitations)
        finding_limitations = finding.evidence_summary.get("limitations", [])
        if isinstance(finding_limitations, list):
            limitations.extend(
                item for item in finding_limitations if isinstance(item, str)
            )
        if not finding_evidence:
            limitations.append(
                f"Finding {finding.id} has no attached evidence; its basis "
                "could not be independently verified."
            )
        elif evidence_totals[finding.id] > len(finding_evidence):
            limitations.append(
                f"Evidence for finding {finding.id} was limited to the first "
                f"{len(finding_evidence)} records."
            )

    overview = [
        InvestigationFindingOverview(
            finding_id=finding.id,
            title=finding.title,
            finding_type=finding.finding_type,
            severity=finding.severity,
            review_status=finding.status,
        )
        for finding in findings
    ]
    unique_limitations = list(dict.fromkeys(limitations))
    unique_limitations.append(
        "This report summarizes potential discrepancies and does not determine "
        "fraud, intent, or liability."
    )
    unique_limitations.append(
        "This report covers only the findings and evidence linked to this "
        "investigation; it is not a complete audit of all financial activity."
    )
    return InvestigationReportDocument(
        title="Financial Investigation Report",
        investigation_id=investigation.id,
        version=1,
        generated_at=generated_at,
        investigation_objective=investigation.user_question,
        executive_summary=summary,
        verified_observations=verified_observations,
        findings_overview=overview,
        detailed_finding_analysis=detailed,
        evidence_references=citations,
        potential_explanations=potential_explanations,
        unverified_hypotheses=unverified_hypotheses,
        unresolved_questions=source_report.unresolved_questions,
        recommended_human_review_actions=(
            source_report.recommended_human_review_actions
        ),
        limitations_and_disclaimers=unique_limitations,
    )


def get_or_create_investigation_report(
    db: Session, investigation_id: UUID
) -> InvestigationReportVersion:
    try:
        investigation = db.scalar(
            select(Investigation)
            .where(Investigation.id == investigation_id)
            .options(selectinload(Investigation.finding_links))
            .with_for_update()
        )
        if investigation is None:
            raise InvestigationReportNotFoundError
        if (
            investigation.status not in COMPLETED_INVESTIGATION_STATUSES
            or investigation.final_report is None
            or investigation.completed_at is None
        ):
            raise InvestigationReportNotReadyError

        existing = db.scalar(
            select(InvestigationReportVersion)
            .where(
                InvestigationReportVersion.investigation_id == investigation_id
            )
            .order_by(InvestigationReportVersion.version.desc())
        )
        if existing is not None:
            try:
                InvestigationReportDocument.model_validate(
                    existing.structured_report
                )
            except ValidationError as exc:
                raise InvestigationReportPersistenceError from exc
            return existing

        generated_at = datetime.now(UTC)
        try:
            report = _build_report(db, investigation, generated_at)
        except ValidationError as exc:
            raise InvestigationReportPersistenceError from exc
        version = InvestigationReportVersion(
            investigation_id=investigation_id,
            version=report.version,
            generated_at=generated_at,
            structured_report=report.model_dump(mode="json"),
            markdown=render_investigation_report_markdown(report),
        )
        db.add(version)
        db.commit()
        return version
    except (InvestigationReportNotFoundError, InvestigationReportNotReadyError):
        db.rollback()
        raise
    except AnomalyDetectionPersistenceError as exc:
        db.rollback()
        raise InvestigationReportPersistenceError from exc
    except SQLAlchemyError as exc:
        db.rollback()
        raise InvestigationReportPersistenceError from exc
