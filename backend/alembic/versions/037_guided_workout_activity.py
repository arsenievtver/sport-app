"""Link a guided workout to the scheduled activity type.

Revision ID: 037
Revises: 036
Create Date: 2026-12-14

"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "037"
down_revision: str | None = "036"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "athlete_guided_workouts",
        sa.Column("activity_type_id", postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.create_foreign_key(
        "fk_athlete_guided_workouts_activity_type_id",
        "athlete_guided_workouts",
        "activity_types",
        ["activity_type_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index(
        op.f("ix_athlete_guided_workouts_activity_type_id"),
        "athlete_guided_workouts",
        ["activity_type_id"],
        unique=False,
    )
    op.create_index(
        "uq_athlete_guided_workout_activity",
        "athlete_guided_workouts",
        ["athlete_id", "activity_type_id"],
        unique=True,
        postgresql_where=sa.text("activity_type_id IS NOT NULL"),
    )


def downgrade() -> None:
    op.drop_index("uq_athlete_guided_workout_activity", table_name="athlete_guided_workouts")
    op.drop_index(
        op.f("ix_athlete_guided_workouts_activity_type_id"),
        table_name="athlete_guided_workouts",
    )
    op.drop_constraint(
        "fk_athlete_guided_workouts_activity_type_id",
        "athlete_guided_workouts",
        type_="foreignkey",
    )
    op.drop_column("athlete_guided_workouts", "activity_type_id")
