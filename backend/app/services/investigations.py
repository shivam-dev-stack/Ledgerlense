import logging
from datetime import UTC, datetime
from uuid import UUID

from langgraph.errors import GraphRecursionError
from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, selectinload

from app.core.config import Settings
from app.models import Finding, Investigation, InvestigationFinding
from app.schemas.investigation import InvestigationCreate
from app.services.investigation_workflow import (
    WORKFLOW_VERSION,
    StructuredProvider,
    build_investigation_graph,
)

logger = logging.getLogger(__name__)


class InvestigationInputError(Exception):
    pass


class InvestigationNotFoundError(Exception):
    pass


class InvestigationPersistenceError(Exception):
    pass


def _persisted_investigation_status(
    workflow_status: str, execution_metadata: dict[str, object]
) -> str:
    tool_call_count = execution_metadata.get("tool_call_count", 0)
    evidence_count = execution_metadata.get("evidence_count", 0)
    tool_call_count = (
        tool_call_count
        if isinstance(tool_call_count, int) and not isinstance(tool_call_count, bool)
        else 0
    )
    evidence_count = (
        evidence_count
        if isinstance(evidence_count, int) and not isinstance(evidence_count, bool)
        else 0
    )

    if workflow_status == "completed":
        if tool_call_count > 0 and evidence_count > 0:
            return "completed_with_evidence"
        return "completed_insufficient_evidence"
    retrieved_record_ids = execution_metadata.get("retrieved_record_ids", [])
    has_retrieved_records = (
        isinstance(retrieved_record_ids, list) and bool(retrieved_record_ids)
    )
    if workflow_status == "failed" and (
        has_retrieved_records or evidence_count > 0
    ):
        return "partially_investigated"
    return "failed"


def _finding_catalog(
    db: Session,
    *,
    request: InvestigationCreate,
    settings: Settings,
) -> list[dict[str, str]]:
    requested_ids = request.finding_ids
    if requested_ids is not None:
        if len(requested_ids) > settings.investigation_max_findings:
            raise InvestigationInputError(
                "The number of requested findings exceeds the configured limit"
            )
        findings = list(
            db.scalars(
                select(Finding).where(Finding.id.in_(requested_ids))
            ).all()
        ) if requested_ids else []
        found_by_id = {finding.id: finding for finding in findings}
        missing_ids = [item for item in requested_ids if item not in found_by_id]
        if missing_ids:
            raise InvestigationNotFoundError("One or more findings were not found")
        ordered = [found_by_id[item] for item in requested_ids]
    else:
        ordered = list(
            db.scalars(
                select(Finding)
                .where(Finding.status.in_(("open", "under_review")))
                .order_by(Finding.created_at.desc(), Finding.id)
                .limit(settings.investigation_max_findings)
            ).all()
        )
    return [
        {
            "id": str(finding.id),
            "finding_type": finding.finding_type,
            "severity": finding.severity,
            "status": finding.status,
            "title": finding.title,
            "description": finding.description[:1000],
            "rule_id": finding.rule_id,
        }
        for finding in ordered
    ]


def create_investigation(
    db: Session,
    *,
    request: InvestigationCreate,
    settings: Settings,
    provider: StructuredProvider,
) -> Investigation:
    try:
        catalog = _finding_catalog(db, request=request, settings=settings)
    except InvestigationInputError:
        db.rollback()
        raise
    except InvestigationNotFoundError:
        db.rollback()
        raise
    except SQLAlchemyError as exc:
        db.rollback()
        raise InvestigationPersistenceError from exc

    if not catalog:
        raise InvestigationInputError(
            "No eligible findings are available. Run anomaly detection first."
        )

    requested_ids = request.finding_ids or []
    investigation = Investigation(
        user_question=request.user_question,
        status="running",
        workflow_version=WORKFLOW_VERSION,
        model_name=provider.model_name,
        execution_metadata={},
        finding_links=[
            InvestigationFinding(finding_id=finding_id)
            for finding_id in requested_ids
        ],
    )
    db.add(investigation)
    try:
        db.commit()
        state = {
            "investigation_id": str(investigation.id),
            "user_question": request.user_question,
            "requested_finding_ids": [str(item) for item in requested_ids],
            "available_findings": catalog,
            "available_finding_ids": [item["id"] for item in catalog],
            "selected_finding_ids": [str(item) for item in requested_ids],
            "retrieved_findings": [],
            "retrieved_evidence": [],
            "tool_results": [],
            "errors": [],
            "execution_metadata": {
                "workflow_version": WORKFLOW_VERSION,
                "model_name": provider.model_name,
                "tool_call_limit": settings.investigation_max_tool_calls,
                "evidence_limit": settings.investigation_max_evidence,
            },
        }
        graph = build_investigation_graph(
            db=db,
            settings=settings,
            provider=provider,
        )
        result = graph.invoke(
            state,
            config={
                "recursion_limit": settings.investigation_graph_recursion_limit
            },
        )
        workflow_status = result.get("status", "failed")
        execution_metadata = result.get("execution_metadata", {})
        status = _persisted_investigation_status(
            workflow_status, execution_metadata
        )
        selected_ids = {
            UUID(value) for value in result.get("selected_finding_ids", [])
        }
        existing_ids = set(requested_ids)
        for finding_id in sorted(selected_ids - existing_ids, key=str):
            db.add(
                InvestigationFinding(
                    investigation_id=investigation.id,
                    finding_id=finding_id,
                )
            )
        investigation.status = status
        investigation.final_report = (
            result.get("final_report")
            if workflow_status == "completed_with_evidence"
            else None
        )
        investigation.execution_metadata = execution_metadata
        errors = result.get("errors", [])
        if workflow_status == "failed" and errors:
            error_summary = {
                "code": errors[0]["code"],
                "error_type": errors[0]["error_type"],
            }
            if "detail" in errors[0]:
                error_summary["detail"] = errors[0]["detail"]
            investigation.error_summary = error_summary
        else:
            investigation.error_summary = None
        investigation.completed_at = datetime.now(UTC)
        db.commit()
    except GraphRecursionError:
        db.rollback()
        _persist_workflow_failure(
            db,
            investigation_id=investigation.id,
            code="graph_recursion_limit",
            error_type="GraphRecursionError",
        )
    except SQLAlchemyError as exc:
        db.rollback()
        raise InvestigationPersistenceError from exc
    except Exception as exc:
        logger.error("Investigation workflow failed (%s)", type(exc).__name__)
        db.rollback()
        _persist_workflow_failure(
            db,
            investigation_id=investigation.id,
            code="workflow_execution_failed",
            error_type=type(exc).__name__,
        )
    persisted = get_investigation(db, investigation.id)
    if persisted is None:
        raise InvestigationPersistenceError("Persisted investigation not found")
    return persisted


def _persist_workflow_failure(
    db: Session,
    *,
    investigation_id: UUID,
    code: str,
    error_type: str,
) -> None:
    try:
        investigation = db.get(Investigation, investigation_id)
        if investigation is None:
            raise InvestigationPersistenceError
        investigation.status = "failed"
        investigation.final_report = None
        investigation.error_summary = {"code": code, "error_type": error_type}
        investigation.completed_at = datetime.now(UTC)
        db.commit()
    except SQLAlchemyError as exc:
        db.rollback()
        raise InvestigationPersistenceError from exc


def get_investigation(db: Session, investigation_id: UUID) -> Investigation | None:
    try:
        return db.scalar(
            select(Investigation)
            .where(Investigation.id == investigation_id)
            .options(selectinload(Investigation.finding_links))
        )
    except SQLAlchemyError as exc:
        db.rollback()
        raise InvestigationPersistenceError from exc


def list_investigations(
    db: Session, *, limit: int, offset: int, status: str | None = None
) -> tuple[list[Investigation], int]:
    filters = [Investigation.status == status] if status else []
    try:
        total = db.scalar(
            select(func.count()).select_from(Investigation).where(*filters)
        ) or 0
        items = list(
            db.scalars(
                select(Investigation)
                .where(*filters)
                .options(selectinload(Investigation.finding_links))
                .order_by(Investigation.started_at.desc(), Investigation.id)
                .limit(limit)
                .offset(offset)
            ).all()
        )
        return items, total
    except SQLAlchemyError as exc:
        db.rollback()
        raise InvestigationPersistenceError from exc
