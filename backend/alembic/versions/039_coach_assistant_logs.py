"""Compact coach assistant logs with retention.

Revision ID: 039
Revises: 038
Create Date: 2026-12-21

"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "039"
down_revision: str | None = "038"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "coach_assistant_logs",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("coach_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("thread_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("outcome", sa.String(length=32), nullable=False),
        sa.Column("user_text", sa.Text(), nullable=False),
        sa.Column("assistant_text", sa.Text(), nullable=False),
        sa.Column("pending_tool", sa.String(length=100), nullable=True),
        sa.Column("choice_labels", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("tools", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("error", sa.String(length=240), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["coach_id"], ["coach_profiles.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["thread_id"], ["coach_ai_chat_threads.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_coach_assistant_logs_coach_id"),
        "coach_assistant_logs",
        ["coach_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_coach_assistant_logs_thread_id"),
        "coach_assistant_logs",
        ["thread_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_coach_assistant_logs_outcome"),
        "coach_assistant_logs",
        ["outcome"],
        unique=False,
    )
    op.create_index(
        "ix_coach_assistant_logs_coach_created",
        "coach_assistant_logs",
        ["coach_id", "created_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_coach_assistant_logs_coach_created", table_name="coach_assistant_logs")
    op.drop_index(op.f("ix_coach_assistant_logs_outcome"), table_name="coach_assistant_logs")
    op.drop_index(op.f("ix_coach_assistant_logs_thread_id"), table_name="coach_assistant_logs")
    op.drop_index(op.f("ix_coach_assistant_logs_coach_id"), table_name="coach_assistant_logs")
    op.drop_table("coach_assistant_logs")
