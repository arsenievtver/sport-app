"""Draft a coach workout type and its MET from free text."""

from __future__ import annotations

import json
import logging
import re
from typing import Any
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.activity_type import ActivityType
from app.schemas.custom_workout import CustomWorkoutDraftFromTextRequest
from app.services.coach_custom_workout import calculate_weighted_average_met
from app.services.deepseek_chat import DeepSeekChatClient, DeepSeekChatError
from app.services.llm_chat import LlmMessage
from app.services.workout_draft_from_text import (
    SYSTEM_PROMPT,
    WorkoutDraftFromTextService,
    _extract_json,
    _snap_duration,
    ensure_coach_text_splittable,
    expand_query_for_embedding,
)
from app.services.yandex_foundation import YandexFoundationClient

logger = logging.getLogger(__name__)

_TOKEN_RE = re.compile(r"[a-zA-Zа-яА-ЯёЁ]{3,}")


def _tokens(text: str) -> set[str]:
    return {token.casefold().replace("ё", "е") for token in _TOKEN_RE.findall(text)}


def score_activity(phrase: str, name_ru: str, name_en: str) -> int:
    """Rank a catalog activity against one coach phrase."""
    query = expand_query_for_embedding(phrase)
    query_tokens = _tokens(query)
    name_tokens = _tokens(f"{name_ru} {name_en}")
    score = len(query_tokens & name_tokens) * 4
    folded = phrase.casefold().replace("ё", "е")
    ru = name_ru.casefold().replace("ё", "е")
    en = name_en.casefold()
    if ru and (ru in folded or folded in ru):
        score += 8
    if en and en in query.casefold():
        score += 3
    for query_token in query_tokens:
        if len(query_token) < 5:
            continue
        stem = query_token[:5]
        if any(name.startswith(stem) or stem.startswith(name[:5]) for name in name_tokens if len(name) >= 5):
            score += 1
    return score


def rank_activity_candidates(
    phrase: str,
    rows: list[dict[str, Any]],
    *,
    limit: int = 8,
) -> list[dict[str, Any]]:
    ranked = sorted(
        rows,
        key=lambda row: score_activity(phrase, str(row.get("name_ru") or ""), str(row.get("name_en") or "")),
        reverse=True,
    )
    return [
        row
        for row in ranked
        if score_activity(phrase, str(row.get("name_ru") or ""), str(row.get("name_en") or "")) > 0
    ][:limit]


def draft_payload(draft: Any) -> dict[str, Any]:
    data = draft.model_dump(mode="json") if hasattr(draft, "model_dump") else dict(draft)
    intervals = []
    for item in data.get("intervals") or []:
        intervals.append(
            {
                "source_activity_type_id": str(item.get("source_activity_type_id")),
                "activity": item.get("source_activity_name"),
                "met_value": item.get("source_met_value"),
                "duration_min": item.get("duration_min"),
                "label": item.get("label"),
            }
        )
    return {
        "name": data.get("name"),
        "average_met": data.get("average_met"),
        "total_duration_min": data.get("total_duration_min"),
        "total_load_met_minutes": data.get("total_load_met_minutes"),
        "intervals": intervals,
        "warnings": list(data.get("warnings") or []),
    }


class CoachWorkoutTypeDraftService:
    def __init__(self, db: AsyncSession, llm: DeepSeekChatClient | None = None) -> None:
        self.db = db
        self.llm = llm or DeepSeekChatClient()

    async def draft(self, text: str) -> dict[str, Any]:
        cleaned = text.strip()
        if len(cleaned) < 3:
            raise HTTPException(status_code=422, detail="Опишите тренировку хотя бы несколькими словами")
        if YandexFoundationClient().is_configured():
            draft = await WorkoutDraftFromTextService(self.db).draft(
                CustomWorkoutDraftFromTextRequest(text=cleaned)
            )
            return draft_payload(draft)
        return await self._draft_with_deepseek(cleaned)

    async def _draft_with_deepseek(self, text: str) -> dict[str, Any]:
        if not self.llm.is_configured():
            raise HTTPException(
                status_code=503,
                detail="Нечем разобрать текст тренировки: не настроены Yandex AI и DeepSeek",
            )
        segments = ensure_coach_text_splittable(text)
        catalog = await self._catalog_rows()
        per_stage: list[tuple[Any, list[dict[str, Any]]]] = []
        for segment in segments:
            per_stage.append((segment, rank_activity_candidates(segment.phrase, catalog)))
        if not any(hits for _, hits in per_stage):
            raise HTTPException(status_code=422, detail="Не удалось найти похожие активности")

        parsed: dict[str, Any] = {}
        try:
            result = await self.llm.complete_chat(
                [
                    LlmMessage(role="system", content=SYSTEM_PROMPT),
                    LlmMessage(role="user", content=self._prompt(text, per_stage)),
                ],
                tools=[],
                max_tokens=2000,
            )
            parsed = _extract_json(result.content or "")
        except (DeepSeekChatError, ValueError, json.JSONDecodeError) as exc:
            logger.warning("Workout type draft model failed, using nearest names: %s", exc)
            parsed = {}

        picks = self._picks(parsed, per_stage)
        warnings: list[str] = []
        intervals: list[dict[str, Any]] = []
        met_durations: list[tuple[float, int]] = []
        by_id = {row["id"]: row for row in catalog}
        for index, (segment, hits) in enumerate(per_stage, start=1):
            if not hits:
                warnings.append(f"Блок {index}: нет подходящей нагрузки для «{segment.phrase}»")
                continue
            chosen_id = picks.get(index) or hits[0]["id"]
            chosen = by_id.get(chosen_id) or hits[0]
            if picks.get(index) is None:
                warnings.append(f"Блок {index}: взят ближайший по названию «{chosen['name_ru']}»")
            duration = _snap_duration(segment.duration_min)
            met = float(chosen["met_value"])
            intervals.append(
                {
                    "source_activity_type_id": chosen["id"],
                    "activity": chosen["name_ru"],
                    "met_value": met,
                    "duration_min": duration,
                    "label": segment.phrase,
                }
            )
            met_durations.append((met, duration))
        if not intervals:
            raise HTTPException(status_code=422, detail="Не удалось подобрать нагрузки по тексту")
        if len(intervals) < len(per_stage):
            warnings.append(
                f"Собрано {len(intervals)} из {len(per_stage)} блоков — часть без подходящей нагрузки"
            )
        average_met, total_duration, total_load = calculate_weighted_average_met(met_durations)
        name = str(parsed.get("name") or "").strip() or "Тренировка из текста"
        return {
            "name": name[:200],
            "average_met": average_met,
            "total_duration_min": total_duration,
            "total_load_met_minutes": total_load,
            "intervals": intervals,
            "warnings": warnings,
        }

    async def _catalog_rows(self) -> list[dict[str, Any]]:
        result = await self.db.execute(
            select(ActivityType).where(
                ActivityType.is_active.is_(True),
                ActivityType.owner_coach_id.is_(None),
            )
        )
        return [
            {
                "id": str(row.id),
                "name_ru": row.name_ru,
                "name_en": row.name_en,
                "met_value": row.met_value,
            }
            for row in result.scalars().all()
        ]

    def _prompt(self, text: str, per_stage: list[tuple[Any, list[dict[str, Any]]]]) -> str:
        lines = [
            f"Текст тренера:\n{text.strip()}\n",
            f"Всего этапов: {len(per_stage)}. Верни picks для каждого stage от 1 до {len(per_stage)}.",
            "Этапы и кандидаты:",
        ]
        for index, (segment, hits) in enumerate(per_stage, start=1):
            lines.append(
                f"\nЭтап {index}: phrase={segment.phrase!r}, suggested_duration_min={segment.duration_min}"
            )
            if not hits:
                lines.append("  (кандидатов нет)")
                continue
            for hit in hits:
                lines.append(
                    f"  - {hit['id']}: {hit['name_ru']} / {hit['name_en']} MET {hit['met_value']}"
                )
        return "\n".join(lines)

    def _picks(
        self,
        parsed: dict[str, Any],
        per_stage: list[tuple[Any, list[dict[str, Any]]]],
    ) -> dict[int, str]:
        raw = parsed.get("picks")
        if not isinstance(raw, list):
            return {}
        allowed = {
            index: {hit["id"] for hit in hits}
            for index, (_segment, hits) in enumerate(per_stage, start=1)
        }
        picked: dict[int, str] = {}
        for item in raw:
            if not isinstance(item, dict):
                continue
            try:
                stage = int(item.get("stage"))
            except (TypeError, ValueError):
                continue
            activity_id = str(item.get("source_activity_type_id") or "").strip()
            try:
                UUID(activity_id)
            except ValueError:
                continue
            if activity_id in allowed.get(stage, set()):
                picked[stage] = activity_id
        return picked
