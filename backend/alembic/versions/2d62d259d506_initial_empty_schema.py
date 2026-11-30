"""initial empty schema

Revision ID: 2d62d259d506
Revises:
Create Date: 2026-11-30 12:01:50.156821

"""
from typing import Sequence, Union

# revision identifiers, used by Alembic.
revision: str = "2d62d259d506"
down_revision: Union[str, Sequence[str], None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    pass


def downgrade() -> None:
    """Downgrade schema."""
    pass
