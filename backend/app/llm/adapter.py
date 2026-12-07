"""Thin LLM adapter: one interface over OpenAI-compatible APIs and Anthropic.

OpenAI-compatible covers OpenAI, DeepSeek, OpenRouter, LM Studio and the like. Ollama has
its own kind: its native API lets us set the context window per request (see ollama.py).
llama.cpp (llama-server) has its own kind too: chat goes through its /v1 API, but it needs
a long timeout, thinking switched off and its own error texts (see llamacpp.py).
"""

import json
import re
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any, Literal
from urllib.parse import urlsplit

import anthropic
import httpx
import openai

from app.config import get_settings
from app.llm import llamacpp
from app.llm.ollama import DEFAULT_CONTEXT_LENGTH, OllamaClient, OllamaError

ProviderKind = Literal["openai-compatible", "anthropic", "ollama", "llamacpp"]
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


# People paste the full endpoint from provider docs; the SDKs add these paths themselves.
_OPENAI_SUFFIXES = ("/chat/completions", "/completions", "/responses", "/models")
_ANTHROPIC_SUFFIXES = ("/v1/messages", "/messages", "/v1/models", "/models", "/v1")
_OLLAMA_SUFFIXES = (*_OPENAI_SUFFIXES, "/api/chat", "/api/generate", "/api/tags", "/api", "/v1")
# llama-server is stored without /v1: its own /health and /props live at the root.
_LLAMACPP_SUFFIXES = (*_OPENAI_SUFFIXES, "/completion", "/health", "/props", "/v1")
_SUFFIXES: dict[str, tuple[str, ...]] = {
    "openai-compatible": _OPENAI_SUFFIXES,
    "anthropic": _ANTHROPIC_SUFFIXES,
    "ollama": _OLLAMA_SUFFIXES,
    "llamacpp": _LLAMACPP_SUFFIXES,
}
_LOCAL_KINDS = ("ollama", "llamacpp")


def normalize_base_url(kind: ProviderKind, url: str) -> str:
    """Turn whatever was pasted into the base URL the SDK expects.

    'https://openrouter.ai/api/v1/chat/completions' -> 'https://openrouter.ai/api/v1'.
    """
    url = url.strip().rstrip("/")
    if not url:
        return ""
    if "://" not in url:
        host = url.split("/", 1)[0].split(":", 1)[0].lower()
        local = host in ("localhost", "host.docker.internal") or host.startswith("127.")
        # A local Ollama or llama-server almost never has TLS, wherever it runs.
        url = ("http://" if local or kind in _LOCAL_KINDS else "https://") + url
    suffixes = _SUFFIXES[kind]
    changed = True
    while changed:
        changed = False
        for suffix in suffixes:
            if url.lower().endswith(suffix):
                url = url[: -len(suffix)].rstrip("/")
                changed = True
    return url


def is_openrouter(base_url: str) -> bool:
    host = (urlsplit(base_url).hostname or "").lower()
    return host == "openrouter.ai" or host.endswith(".openrouter.ai")


def _provider_message(exc: Exception) -> str:
    """The human part of a provider error, without the SDK's 'Error code: 400 - {...}' wrapper."""
    body = getattr(exc, "body", None)
    if isinstance(body, dict):
        err = body.get("error", body)
        if isinstance(err, dict) and isinstance(err.get("message"), str):
            return str(err["message"]).strip()
        if isinstance(err, str):
            return err.strip()
    return str(getattr(exc, "message", exc)).strip()


def _describe(exc: Exception, kind: ProviderKind = "openai-compatible", base_url: str = "") -> str:
    if kind == "llamacpp":
        if isinstance(exc, openai.APITimeoutError):
            return llamacpp.timeout_text(get_settings().llamacpp_timeout_seconds)
        if isinstance(exc, openai.APIConnectionError):
            return llamacpp.connect_hint(base_url)
    if isinstance(exc, openai.APIConnectionError | anthropic.APIConnectionError):
        return "не удалось соединиться с провайдером: проверь адрес API и интернет"
    if not isinstance(exc, openai.APIStatusError | anthropic.APIStatusError):
        return str(exc)[:300]
    status = exc.status_code
    detail = _provider_message(exc)
    if kind == "llamacpp":
        own = llamacpp.describe_status(status, detail)
        if own:
            return own[:400]
    if status == 401:
        text = "провайдер не принял ключ API (401): проверь ключ"
    elif status == 402:
        text = "на счёте у провайдера не хватает денег (402)"
    elif status == 403:
        text = f"провайдер отказал в доступе (403): {detail}"
    elif status == 404:
        text = (
            f"не найдено (404): {detail}. Проверь название модели и адрес API: "
            "нужен базовый адрес, например https://openrouter.ai/api/v1"
        )
    elif status == 429:
        text = "превышен лимит запросов (429), попробуй чуть позже"
    elif status == 400:
        text = f"провайдер отклонил запрос (400): {detail}"
    else:
        text = f"провайдер ответил ошибкой {status}: {detail}"
    return text[:400]


_API_ERRORS = (openai.OpenAIError, anthropic.AnthropicError)


class LLM:
    """One provider + model + temperature. Anthropic's newest models fix sampling
    themselves, so temperature is only sent to OpenAI-compatible APIs."""

    def __init__(
        self,
        kind: ProviderKind,
        base_url: str,
        api_key: str,
        model: str,
        temperature: float,
        context_length: int | None = None,
    ) -> None:
        base_url = normalize_base_url(kind, base_url)
        self.kind = kind
        self.base_url = base_url
        self.model = model
        self.temperature = temperature
        self.context_length = context_length or DEFAULT_CONTEXT_LENGTH
        self.openrouter = kind == "openai-compatible" and is_openrouter(base_url)
        timeout = get_settings().llm_timeout_seconds
        self._openai: openai.AsyncOpenAI | None = None
        self._anthropic: anthropic.AsyncAnthropic | None = None
        self._ollama: OllamaClient | None = None
        if kind == "ollama":
            self._ollama = OllamaClient(
                base_url, api_key, timeout=get_settings().ollama_timeout_seconds
            )
        elif kind == "anthropic":
            self._anthropic = anthropic.AsyncAnthropic(
                api_key=api_key, base_url=base_url or None, timeout=timeout, max_retries=1
            )
        elif kind == "llamacpp":
            # A local model can take minutes to load and to read a long prompt; only the
            # connection itself has a short timeout. No retries: a retry would queue a
            # second copy of the same slow request on the server.
            self._openai = openai.AsyncOpenAI(
                api_key=api_key or "no-key",
                base_url=base_url + "/v1",
                timeout=openai.Timeout(get_settings().llamacpp_timeout_seconds, connect=10.0),
                max_retries=0,
            )
        else:
            self._openai = openai.AsyncOpenAI(
                api_key=api_key or "none",
                base_url=base_url or None,
                timeout=timeout,
                max_retries=1,
                default_headers=_OPENROUTER_HEADERS if self.openrouter else None,
            )

    async def _openai_create(self, kwargs: dict[str, Any], optional: list[dict[str, Any]]) -> Any:
        """Create a chat completion, dropping optional extras one by one (last first)
        when the server rejects the request with 400: not every model behind an
        OpenAI-compatible API supports JSON mode or switching reasoning off."""
        assert self._openai is not None
        extras = list(optional)
        while True:
            merged = dict(kwargs)
            extra_body: dict[str, Any] = {}
            for extra in extras:
                for k, v in extra.items():
                    if k == "extra_body":
                        extra_body.update(v)
                    else:
                        merged[k] = v
            if extra_body:
                merged["extra_body"] = extra_body
            try:
                return await self._openai.chat.completions.create(**merged)
            except openai.BadRequestError:
                if not extras:
                    raise
                extras.pop()

    def _reasoning_off(self) -> list[dict[str, Any]]:
        # Reasoning shares max_tokens with the answer, and many OpenRouter models think
        # by default: the director's JSON would then come back empty. Narration does not
        # need it, so ask to skip it; models with mandatory reasoning reject this with 400
        # and are retried without it.
        if self.openrouter:
            return [{"extra_body": {"reasoning": {"effort": "none"}}}]
        if self.kind == "llamacpp":
            # enable_thinking is read by the chat templates of Qwen and the like;
            # reasoning_effort "none" is llama-server's own switch. Unknown to a template,
            # they are simply ignored.
            return [
                {
                    "extra_body": {
                        "chat_template_kwargs": {"enable_thinking": False},
                        "reasoning_effort": "none",
                    }
                }
            ]
        return []

    def _ollama_body(
        self, system: str, msgs: list[ChatMessage], max_tokens: int, *, json_mode: bool
    ) -> dict[str, Any]:
        return OllamaClient.body(
            self.model,
            [{"role": "system", "content": system}, *_as_dicts(msgs)],
            temperature=self.temperature,
            max_tokens=max_tokens,
            context_length=self.context_length,
            json_mode=json_mode,
            stream=False,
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
        if self._ollama is not None:
            try:
                return await self._ollama.chat(
                    self._ollama_body(system, msgs, max_tokens, json_mode=json_mode)
                )
            except OllamaError as exc:
                raise LLMError(str(exc)) from exc
        try:
            if self._anthropic is not None:
                resp = await self._anthropic.messages.create(
                    model=self.model,
                    system=system,
                    messages=_as_dicts(msgs),
                    max_tokens=max_tokens,
                )
                return "".join(b.text for b in resp.content if b.type == "text")
            kwargs: dict[str, Any] = {
                "model": self.model,
                "messages": [{"role": "system", "content": system}, *_as_dicts(msgs)],
                "max_tokens": max_tokens,
                "temperature": self.temperature,
            }
            optional = self._reasoning_off()
            if json_mode:
                # Dropped first if rejected: the prompt still asks for JSON. OpenRouter
                # silently ignores it for models without JSON mode.
                optional.append({"response_format": {"type": "json_object"}})
            r = await self._openai_create(kwargs, optional)
            if not r.choices:
                raise LLMError("провайдер вернул пустой ответ")
            choice = r.choices[0]
            content = choice.message.content or ""
            if not content.strip() and choice.finish_reason == "length":
                raise LLMError(
                    "модель исчерпала лимит токенов, не дописав ответ (часто так бывает "
                    "у «думающих» моделей). Попробуй другую модель"
                )
            return content
        except _API_ERRORS as exc:
            raise LLMError(_describe(exc, self.kind, self.base_url)) from exc

    async def complete_json(
        self, system: str, messages: list[ChatMessage], *, max_tokens: int = 1024
    ) -> dict[str, Any]:
        text = await self.complete(system, messages, max_tokens=max_tokens, json_mode=True)
        return parse_json_object(text)

    async def stream(
        self, system: str, messages: list[ChatMessage], *, max_tokens: int = 1500
    ) -> AsyncIterator[str]:
        msgs = _normalise(messages)
        if self._ollama is not None:
            try:
                async for text in self._ollama.chat_stream(
                    self._ollama_body(system, msgs, max_tokens, json_mode=False)
                ):
                    yield text
            except OllamaError as exc:
                raise LLMError(str(exc)) from exc
            return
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
            resp = await self._openai_create(
                {
                    "model": self.model,
                    "messages": [{"role": "system", "content": system}, *_as_dicts(msgs)],
                    "max_tokens": max_tokens,
                    "temperature": self.temperature,
                    "stream": True,
                },
                self._reasoning_off(),
            )
            got_text = False
            finish: str | None = None
            async for chunk in resp:
                if chunk.choices:
                    finish = chunk.choices[0].finish_reason or finish
                    if chunk.choices[0].delta.content:
                        got_text = True
                        yield chunk.choices[0].delta.content
            if not got_text and finish == "length":
                raise LLMError(
                    "модель исчерпала лимит токенов, не дописав ответ (часто так бывает "
                    "у «думающих» моделей). Попробуй другую модель"
                )
        except _API_ERRORS as exc:
            raise LLMError(_describe(exc, self.kind, self.base_url)) from exc


async def list_models(kind: ProviderKind, base_url: str, api_key: str) -> list[str]:
    timeout = 20.0
    base_url = normalize_base_url(kind, base_url)
    if kind == "ollama":
        try:
            return await OllamaClient(base_url, api_key, timeout=timeout).list_models()
        except OllamaError as exc:
            raise LLMError(str(exc)) from exc
    try:
        if kind == "anthropic":
            a = anthropic.AsyncAnthropic(
                api_key=api_key, base_url=base_url or None, timeout=timeout
            )
            return [m.id async for m in a.models.list(limit=100)]
        if kind == "llamacpp":
            o = openai.AsyncOpenAI(
                api_key=api_key or "no-key", base_url=base_url + "/v1", timeout=timeout
            )
            # One model in a single-model server; every known model in router mode.
            return [m.id async for m in o.models.list()]
        o = openai.AsyncOpenAI(
            api_key=api_key or "none", base_url=base_url or None, timeout=timeout
        )
        return sorted([m.id async for m in o.models.list()])
    except _API_ERRORS as exc:
        raise LLMError(_describe(exc, kind, base_url)) from exc


async def check_openrouter_key(base_url: str, api_key: str) -> str:
    """OpenRouter lists models without a key, so check the key separately.

    Returns a short note on the key, or raises LLMError."""
    if not api_key:
        raise LLMError("не указан ключ API")
    url = normalize_base_url("openai-compatible", base_url) + "/key"
    try:
        async with httpx.AsyncClient(timeout=20.0) as client:
            r = await client.get(url, headers={"Authorization": f"Bearer {api_key}"})
    except httpx.HTTPError as exc:
        raise LLMError(
            "не удалось соединиться с провайдером: проверь адрес API и интернет"
        ) from exc
    if r.status_code == 401:
        raise LLMError("провайдер не принял ключ API (401): проверь ключ")
    if r.status_code != 200:
        raise LLMError(f"провайдер ответил ошибкой {r.status_code} при проверке ключа")
    try:
        data = r.json().get("data") or {}
        remaining = data.get("limit_remaining")
    except (ValueError, AttributeError):
        remaining = None
    if isinstance(remaining, int | float):
        return f"ключ принят, остаток лимита ключа ${remaining:.2f}"
    return "ключ принят"


async def ollama_version(base_url: str, api_key: str) -> str:
    try:
        return await OllamaClient(
            normalize_base_url("ollama", base_url), api_key, timeout=20.0
        ).version()
    except OllamaError as exc:
        raise LLMError(str(exc)) from exc


async def llamacpp_info(base_url: str, api_key: str) -> llamacpp.ServerInfo:
    try:
        return await llamacpp.LlamaCppClient(
            normalize_base_url("llamacpp", base_url), api_key
        ).info()
    except llamacpp.LlamaCppError as exc:
        raise LLMError(str(exc)) from exc


_OPENROUTER_HEADERS = {"X-Title": "World Quest"}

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
