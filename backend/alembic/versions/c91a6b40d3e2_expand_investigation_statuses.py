"""distinguish investigation completion outcomes

Revision ID: c91a6b40d3e2
Revises: b4c8d2f1906a
Create Date: 2026-12-03 07:15:00

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "c91a6b40d3e2"
down_revision: Union[str, Sequence[str], None] = "b4c8d2f1906a"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

INVESTIGATION_STATUSES = (
    "'running', 'completed', 'completed_with_evidence', "
    "'completed_insufficient_evidence', 'partially_investigated', 'failed'"
)


def upgrade() -> None:
    with op.batch_alter_table("investigations") as batch_op:
        batch_op.drop_constraint("ck_investigations_status", type_="check")
        batch_op.alter_column(
            "status",
            existing_type=sa.String(length=20),
            type_=sa.String(length=40),
            existing_nullable=False,
        )
        batch_op.create_check_constraint(
            "ck_investigations_status",
            f"status IN ({INVESTIGATION_STATUSES})",
        )


def downgrade() -> None:
    op.execute(
        "UPDATE investigations SET status = CASE "
        "WHEN status IN ('completed_with_evidence', "
        "'completed_insufficient_evidence') THEN 'completed' "
        "WHEN status = 'partially_investigated' THEN 'failed' "
        "ELSE status END"
    )
    with op.batch_alter_table("investigations") as batch_op:
        batch_op.drop_constraint("ck_investigations_status", type_="check")
        batch_op.alter_column(
            "status",
            existing_type=sa.String(length=40),
            type_=sa.String(length=20),
            existing_nullable=False,
        )
        batch_op.create_check_constraint(
            "ck_investigations_status",
            "status IN ('running', 'completed', 'failed')",
        )
