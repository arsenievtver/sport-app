"""Compact coach-assistant turn log for later review. Old rows are deleted."""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.coach_assistant_log import CoachAssistantLog
from app.models.user import CoachProfile
from app.services.coach_chat_agent import CoachChatTurn

logger = logging.getLogger(__name__)

RETENTION_DAYS = 30
MAX_ROWS_PER_COACH = 2000
USER_TEXT_LIMIT = 500
ASSISTANT_TEXT_LIMIT = 1200
ERROR_LIMIT = 240
TOOL_ERROR_LIMIT = 160
MAX_TOOLS = 12
MAX_CHOICES = 6
LIST_LIMIT_MAX = 100

LOG_TOOLS = frozenset({"list_assistant_logs", "assistant_log_stats"})


def clip_text(value: str, limit: int) -> str:
    text = " ".join(value.split())
    if len(text) <= limit:
        return text
    return text[: limit - 1] + "…"


def compact_tools(trace: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for item in trace or []:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "").strip()
        if not name:
            continue
        row: dict[str, Any] = {"name": name, "ok": bool(item.get("ok"))}
        if item.get("needs_confirm"):
            row["needs_confirm"] = True
        error = item.get("error")
        if error:
            row["error"] = clip_text(str(error), TOOL_ERROR_LIMIT)
        rows.append(row)
        if len(rows) >= MAX_TOOLS:
            break
    return rows


def turn_outcome(user_text: str, turn: CoachChatTurn | None, error: str | None) -> str:
    if error:
        return "error"
    if turn is None:
        return "error"
    if turn.pending_action:
        return "preview"
    if turn.answer.startswith("Сделано:"):
        return "confirmed"
    if turn.answer == "Не стал менять.":
        return "cancelled"
    if turn.choices:
        return "choices"
    _ = user_text
    return "answered"


class CoachAssistantLogService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def record_turn(
        self,
        coach: CoachProfile,
        *,
        thread_id: UUID | None,
        user_text: str,
        turn: CoachChatTurn | None = None,
        tools: list[dict[str, Any]] | None = None,
        error: str | None = None,
    ) -> None:
        try:
            async with self.db.begin_nested():
                await self.cleanup(coach.id)
                pending = None
                if turn and isinstance(turn.pending_action, dict):
                    pending = str(turn.pending_action.get("tool") or "") or None
                labels = []
                if turn:
                    labels = [
                        clip_text(str(item.get("label") or ""), 40)
                        for item in turn.choices[:MAX_CHOICES]
                        if str(item.get("label") or "").strip()
                    ]
                self.db.add(
                    CoachAssistantLog(
                        coach_id=coach.id,
                        thread_id=thread_id,
                        outcome=turn_outcome(user_text, turn, error),
                        user_text=clip_text(user_text, USER_TEXT_LIMIT),
                        assistant_text=clip_text(turn.answer if turn else "", ASSISTANT_TEXT_LIMIT),
                        pending_tool=pending,
                        choice_labels=labels or None,
                        tools=compact_tools(tools) or None,
                        error=clip_text(error, ERROR_LIMIT) if error else None,
                    )
                )
                await self.db.flush()
                await self._cap(coach.id)
        except Exception:
            logger.exception("coach assistant log was not saved")

    async def cleanup(self, coach_id: UUID | None = None) -> int:
        cutoff = datetime.now(UTC) - timedelta(days=RETENTION_DAYS)
        stmt = delete(CoachAssistantLog).where(CoachAssistantLog.created_at < cutoff)
        if coach_id is not None:
            stmt = stmt.where(CoachAssistantLog.coach_id == coach_id)
        result = await self.db.execute(stmt)
        return int(result.rowcount or 0)

    async def list_logs(
        self,
        coach: CoachProfile,
        *,
        days: int = 7,
        limit: int = 30,
        query: str = "",
        outcome: str = "",
    ) -> dict[str, Any]:
        await self.cleanup(coach.id)
        window = min(max(days, 1), RETENTION_DAYS)
        size = min(max(limit, 1), LIST_LIMIT_MAX)
        since = datetime.now(UTC) - timedelta(days=window)
        stmt = (
            select(CoachAssistantLog)
            .where(
                CoachAssistantLog.coach_id == coach.id,
                CoachAssistantLog.created_at >= since,
            )
            .order_by(CoachAssistantLog.created_at.desc())
            .limit(size)
        )
        needle = query.strip()
        if needle:
            pattern = f"%{needle}%"
            stmt = stmt.where(
                CoachAssistantLog.user_text.ilike(pattern)
                | CoachAssistantLog.assistant_text.ilike(pattern)
            )
        wanted = outcome.strip()
        if wanted:
            stmt = stmt.where(CoachAssistantLog.outcome == wanted)
        rows = (await self.db.execute(stmt)).scalars().all()
        return {
            "ok": True,
            "retention_days": RETENTION_DAYS,
            "logs": [self._payload(row) for row in rows],
        }

    async def stats(self, coach: CoachProfile, *, days: int = 7) -> dict[str, Any]:
        await self.cleanup(coach.id)
        window = min(max(days, 1), RETENTION_DAYS)
        since = datetime.now(UTC) - timedelta(days=window)
        rows = (
            await self.db.execute(
                select(CoachAssistantLog).where(
                    CoachAssistantLog.coach_id == coach.id,
                    CoachAssistantLog.created_at >= since,
                )
            )
        ).scalars().all()
        outcomes: dict[str, int] = {}
        failed_tools: dict[str, int] = {}
        questions_without_choices = 0
        for row in rows:
            outcomes[row.outcome] = outcomes.get(row.outcome, 0) + 1
            if row.outcome == "answered" and "?" in row.assistant_text and not row.choice_labels:
                questions_without_choices += 1
            for tool in row.tools or []:
                if isinstance(tool, dict) and tool.get("ok") is False:
                    name = str(tool.get("name") or "unknown")
                    failed_tools[name] = failed_tools.get(name, 0) + 1
        return {
            "ok": True,
            "days": window,
            "retention_days": RETENTION_DAYS,
            "turns": len(rows),
            "outcomes": outcomes,
            "failed_tools": failed_tools,
            "questions_without_choices": questions_without_choices,
        }

    async def _cap(self, coach_id: UUID) -> None:
        count = await self.db.scalar(
            select(func.count()).select_from(CoachAssistantLog).where(
                CoachAssistantLog.coach_id == coach_id
            )
        )
        extra = int(count or 0) - MAX_ROWS_PER_COACH
        if extra <= 0:
            return
        oldest = (
            await self.db.execute(
                select(CoachAssistantLog.id)
                .where(CoachAssistantLog.coach_id == coach_id)
                .order_by(CoachAssistantLog.created_at.asc())
                .limit(extra)
            )
        ).scalars().all()
        if oldest:
            await self.db.execute(delete(CoachAssistantLog).where(CoachAssistantLog.id.in_(oldest)))

    def _payload(self, row: CoachAssistantLog) -> dict[str, Any]:
        return {
            "id": str(row.id),
            "created_at": row.created_at.isoformat() if row.created_at else None,
            "thread_id": str(row.thread_id) if row.thread_id else None,
            "outcome": row.outcome,
            "user_text": row.user_text,
            "assistant_text": row.assistant_text,
            "pending_tool": row.pending_tool,
            "choices": row.choice_labels or [],
            "tools": row.tools or [],
            "error": row.error,
        }


async def call_log_tool(db: AsyncSession, coach: CoachProfile, name: str, args: dict[str, Any]) -> dict[str, Any]:
    service = CoachAssistantLogService(db)
    if name == "list_assistant_logs":
        return await service.list_logs(
            coach,
            days=int(args.get("days") or 7),
            limit=int(args.get("limit") or 30),
            query=str(args.get("query") or ""),
            outcome=str(args.get("outcome") or ""),
        )
    if name == "assistant_log_stats":
        return await service.stats(coach, days=int(args.get("days") or 7))
    return {"ok": False, "error": f"Неизвестный инструмент: {name}"}
