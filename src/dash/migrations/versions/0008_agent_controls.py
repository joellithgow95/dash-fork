"""agent controls: conversation mode, model, origin and router decisions

Revision ID: 0008
Revises: 0007
Create Date: 2026-11-26
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0008"
down_revision: str | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add conversation mode, model and origin, plus timeline and source routing columns."""
    op.add_column(
        "conversations",
        sa.Column("mode", sa.Text(), server_default="fast_forward", nullable=False),
    )
    op.add_column("conversations", sa.Column("model", sa.Text(), nullable=True))
    op.add_column(
        "conversations",
        sa.Column("origin", sa.Text(), server_default="chat", nullable=False),
    )
    op.add_column("timeline", sa.Column("action", sa.Text(), nullable=True))
    op.add_column("timeline", sa.Column("routed_by", sa.Text(), nullable=True))
    op.add_column("timeline", sa.Column("confidence", sa.Float(), nullable=True))
    op.add_column("timeline", sa.Column("reason", sa.Text(), nullable=True))
    op.add_column("sources", sa.Column("route", sa.Text(), nullable=True))


def downgrade() -> None:
    """Drop the routing and conversation control columns."""
    op.drop_column("sources", "route")
    op.drop_column("timeline", "reason")
    op.drop_column("timeline", "confidence")
    op.drop_column("timeline", "routed_by")
    op.drop_column("timeline", "action")
    op.drop_column("conversations", "origin")
    op.drop_column("conversations", "model")
    op.drop_column("conversations", "mode")
