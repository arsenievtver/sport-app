import uuid

from sqlalchemy import ForeignKey, String, Text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class AthleteGuidedWorkout(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Сценарий, который атлет запускает плеером: интервалы, подходы, открытые блоки."""

    __tablename__ = "athlete_guided_workouts"

    athlete_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("athlete_profiles.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    source_text: Mapped[str | None] = mapped_column(Text)
    blocks: Mapped[list] = mapped_column(JSONB, nullable=False)
    # Вид из расписания. Калории и MET считаются у него, лента только открывается по нажатию.
    activity_type_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("activity_types.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
