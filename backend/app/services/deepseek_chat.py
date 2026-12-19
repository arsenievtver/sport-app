"""DeepSeek chat client with native tool calls."""

from __future__ import annotations

import json
import logging
from typing import Any

import httpx

from app.core.config import settings
from app.services.llm_chat import LlmChatResult, LlmMessage, LlmToolCall, LlmToolSpec

logger = logging.getLogger(__name__)

DEEPSEEK_CHAT_URL = "https://api.deepseek.com/chat/completions"


class DeepSeekChatError(RuntimeError):
    pass


class DeepSeekChatClient:
    def is_configured(self) -> bool:
        return bool((settings.deepseek_api_key or "").strip())

    async def complete_chat(
        self,
        messages: list[LlmMessage],
        tools: list[LlmToolSpec] | None = None,
        *,
        temperature: float = 0.1,
        max_tokens: int = 1500,
        known_tool_names: set[str] | None = None,
    ) -> LlmChatResult:
        _ = known_tool_names
        key = (settings.deepseek_api_key or "").strip()
        if not key:
            raise DeepSeekChatError("DeepSeek не настроен: задайте DEEPSEEK_API_KEY")
        payload: dict[str, Any] = {
            "model": settings.deepseek_model or "deepseek-flash",
            "messages": [_to_openai_message(message) for message in messages],
            "temperature": temperature,
            "max_tokens": max_tokens,
            "thinking": {"type": "disabled"},
        }
        if tools:
            payload["tools"] = [
                {
                    "type": "function",
                    "function": {
                        "name": tool.name,
                        "description": tool.description,
                        "parameters": tool.parameters,
                    },
                }
                for tool in tools
            ]
            payload["tool_choice"] = "auto"
        try:
            async with httpx.AsyncClient(timeout=90.0) as client:
                response = await client.post(
                    DEEPSEEK_CHAT_URL,
                    headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
                    json=payload,
                )
        except httpx.HTTPError as exc:
            raise DeepSeekChatError(f"DeepSeek недоступен: {exc}") from exc
        if response.status_code >= 400:
            raise DeepSeekChatError(f"DeepSeek HTTP {response.status_code}: {response.text[:300]}")
        data = response.json()
        try:
            message = data["choices"][0]["message"]
        except (KeyError, IndexError, TypeError) as exc:
            raise DeepSeekChatError("DeepSeek: неожиданный формат ответа") from exc
        content = message.get("content")
        tool_calls: list[LlmToolCall] = []
        for raw in message.get("tool_calls") or []:
            parsed = _parse_tool_call(raw)
            if parsed is not None:
                tool_calls.append(parsed)
        text = content.strip() if isinstance(content, str) and content.strip() else None
        return LlmChatResult(content=text, tool_calls=tool_calls)


def _to_openai_message(message: LlmMessage) -> dict[str, Any]:
    if message.role == "tool":
        return {
            "role": "tool",
            "tool_call_id": message.tool_call_id or "",
            "content": message.content,
        }
    payload: dict[str, Any] = {"role": message.role, "content": message.content or ""}
    if message.tool_calls:
        payload["content"] = message.content or None
        payload["tool_calls"] = [
            {
                "id": call.id,
                "type": "function",
                "function": {
                    "name": call.name,
                    "arguments": json.dumps(call.arguments, ensure_ascii=False),
                },
            }
            for call in message.tool_calls
        ]
    return payload


def _parse_tool_call(raw: object) -> LlmToolCall | None:
    if not isinstance(raw, dict):
        return None
    function = raw.get("function") if isinstance(raw.get("function"), dict) else raw
    name = function.get("name") if isinstance(function, dict) else None
    if not isinstance(name, str) or not name:
        return None
    arguments = function.get("arguments") if isinstance(function, dict) else {}
    if isinstance(arguments, str):
        try:
            arguments = json.loads(arguments) if arguments.strip() else {}
        except json.JSONDecodeError:
            arguments = {}
    if not isinstance(arguments, dict):
        arguments = {}
    call_id = raw.get("id")
    return LlmToolCall(
        id=str(call_id) if call_id else name,
        name=name,
        arguments=arguments,
    )
