"""Playable session script shared by the athlete API and the local MCP."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal, Self
from uuid import UUID

from pydantic import BaseModel, Field, ValidationError, field_validator, model_validator


class GuidedWorkoutValidationError(ValueError):
    pass


class GuidedRound(BaseModel):
    cue: str = Field(min_length=1, max_length=200)
    midpoint_cue: str | None = Field(default=None, max_length=200)

    @field_validator("cue")
    @classmethod
    def strip_cue(cls, value: str) -> str:
        trimmed = value.strip()
        if not trimmed:
            raise ValueError("Нужна короткая фраза для наушников")
        return trimmed

    @field_validator("midpoint_cue")
    @classmethod
    def strip_midpoint(cls, value: str | None) -> str | None:
        if value is None:
            return None
        trimmed = value.strip()
        return trimmed or None


class GuidedSet(BaseModel):
    reps: int = Field(ge=1, le=500)
    load_kg: float | None = Field(default=None, ge=0, le=500)
    note: str | None = Field(default=None, max_length=200)

    @field_validator("load_kg")
    @classmethod
    def zero_load_is_empty(cls, value: float | None) -> float | None:
        if value is None or value == 0:
            return None
        return value

    @field_validator("note")
    @classmethod
    def strip_note(cls, value: str | None) -> str | None:
        if value is None:
            return None
        trimmed = value.strip()
        return trimmed or None


class GuidedBlock(BaseModel):
    kind: Literal["interval", "sets", "open"]
    title: str = Field(min_length=1, max_length=200)
    cue: str = Field(min_length=1, max_length=200)
    detail: str | None = Field(default=None, max_length=4000)
    work_sec: int | None = Field(default=None, ge=5, le=3600)
    rest_sec: int = Field(default=0, ge=0, le=900)
    rounds: list[GuidedRound] | None = None
    sets: list[GuidedSet] | None = None

    @field_validator("title", "cue")
    @classmethod
    def strip_required(cls, value: str) -> str:
        trimmed = value.strip()
        if not trimmed:
            raise ValueError("Пустое название или фраза")
        return trimmed

    @field_validator("detail")
    @classmethod
    def strip_detail(cls, value: str | None) -> str | None:
        if value is None:
            return None
        trimmed = value.strip()
        return trimmed or None

    @model_validator(mode="after")
    def check_kind(self) -> Self:
        if self.kind == "interval":
            if self.work_sec is None:
                raise ValueError("Для интервала укажите work_sec в секундах")
            if not self.rounds:
                raise ValueError("Для интервала нужен хотя бы один раунд")
            if len(self.rounds) > 30:
                raise ValueError("Не больше 30 раундов")
        elif self.kind == "sets":
            if not self.sets:
                raise ValueError("Для силовой нужен хотя бы один подход")
            if len(self.sets) > 20:
                raise ValueError("Не больше 20 подходов")
        return self

    def to_stored(self) -> dict[str, Any]:
        stored: dict[str, Any] = {
            "kind": self.kind,
            "title": self.title,
            "cue": self.cue,
            "rest_sec": self.rest_sec,
        }
        if self.detail:
            stored["detail"] = self.detail
        if self.kind == "interval":
            stored["work_sec"] = self.work_sec
            stored["rounds"] = [
                {"cue": rnd.cue, **({"midpoint_cue": rnd.midpoint_cue} if rnd.midpoint_cue else {})}
                for rnd in self.rounds or []
            ]
        elif self.kind == "sets":
            sets: list[dict[str, Any]] = []
            for item in self.sets or []:
                payload: dict[str, Any] = {"reps": item.reps}
                if item.load_kg is not None:
                    as_float = float(item.load_kg)
                    load = int(as_float) if as_float.is_integer() else round(as_float, 1)
                    payload["load_kg"] = load
                if item.note:
                    payload["note"] = item.note
                sets.append(payload)
            stored["sets"] = sets
        return stored


class GuidedWorkoutResponse(BaseModel):
    id: UUID
    title: str
    source_text: str | None = None
    blocks: list[GuidedBlock]
    created_at: datetime
    activity_type_id: UUID | None = None


class GuidedWorkoutDraftFromTextRequest(BaseModel):
    text: str = Field(min_length=8, max_length=8000)
    title: str | None = Field(default=None, max_length=200)


class GuidedWorkoutDraftResponse(BaseModel):
    title: str
    source_text: str
    blocks: list[GuidedBlock]
    warnings: list[str] = Field(default_factory=list)
    repaired: bool = False


class GuidedDraftChatMessage(BaseModel):
    role: Literal["user", "assistant"]
    text: str = Field(min_length=1, max_length=4000)


class GuidedDraftChatRequest(BaseModel):
    messages: list[GuidedDraftChatMessage] = Field(min_length=1, max_length=24)
    title: str | None = Field(default=None, max_length=200)


class GuidedDraftChatResponse(BaseModel):
    status: Literal["ask", "draft"]
    message: str | None = None
    draft: GuidedWorkoutDraftResponse | None = None


class CoachGuidedWorkoutAssignRequest(BaseModel):
    athlete_id: UUID
    title: str = Field(min_length=1, max_length=200)
    source_text: str | None = Field(default=None, max_length=8000)
    blocks: list[GuidedBlock] = Field(min_length=1, max_length=40)
    activity_type_id: UUID | None = None
    replace_existing: bool = False


class CoachGuidedScheduleActivity(BaseModel):
    activity_type_id: UUID
    activity_name: str
    guided_workout_id: UUID | None = None
    guided_title: str | None = None


class CoachGuidedWorkoutListItem(BaseModel):
    id: UUID
    athlete_id: UUID
    athlete_name: str
    title: str
    activity_type_id: UUID | None = None
    activity_name: str | None = None
    created_at: datetime


def parse_guided_blocks(raw: list[Any]) -> list[dict[str, Any]]:
    if not isinstance(raw, list) or len(raw) == 0:
        raise GuidedWorkoutValidationError("Нужен хотя бы один блок")
    if len(raw) > 40:
        raise GuidedWorkoutValidationError("Не больше 40 блоков")
    stored: list[dict[str, Any]] = []
    for index, item in enumerate(raw, start=1):
        try:
            block = item if isinstance(item, GuidedBlock) else GuidedBlock.model_validate(item)
            stored.append(block.to_stored())
        except GuidedWorkoutValidationError as exc:
            raise GuidedWorkoutValidationError(f"Блок {index}: {exc}") from exc
        except ValidationError as exc:
            message = str(exc.errors()[0]["msg"])
            raise GuidedWorkoutValidationError(f"Блок {index}: {message}") from exc
    return stored


def normalize_guided_workout(
    title: str,
    source_text: str | None,
    blocks: list[Any],
) -> tuple[str, str | None, list[dict[str, Any]]]:
    cleaned = title.strip()
    if not cleaned:
        raise GuidedWorkoutValidationError("Укажите название")
    if len(cleaned) > 200:
        raise GuidedWorkoutValidationError("Название длиннее 200 символов")
    text = (source_text or "").strip() or None
    if text is not None and len(text) > 8000:
        raise GuidedWorkoutValidationError("Текст тренера длиннее 8000 символов")
    return cleaned, text, parse_guided_blocks(blocks)
