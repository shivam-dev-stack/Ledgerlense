from datetime import datetime
from typing import TYPE_CHECKING, Any
from uuid import UUID, uuid4

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    JSON,
    String,
    Text,
    Uuid,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base

if TYPE_CHECKING:
    from app.models.finding import Finding

JSON_DOCUMENT = JSON().with_variant(JSONB, "postgresql")


class Investigation(Base):
    __tablename__ = "investigations"
    __table_args__ = (
        CheckConstraint(
            "status IN ('running', 'completed', 'completed_with_evidence', "
            "'completed_insufficient_evidence', 'partially_investigated', 'failed')",
            name="ck_investigations_status",
        ),
        CheckConstraint(
            "length(trim(workflow_version)) > 0",
            name="ck_investigations_workflow_version",
        ),
        CheckConstraint(
            "length(trim(model_name)) > 0",
            name="ck_investigations_model_name",
        ),
        Index("ix_investigations_started_at", "started_at"),
        Index("ix_investigations_status_started", "status", "started_at"),
    )

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid4
    )
    user_question: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(40), nullable=False)
    workflow_version: Mapped[str] = mapped_column(String(40), nullable=False)
    model_name: Mapped[str] = mapped_column(String(100), nullable=False)
    final_report: Mapped[dict[str, Any] | None] = mapped_column(
        JSON_DOCUMENT, nullable=True
    )
    execution_metadata: Mapped[dict[str, Any]] = mapped_column(
        JSON_DOCUMENT, nullable=False, default=dict
    )
    error_summary: Mapped[dict[str, Any] | None] = mapped_column(
        JSON_DOCUMENT, nullable=True
    )
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    finding_links: Mapped[list["InvestigationFinding"]] = relationship(
        back_populates="investigation",
        cascade="save-update, merge",
        order_by="InvestigationFinding.finding_id",
    )

    @property
    def related_finding_ids(self) -> list[UUID]:
        return [link.finding_id for link in self.finding_links]


class InvestigationFinding(Base):
    __tablename__ = "investigation_findings"
    __table_args__ = (
        Index("ix_investigation_findings_finding_id", "finding_id"),
    )

    investigation_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("investigations.id", ondelete="RESTRICT"),
        primary_key=True,
    )
    finding_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("findings.id", ondelete="RESTRICT"),
        primary_key=True,
    )
    investigation: Mapped[Investigation] = relationship(
        back_populates="finding_links"
    )
    finding: Mapped["Finding"] = relationship()
