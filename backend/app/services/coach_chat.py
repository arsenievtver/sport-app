"""Persistence and orchestration for coach assistant chat."""

from __future__ import annotations

from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.coach_ai_chat import CoachAiChatMessage, CoachAiChatThread
from app.models.enums import AiChatMessageRole
from app.models.user import CoachProfile
from app.schemas.coach_chat import (
    MAX_CHAT_HISTORY_FOR_LLM,
    MAX_CHAT_MESSAGES_PER_THREAD,
    CoachAiChatChoice,
    CoachAiChatMessageCreateRequest,
    CoachAiChatMessageResponse,
    CoachAiChatSendResponse,
    CoachAiChatThreadCreateRequest,
    CoachAiChatThreadResponse,
)
from app.services.coach_assistant_log import CoachAssistantLogService
from app.services.coach_assistant_tools import CoachAssistantTools
from app.services.coach_chat_agent import CoachChatAgent, CoachChatAgentError
from app.services.llm_chat import LlmMessage


class CoachChatService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def list_threads(self, profile: CoachProfile) -> list[CoachAiChatThreadResponse]:
        result = await self.db.execute(
            select(CoachAiChatThread)
            .where(CoachAiChatThread.coach_id == profile.id)
            .order_by(CoachAiChatThread.updated_at.desc())
        )
        return [CoachAiChatThreadResponse.model_validate(item) for item in result.scalars().all()]

    async def create_thread(
        self,
        profile: CoachProfile,
        data: CoachAiChatThreadCreateRequest | None = None,
    ) -> CoachAiChatThreadResponse:
        title = None
        if data and data.title:
            title = data.title.strip() or None
        thread = CoachAiChatThread(coach_id=profile.id, title=title)
        self.db.add(thread)
        await self.db.commit()
        await self.db.refresh(thread)
        return CoachAiChatThreadResponse.model_validate(thread)

    async def get_thread_or_404(self, profile: CoachProfile, thread_id: UUID) -> CoachAiChatThread:
        result = await self.db.execute(
            select(CoachAiChatThread).where(
                CoachAiChatThread.id == thread_id,
                CoachAiChatThread.coach_id == profile.id,
            )
        )
        thread = result.scalar_one_or_none()
        if thread is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Диалог не найден")
        return thread

    async def list_messages(
        self, profile: CoachProfile, thread_id: UUID
    ) -> list[CoachAiChatMessageResponse]:
        await self.get_thread_or_404(profile, thread_id)
        result = await self.db.execute(
            select(CoachAiChatMessage)
            .where(
                CoachAiChatMessage.thread_id == thread_id,
                CoachAiChatMessage.role.in_([AiChatMessageRole.user, AiChatMessageRole.assistant]),
            )
            .order_by(CoachAiChatMessage.created_at.asc())
        )
        return [_message_response(item) for item in result.scalars().all()]

    async def send_message(
        self,
        profile: CoachProfile,
        thread_id: UUID,
        data: CoachAiChatMessageCreateRequest,
    ) -> CoachAiChatSendResponse:
        thread = await self.get_thread_or_404(profile, thread_id)
        content = data.content.strip()
        if not content:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Сообщение не может быть пустым",
            )

        count_result = await self.db.execute(
            select(func.count())
            .select_from(CoachAiChatMessage)
            .where(
                CoachAiChatMessage.thread_id == thread.id,
                CoachAiChatMessage.role.in_([AiChatMessageRole.user, AiChatMessageRole.assistant]),
            )
        )
        if int(count_result.scalar_one()) >= MAX_CHAT_MESSAGES_PER_THREAD:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="В этом диалоге слишком много сообщений — создайте новый",
            )

        user_msg = CoachAiChatMessage(
            thread_id=thread.id,
            role=AiChatMessageRole.user,
            content=content,
        )
        self.db.add(user_msg)
        if thread.title is None:
            thread.title = content[:80]
        await self.db.flush()
        await self.db.refresh(user_msg)

        history = await self._load_llm_history(thread.id)
        agent = CoachChatAgent(CoachAssistantTools(self.db, profile))
        logs = CoachAssistantLogService(self.db)
        try:
            turn = await agent.run(profile, history, thread.pending_action)
        except CoachChatAgentError as exc:
            await logs.record_turn(
                profile,
                thread_id=thread.id,
                user_text=content,
                tools=agent.last_tool_trace,
                error=str(exc),
            )
            await self.db.commit()
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=str(exc),
            ) from exc

        thread.pending_action = turn.pending_action
        assistant_msg = CoachAiChatMessage(
            thread_id=thread.id,
            role=AiChatMessageRole.assistant,
            content=turn.answer,
            tool_payload={"choices": turn.choices} if turn.choices else None,
        )
        self.db.add(assistant_msg)
        await logs.record_turn(
            profile,
            thread_id=thread.id,
            user_text=content,
            turn=turn,
            tools=agent.last_tool_trace,
        )
        await self.db.commit()
        await self.db.refresh(assistant_msg)

        return CoachAiChatSendResponse(
            user_message=_message_response(user_msg),
            assistant_message=_message_response(assistant_msg),
        )

    async def _load_llm_history(self, thread_id: UUID) -> list[LlmMessage]:
        result = await self.db.execute(
            select(CoachAiChatMessage)
            .where(
                CoachAiChatMessage.thread_id == thread_id,
                CoachAiChatMessage.role.in_([AiChatMessageRole.user, AiChatMessageRole.assistant]),
            )
            .order_by(CoachAiChatMessage.created_at.asc())
        )
        messages = list(result.scalars().all())
        if len(messages) > MAX_CHAT_HISTORY_FOR_LLM:
            messages = messages[-MAX_CHAT_HISTORY_FOR_LLM:]
        return [
            LlmMessage(
                role=item.role.value if hasattr(item.role, "value") else str(item.role),
                content=item.content,
            )
            for item in messages
        ]


def _message_response(item: CoachAiChatMessage) -> CoachAiChatMessageResponse:
    payload = item.tool_payload if isinstance(item.tool_payload, dict) else {}
    raw_choices = payload.get("choices") if isinstance(payload, dict) else None
    choices: list[CoachAiChatChoice] = []
    if isinstance(raw_choices, list):
        for raw in raw_choices:
            if not isinstance(raw, dict):
                continue
            label = str(raw.get("label") or "").strip()
            value = str(raw.get("value") or label).strip()
            choice_id = str(raw.get("id") or value).strip()
            if label and value and choice_id:
                choices.append(CoachAiChatChoice(id=choice_id, label=label, value=value))
    return CoachAiChatMessageResponse(
        id=item.id,
        role=item.role.value if hasattr(item.role, "value") else str(item.role),
        content=item.content,
        created_at=item.created_at,
        choices=choices,
    )
