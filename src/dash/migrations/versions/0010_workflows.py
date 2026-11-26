"""thread lifecycle, workflows and triggers

Revision ID: 0010
Revises: 0009
Create Date: 2026-11-26
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0010"
down_revision: str | None = "0009"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

PR_REVIEW = "pr-review"
REVIEW_NAME = "Review pull requests"
REVIEW_INSTRUCTIONS = (
    "A GitHub webhook event arrived. Review the pull request it describes.\n\n"
    "Fetch the diff with `gh pr diff <number> --repo <repo>` and read any files you need.\n"
    "Reply with the review itself, in markdown. dash posts your reply to the PR as a comment.\n"
    "Report bugs, not style. For each finding, name the class of bug so the author fixes every "
    "instance."
)


def upgrade() -> None:
    """Create workflows, triggers, thread_tasks and conversation lifecycle columns."""
    op.create_table(
        "workflows",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), primary_key=True),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("instructions", sa.Text(), nullable=False),
        sa.Column("steps", postgresql.JSONB(), server_default="[]", nullable=False),
        sa.Column("mode", sa.Text(), server_default="fast_forward", nullable=False),
        sa.Column("model", sa.Text(), nullable=True),
        sa.Column("mounts", postgresql.JSONB(), server_default="[]", nullable=False),
        sa.Column("labels", postgresql.JSONB(), server_default="{}", nullable=False),
        sa.Column("owner", sa.Text(), nullable=False),
        sa.Column("builtin", sa.Text(), nullable=True, unique=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )

    op.create_table(
        "triggers",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), primary_key=True),
        sa.Column(
            "workflow_id",
            sa.BigInteger(),
            sa.ForeignKey("workflows.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("kind", sa.Text(), server_default="schedule", nullable=False),
        sa.Column("owns_workflow", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("cron", sa.Text(), nullable=True),
        sa.Column("run_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("timezone", sa.Text(), nullable=False, server_default="UTC"),
        sa.Column("owner", sa.Text(), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("next_run_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_run_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("run_job_id", sa.Text(), nullable=True),
        sa.Column("run_started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint(
            "kind <> 'schedule' OR (cron IS NULL) <> (run_at IS NULL)",
            name="triggers_one_schedule",
        ),
    )
    op.create_index("ix_triggers_workflow_id", "triggers", ["workflow_id"])
    op.create_index("ix_triggers_next_run_at", "triggers", ["next_run_at"])

    op.add_column("conversations", sa.Column("workflow_id", sa.BigInteger(), nullable=True))
    op.create_foreign_key(
        "conversations_workflow_id_fkey",
        "conversations",
        "workflows",
        ["workflow_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index("ix_conversations_workflow_id", "conversations", ["workflow_id"])

    op.add_column("conversations", sa.Column("routine_id", sa.BigInteger(), nullable=True))
    op.create_foreign_key(
        "conversations_routine_id_fkey",
        "conversations",
        "triggers",
        ["routine_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index("ix_conversations_routine_id", "conversations", ["routine_id"])

    op.add_column(
        "conversations", sa.Column("status", sa.Text(), nullable=False, server_default="open")
    )
    op.add_column("conversations", sa.Column("resolved_at", sa.DateTime(timezone=True)))
    op.add_column("conversations", sa.Column("resolved_by", sa.Text()))
    op.add_column("conversations", sa.Column("resolved_note", sa.Text()))
    op.add_column("conversations", sa.Column("read_at", sa.DateTime(timezone=True)))
    op.add_column("conversations", sa.Column("replied_at", sa.DateTime(timezone=True)))
    op.execute("UPDATE conversations SET read_at = now()")
    op.create_index("ix_conversations_status", "conversations", ["status"])

    op.create_table(
        "thread_tasks",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), primary_key=True),
        sa.Column(
            "conversation_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("conversations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False, server_default="pending"),
        sa.Column("fixed", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )
    op.create_index("ix_thread_tasks_conversation_id", "thread_tasks", ["conversation_id"])

    workflows = sa.table(
        "workflows",
        sa.column("builtin", sa.Text()),
        sa.column("instructions", sa.Text()),
        sa.column("name", sa.Text()),
        sa.column("owner", sa.Text()),
    )
    op.bulk_insert(
        workflows,
        [
            {
                "builtin": PR_REVIEW,
                "instructions": REVIEW_INSTRUCTIONS,
                "name": REVIEW_NAME,
                "owner": "user",
            }
        ],
    )
    op.execute(
        sa.text(
            "INSERT INTO triggers (workflow_id, kind, enabled, owner, timezone) "
            "SELECT id, 'github', true, 'user', 'UTC' FROM workflows WHERE builtin = :builtin"
        ).bindparams(builtin=PR_REVIEW)
    )


def downgrade() -> None:
    """Drop thread_tasks, conversation lifecycle/run columns, triggers and workflows."""
    op.drop_index("ix_thread_tasks_conversation_id", table_name="thread_tasks")
    op.drop_table("thread_tasks")
    op.drop_index("ix_conversations_status", table_name="conversations")
    for column in (
        "replied_at",
        "read_at",
        "resolved_note",
        "resolved_by",
        "resolved_at",
        "status",
    ):
        op.drop_column("conversations", column)
    op.drop_index("ix_conversations_routine_id", table_name="conversations")
    op.drop_constraint("conversations_routine_id_fkey", "conversations", type_="foreignkey")
    op.drop_column("conversations", "routine_id")
    op.drop_index("ix_conversations_workflow_id", table_name="conversations")
    op.drop_constraint("conversations_workflow_id_fkey", "conversations", type_="foreignkey")
    op.drop_column("conversations", "workflow_id")
    op.drop_index("ix_triggers_next_run_at", table_name="triggers")
    op.drop_index("ix_triggers_workflow_id", table_name="triggers")
    op.drop_table("triggers")
    op.drop_table("workflows")
