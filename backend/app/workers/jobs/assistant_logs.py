from __future__ import annotations

import logging

from app.core.database import async_session_factory
from app.services.coach_assistant_log import CoachAssistantLogService

logger = logging.getLogger(__name__)


async def cleanup_assistant_logs(ctx: dict) -> int:
    _ = ctx
    async with async_session_factory() as db:
        try:
            deleted = await CoachAssistantLogService(db).cleanup()
            await db.commit()
            if deleted:
                logger.info("Deleted %s expired coach assistant log(s)", deleted)
            return deleted
        except Exception:
            await db.rollback()
            logger.exception("assistant log cleanup failed")
            raise
