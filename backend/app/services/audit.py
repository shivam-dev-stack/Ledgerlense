from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, selectinload

from app.models import (
    AnomalyDetectionRun,
    CandidateReviewEvent,
    Finding,
    FindingEvidence,
    FindingStatusEvent,
    Investigation,
    InvestigationReportVersion,
    ReconciliationCandidate,
    ReconciliationRun,
)
from app.schemas.anomaly import AuditEventRead
from app.schemas.investigation import COMPLETED_INVESTIGATION_STATUSES
from app.services.anomaly_detection import AnomalyDetectionPersistenceError


def list_finding_evidence(
    db: Session, *, finding_id: UUID, limit: int, offset: int
) -> tuple[list[FindingEvidence], int] | None:
    try:
        if db.scalar(select(Finding.id).where(Finding.id == finding_id)) is None:
            return None
        total = db.scalar(
            select(func.count())
            .select_from(FindingEvidence)
            .where(FindingEvidence.finding_id == finding_id)
        ) or 0
        items = list(
            db.scalars(
                select(FindingEvidence)
                .where(FindingEvidence.finding_id == finding_id)
                .order_by(FindingEvidence.created_at, FindingEvidence.id)
                .limit(limit)
                .offset(offset)
            ).all()
        )
        return items, total
    except SQLAlchemyError as exc:
        db.rollback()
        raise AnomalyDetectionPersistenceError from exc


def _event(
    *,
    event_id: UUID,
    event_type: str,
    entity_type: str,
    entity_id: UUID,
    occurred_at: datetime,
    related_entity_ids: dict[str, UUID],
    before: dict[str, Any] | None = None,
    after: dict[str, Any] | None = None,
    actor: str | None = None,
    reason: str | None = None,
) -> AuditEventRead:
    return AuditEventRead(
        id=event_id,
        event_type=event_type,
        entity_type=entity_type,
        entity_id=entity_id,
        related_entity_ids=related_entity_ids,
        occurred_at=occurred_at,
        before=before or {},
        after=after or {},
        actor=actor,
        reason=reason,
    )


def list_audit_events(
    db: Session,
    *,
    limit: int,
    offset: int,
    event_type: str | None = None,
    entity_id: UUID | None = None,
) -> tuple[list[AuditEventRead], int]:
    try:
        events: list[AuditEventRead] = []
        findings = list(db.scalars(select(Finding)).all())
        finding_ids = {finding.id for finding in findings}
        for finding in findings:
            events.append(
                _event(
                    event_id=finding.id,
                    event_type="finding.created",
                    entity_type="finding",
                    entity_id=finding.id,
                    occurred_at=finding.created_at,
                    related_entity_ids={
                        key: value
                        for key, value in {
                            "vendor_id": finding.vendor_id,
                            "invoice_id": finding.invoice_id,
                            "bank_transaction_id": finding.bank_transaction_id,
                            "reconciliation_run_id": finding.reconciliation_run_id,
                            "detection_run_id": finding.detection_run_id,
                        }.items()
                        if value is not None
                    },
                    after={
                        "finding_type": finding.finding_type,
                        "severity": finding.severity,
                        "status": "open",
                        "rule_id": finding.rule_id,
                        "rule_version": finding.rule_version,
                    },
                )
            )

        for status_event in db.scalars(
            select(FindingStatusEvent).where(
                FindingStatusEvent.finding_id.in_(finding_ids)
            )
        ).all() if finding_ids else []:
            events.append(
                _event(
                    event_id=status_event.id,
                    event_type="finding.status_changed",
                    entity_type="finding",
                    entity_id=status_event.finding_id,
                    occurred_at=status_event.changed_at,
                    related_entity_ids={"finding_id": status_event.finding_id},
                    before={"status": status_event.from_status},
                    after={"status": status_event.to_status},
                    actor=status_event.reviewer,
                    reason=status_event.note,
                )
            )

        for evidence in db.scalars(
            select(FindingEvidence).where(
                FindingEvidence.finding_id.in_(finding_ids)
            )
        ).all() if finding_ids else []:
            source_id = evidence.source_entity_id
            related = {
                "finding_id": evidence.finding_id,
                f"{evidence.source_entity_type}_id": source_id,
            }
            if evidence.source_document_id is not None:
                related["source_document_id"] = evidence.source_document_id
            if evidence.source_extraction_id is not None:
                related["source_extraction_id"] = evidence.source_extraction_id
            events.append(
                _event(
                    event_id=evidence.id,
                    event_type="finding.evidence_attached",
                    entity_type="finding",
                    entity_id=evidence.finding_id,
                    occurred_at=evidence.created_at,
                    related_entity_ids=related,
                    after={
                        "evidence_type": evidence.evidence_type,
                        "source_entity_type": evidence.source_entity_type,
                        "source_entity_id": source_id,
                        "source_field": evidence.source_field,
                        "page_number": evidence.page_number,
                        "source_row_number": evidence.source_row_number,
                        "source_document_hash": evidence.source_document_hash,
                        "source_extraction_version": evidence.source_extraction_version,
                    },
                )
            )

        candidate_events = db.scalars(
            select(CandidateReviewEvent)
            .order_by(CandidateReviewEvent.created_at, CandidateReviewEvent.id)
        ).all()
        candidate_ids = {review.candidate_id for review in candidate_events}
        candidates_by_id = {
            candidate.id: candidate
            for candidate in db.scalars(
                select(ReconciliationCandidate).where(
                    ReconciliationCandidate.id.in_(candidate_ids)
                )
            ).all()
        } if candidate_ids else {}
        for review in candidate_events:
            candidate = candidates_by_id.get(review.candidate_id)
            if candidate is None:
                continue
            related = {
                "candidate_id": candidate.id,
                "bank_transaction_id": candidate.bank_transaction_id,
                "reconciliation_run_id": candidate.reconciliation_run_id,
            }
            if candidate.invoice_id is not None:
                related["invoice_id"] = candidate.invoice_id
            if review.allocation_id is not None:
                related["allocation_id"] = review.allocation_id
            events.append(
                _event(
                    event_id=review.id,
                    event_type="candidate.reviewed",
                    entity_type="reconciliation_candidate",
                    entity_id=candidate.id,
                    occurred_at=review.created_at,
                    related_entity_ids=related,
                    before={"status": "pending"},
                    after={
                        "action": review.action,
                        "status": {
                            "approved": "allocated",
                            "rejected": "rejected",
                            "left_unmatched": "left_unmatched",
                        }[review.action],
                        "allocation_id": review.allocation_id,
                    },
                    actor=review.reviewer,
                    reason=review.notes,
                )
            )

        for run in db.scalars(select(ReconciliationRun)).all():
            if run.status not in {"completed", "failed"} or run.completed_at is None:
                continue
            events.append(
                _event(
                    event_id=run.id,
                    event_type=f"reconciliation_run.{run.status}",
                    entity_type="reconciliation_run",
                    entity_id=run.id,
                    occurred_at=run.completed_at,
                    related_entity_ids={"reconciliation_run_id": run.id},
                    before={"status": "running"},
                    after={
                        "status": run.status,
                        "algorithm_version": run.algorithm_version,
                        "summary": run.summary,
                        "error_type": (
                            run.error_details.get("error_type")
                            if run.error_details
                            else None
                        ),
                    },
                )
            )

        for run in db.scalars(select(AnomalyDetectionRun)).all():
            if run.status not in {"completed", "failed"} or run.completed_at is None:
                continue
            events.append(
                _event(
                    event_id=run.id,
                    event_type=f"detection_run.{run.status}",
                    entity_type="anomaly_detection_run",
                    entity_id=run.id,
                    occurred_at=run.completed_at,
                    related_entity_ids={"anomaly_detection_run_id": run.id},
                    before={"status": "running"},
                    after={
                        "status": run.status,
                        "rule_set_version": run.rule_set_version,
                        "summary": run.summary,
                        "error_type": (
                            run.error_details.get("error_type")
                            if run.error_details
                            else None
                        ),
                    },
                )
            )

        for investigation in db.scalars(
            select(Investigation).options(
                selectinload(Investigation.finding_links)
            )
        ).all():
            finding_ids = investigation.related_finding_ids
            related_ids = {"investigation_id": investigation.id}
            if finding_ids:
                related_ids["finding_id"] = finding_ids[0]
            events.append(
                _event(
                    event_id=investigation.id,
                    event_type="investigation.created",
                    entity_type="investigation",
                    entity_id=investigation.id,
                    occurred_at=investigation.started_at,
                    related_entity_ids=related_ids,
                    after={
                        "status": "running",
                        "workflow_version": investigation.workflow_version,
                        "model_name": investigation.model_name,
                    },
                )
            )
            if investigation.completed_at is None:
                continue
            event_status = (
                "completed"
                if investigation.status in COMPLETED_INVESTIGATION_STATUSES
                else investigation.status
            )
            events.append(
                _event(
                    event_id=investigation.id,
                    event_type=f"investigation.{event_status}",
                    entity_type="investigation",
                    entity_id=investigation.id,
                    occurred_at=investigation.completed_at,
                    related_entity_ids=related_ids,
                    before={"status": "running"},
                    after={
                        "status": investigation.status,
                        "workflow_version": investigation.workflow_version,
                        "model_name": investigation.model_name,
                        "error_code": (
                            investigation.error_summary.get("code")
                            if investigation.error_summary
                            else None
                        ),
                        "error_type": (
                            investigation.error_summary.get("error_type")
                            if investigation.error_summary
                            else None
                        ),
                    },
                )
            )

        for report in db.scalars(
            select(InvestigationReportVersion).order_by(
                InvestigationReportVersion.generated_at,
                InvestigationReportVersion.id,
            )
        ).all():
            events.append(
                _event(
                    event_id=report.id,
                    event_type="investigation.report_generated",
                    entity_type="investigation",
                    entity_id=report.investigation_id,
                    occurred_at=report.generated_at,
                    related_entity_ids={
                        "investigation_id": report.investigation_id
                    },
                    after={
                        "report_version": report.version,
                        "generated_at": report.generated_at.isoformat(),
                    },
                )
            )

        if event_type is not None:
            events = [event for event in events if event.event_type == event_type]
        if entity_id is not None:
            events = [
                event
                for event in events
                if event.entity_id == entity_id
                or entity_id in event.related_entity_ids.values()
            ]
        events.sort(key=lambda event: (event.occurred_at, str(event.id)), reverse=True)
        total = len(events)
        return events[offset : offset + limit], total
    except SQLAlchemyError as exc:
        db.rollback()
        raise AnomalyDetectionPersistenceError from exc
