"""Thin LLM adapter: one interface over OpenAI-compatible APIs and Anthropic.

OpenAI-compatible covers OpenAI, DeepSeek, OpenRouter, Ollama, LM Studio and the like.
"""

import json
import re
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any, Literal

import anthropic
import openai

from app.config import get_settings

ProviderKind = Literal["openai-compatible", "anthropic"]
Role = Literal["user", "assistant"]


@dataclass(frozen=True)
class ChatMessage:
    role: Role
    content: str


class LLMError(Exception):
    """A provider call failed; the message is safe to show to the user."""


def _normalise(messages: list[ChatMessage]) -> list[ChatMessage]:
    """Merge consecutive same-role turns and make sure the chat starts with the user.

    Anthropic requires strict alternation; OpenAI-compatible servers are happier with it too.
    """
    out: list[ChatMessage] = []
    for m in messages:
        if not m.content.strip():
            continue
        if out and out[-1].role == m.role:
            out[-1] = ChatMessage(m.role, out[-1].content + "\n\n" + m.content)
        else:
            out.append(m)
    if not out or out[0].role != "user":
        out.insert(0, ChatMessage("user", "(Начало истории.)"))
    return out


def _as_dicts(messages: list[ChatMessage]) -> list[Any]:
    return [{"role": m.role, "content": m.content} for m in messages]


def _describe(exc: Exception) -> str:
    if isinstance(exc, openai.AuthenticationError | anthropic.AuthenticationError):
        return "провайдер не принял ключ API"
    if isinstance(exc, openai.NotFoundError | anthropic.NotFoundError):
        return "модель или адрес API не найдены"
    if isinstance(exc, openai.RateLimitError | anthropic.RateLimitError):
        return "превышен лимит запросов или закончился баланс"
    if isinstance(exc, openai.APIConnectionError | anthropic.APIConnectionError):
        return "не удалось соединиться с провайдером"
    if isinstance(exc, openai.APIStatusError | anthropic.APIStatusError):
        return f"провайдер ответил ошибкой {exc.status_code}: {exc.message}"[:300]
    return str(exc)[:300]


_API_ERRORS = (openai.OpenAIError, anthropic.AnthropicError)


class LLM:
    """One provider + model + temperature. Anthropic's newest models fix sampling
    themselves, so temperature is only sent to OpenAI-compatible APIs."""

    def __init__(
        self, kind: ProviderKind, base_url: str, api_key: str, model: str, temperature: float
    ) -> None:
        self.kind = kind
        self.model = model
        self.temperature = temperature
        timeout = get_settings().llm_timeout_seconds
        self._openai: openai.AsyncOpenAI | None = None
        self._anthropic: anthropic.AsyncAnthropic | None = None
        if kind == "anthropic":
            self._anthropic = anthropic.AsyncAnthropic(
                api_key=api_key, base_url=base_url or None, timeout=timeout, max_retries=1
            )
        else:
            self._openai = openai.AsyncOpenAI(
                api_key=api_key or "none", base_url=base_url or None, timeout=timeout, max_retries=1
            )

    async def complete(
        self,
        system: str,
        messages: list[ChatMessage],
        *,
        max_tokens: int = 1024,
        json_mode: bool = False,
    ) -> str:
        msgs = _normalise(messages)
        try:
            if self._anthropic is not None:
                resp = await self._anthropic.messages.create(
                    model=self.model,
                    system=system,
                    messages=_as_dicts(msgs),
                    max_tokens=max_tokens,
                )
                return "".join(b.text for b in resp.content if b.type == "text")
            assert self._openai is not None
            kwargs: dict[str, Any] = {
                "model": self.model,
                "messages": [{"role": "system", "content": system}, *_as_dicts(msgs)],
                "max_tokens": max_tokens,
                "temperature": self.temperature,
            }
            if json_mode:
                try:
                    r = await self._openai.chat.completions.create(
                        **kwargs, response_format={"type": "json_object"}
                    )
                    return r.choices[0].message.content or ""
                except openai.BadRequestError:
                    pass  # server without JSON mode: the prompt still asks for JSON
            r = await self._openai.chat.completions.create(**kwargs)
            return r.choices[0].message.content or ""
        except _API_ERRORS as exc:
            raise LLMError(_describe(exc)) from exc

    async def complete_json(
        self, system: str, messages: list[ChatMessage], *, max_tokens: int = 1024
    ) -> dict[str, Any]:
        text = await self.complete(system, messages, max_tokens=max_tokens, json_mode=True)
        return parse_json_object(text)

    async def stream(
        self, system: str, messages: list[ChatMessage], *, max_tokens: int = 1500
    ) -> AsyncIterator[str]:
        msgs = _normalise(messages)
        try:
            if self._anthropic is not None:
                async with self._anthropic.messages.stream(
                    model=self.model,
                    system=system,
                    messages=_as_dicts(msgs),
                    max_tokens=max_tokens,
                ) as s:
                    async for text in s.text_stream:
                        yield text
                return
            assert self._openai is not None
            resp = await self._openai.chat.completions.create(
                model=self.model,
                messages=[{"role": "system", "content": system}, *_as_dicts(msgs)],
                max_tokens=max_tokens,
                temperature=self.temperature,
                stream=True,
            )
            async for chunk in resp:
                if chunk.choices and chunk.choices[0].delta.content:
                    yield chunk.choices[0].delta.content
        except _API_ERRORS as exc:
            raise LLMError(_describe(exc)) from exc


async def list_models(kind: ProviderKind, base_url: str, api_key: str) -> list[str]:
    timeout = 20.0
    try:
        if kind == "anthropic":
            a = anthropic.AsyncAnthropic(
                api_key=api_key, base_url=base_url or None, timeout=timeout
            )
            return [m.id async for m in a.models.list(limit=100)]
        o = openai.AsyncOpenAI(
            api_key=api_key or "none", base_url=base_url or None, timeout=timeout
        )
        return sorted([m.id async for m in o.models.list()])
    except _API_ERRORS as exc:
        raise LLMError(_describe(exc)) from exc


_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$", re.MULTILINE)


def parse_json_object(text: str) -> dict[str, Any]:
    """Pull a JSON object out of a model answer, tolerating code fences and chatter."""
    cleaned = _FENCE.sub("", text.strip())
    start, end = cleaned.find("{"), cleaned.rfind("}")
    if start < 0 or end <= start:
        raise LLMError("модель не вернула JSON")
    try:
        value = json.loads(cleaned[start : end + 1])
    except json.JSONDecodeError as exc:
        raise LLMError("модель вернула испорченный JSON") from exc
    if not isinstance(value, dict):
        raise LLMError("модель вернула не объект JSON")
    return value
