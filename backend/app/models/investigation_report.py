from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    JSON,
    String,
    Text,
    Uuid,
    UniqueConstraint,
    func,
)
from sqlalchemy import event as sqlalchemy_event
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base

JSON_DOCUMENT = JSON().with_variant(JSONB, "postgresql")


class InvestigationReportVersion(Base):
    __tablename__ = "investigation_report_versions"
    __table_args__ = (
        CheckConstraint("version > 0", name="ck_investigation_report_versions_version"),
        UniqueConstraint(
            "investigation_id",
            "version",
            name="uq_investigation_report_versions_investigation_version",
        ),
        Index(
            "ix_investigation_report_versions_generated_at",
            "generated_at",
        ),
    )

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid4
    )
    investigation_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("investigations.id", ondelete="RESTRICT"),
        nullable=False,
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    generated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    structured_report: Mapped[dict[str, Any]] = mapped_column(
        JSON_DOCUMENT, nullable=False
    )
    markdown: Mapped[str] = mapped_column(Text, nullable=False)


@sqlalchemy_event.listens_for(InvestigationReportVersion, "before_update")
def _prevent_report_update(
    _mapper: Any,
    _connection: Any,
    _target: InvestigationReportVersion,
) -> None:
    raise ValueError("Investigation report versions are immutable")


@sqlalchemy_event.listens_for(InvestigationReportVersion, "before_delete")
def _prevent_report_delete(
    _mapper: Any,
    _connection: Any,
    _target: InvestigationReportVersion,
) -> None:
    raise ValueError("Investigation report versions cannot be deleted")
