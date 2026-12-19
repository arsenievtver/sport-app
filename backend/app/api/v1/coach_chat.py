from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.coach import get_current_coach_profile
from app.core.database import get_db
from app.models.user import CoachProfile
from app.schemas.coach_chat import (
    CoachAiChatMessageCreateRequest,
    CoachAiChatMessageResponse,
    CoachAiChatSendResponse,
    CoachAiChatThreadCreateRequest,
    CoachAiChatThreadResponse,
)
from app.services.coach_chat import CoachChatService

router = APIRouter(prefix="/coach/chat", tags=["coach-chat"])


@router.get("/threads", response_model=list[CoachAiChatThreadResponse])
async def list_chat_threads(
    coach: Annotated[CoachProfile, Depends(get_current_coach_profile)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> list[CoachAiChatThreadResponse]:
    return await CoachChatService(db).list_threads(coach)


@router.post(
    "/threads",
    response_model=CoachAiChatThreadResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_chat_thread(
    coach: Annotated[CoachProfile, Depends(get_current_coach_profile)],
    db: Annotated[AsyncSession, Depends(get_db)],
    data: CoachAiChatThreadCreateRequest | None = None,
) -> CoachAiChatThreadResponse:
    return await CoachChatService(db).create_thread(coach, data or CoachAiChatThreadCreateRequest())


@router.get("/threads/{thread_id}/messages", response_model=list[CoachAiChatMessageResponse])
async def list_chat_messages(
    thread_id: UUID,
    coach: Annotated[CoachProfile, Depends(get_current_coach_profile)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> list[CoachAiChatMessageResponse]:
    return await CoachChatService(db).list_messages(coach, thread_id)


@router.post("/threads/{thread_id}/messages", response_model=CoachAiChatSendResponse)
async def send_chat_message(
    thread_id: UUID,
    data: CoachAiChatMessageCreateRequest,
    coach: Annotated[CoachProfile, Depends(get_current_coach_profile)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> CoachAiChatSendResponse:
    return await CoachChatService(db).send_message(coach, thread_id, data)
