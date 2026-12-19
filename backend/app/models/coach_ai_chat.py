import uuid

from sqlalchemy import Enum as SQLEnum
from sqlalchemy import ForeignKey, String, Text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin
from app.models.enums import AiChatMessageRole

coach_ai_chat_message_role_enum = SQLEnum(
    AiChatMessageRole,
    name="aichatmessagerole",
    create_constraint=False,
    native_enum=False,
)


class CoachAiChatThread(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Диалог тренера с помощником."""

    __tablename__ = "coach_ai_chat_threads"

    coach_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("coach_profiles.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    title: Mapped[str | None] = mapped_column(String(200), nullable=True)
    pending_action: Mapped[dict | None] = mapped_column(JSONB, nullable=True)

    messages: Mapped[list["CoachAiChatMessage"]] = relationship(
        back_populates="thread",
        cascade="all, delete-orphan",
        order_by="CoachAiChatMessage.created_at",
    )


class CoachAiChatMessage(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "coach_ai_chat_messages"

    thread_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("coach_ai_chat_threads.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    role: Mapped[AiChatMessageRole] = mapped_column(
        coach_ai_chat_message_role_enum,
        nullable=False,
    )
    content: Mapped[str] = mapped_column(Text, nullable=False, default="")
    tool_name: Mapped[str | None] = mapped_column(String(100), nullable=True)
    tool_call_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    tool_payload: Mapped[dict | None] = mapped_column(JSONB, nullable=True)

    thread: Mapped["CoachAiChatThread"] = relationship(back_populates="messages")
