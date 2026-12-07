"""Ollama through its native API (/api/chat, /api/tags, /api/version).

The OpenAI-compatible endpoint of Ollama cannot set the context window per request, and
Ollama's default window is small on ordinary GPUs (4k tokens under 24 GiB of VRAM): the
world description and chronicle would be cut off silently. The native API takes
options.num_ctx with every request, so the window is a provider setting here.
"""

import json
from collections.abc import AsyncIterator
from typing import Any
from urllib.parse import urlsplit

import httpx

# Keep the model in memory between turns: loading a big model takes a while, and the
# player can easily think longer than Ollama's default five minutes.
KEEP_ALIVE = "30m"
DEFAULT_CONTEXT_LENGTH = 16384
DEFAULT_BASE_URL = "http://host.docker.internal:11434"


class OllamaError(Exception):
    """A readable message about a failed Ollama call."""


def _connect_hint(base_url: str) -> str:
    host = (urlsplit(base_url).hostname or "").lower()
    text = f"не удалось достучаться до Ollama по адресу {base_url}. Проверь, что она запущена"
    if host in ("localhost", "127.0.0.1", "::1"):
        text += (
            ". Если World Quest работает в Docker, localhost внутри контейнера — это сам "
            "контейнер: укажи http://host.docker.internal:11434"
        )
    elif host == "host.docker.internal":
        text += (
            " и слушает не только 127.0.0.1: на Linux задай OLLAMA_HOST=0.0.0.0:11434 "
            "и перезапусти Ollama"
        )
    return text


def _error_text(r: httpx.Response) -> str:
    try:
        body = r.json()
    except ValueError:
        return r.text.strip()[:300]
    if isinstance(body, dict) and isinstance(body.get("error"), str):
        return str(body["error"]).strip()
    return r.text.strip()[:300]


def _describe_status(status: int, detail: str, model: str = "") -> str:
    low = detail.lower()
    if status == 404 and "not found" in low:
        if model:
            return (
                f"в Ollama нет модели «{model}»: скачай её командой ollama pull {model} "
                "или выбери другую в настройках"
            )
        return f"не найдено (404): {detail}. Адрес нужен базовый, например {DEFAULT_BASE_URL}"
    if status == 401:
        return "Ollama не приняла ключ API (401)"
    if "memory" in low:
        return (
            f"Ollama не хватает памяти для модели: {detail}. Возьми модель поменьше "
            "или уменьши контекст в настройках провайдера"
        )
    return f"Ollama ответила ошибкой {status}: {detail}"[:400]


def _think_rejected(status: int, body: dict[str, Any], detail: str) -> bool:
    return status == 400 and "think" in body and "think" in detail.lower()


class OllamaClient:
    def __init__(
        self,
        base_url: str,
        api_key: str = "",
        *,
        timeout: float = 600.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        # Local models can take minutes to load and to read a long prompt, so only the
        # connection itself has a short timeout.
        self._timeout = httpx.Timeout(timeout, connect=10.0)
        self._headers = headers
        self._transport = transport
        self.timeout = timeout

    def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            base_url=self.base_url,
            headers=self._headers,
            timeout=self._timeout,
            transport=self._transport,
        )

    def _wrap(self, exc: httpx.HTTPError) -> OllamaError:
        if isinstance(exc, httpx.TimeoutException) and not isinstance(exc, httpx.ConnectTimeout):
            return OllamaError(
                f"Ollama не ответила за {int(self.timeout)} с. Локальная модель может быть "
                "слишком большой для этой машины; попробуй модель поменьше"
            )
        return OllamaError(_connect_hint(self.base_url))

    # ---------- service calls ----------

    async def version(self) -> str:
        try:
            async with self._client() as c:
                r = await c.get("/api/version")
        except httpx.HTTPError as exc:
            raise self._wrap(exc) from exc
        if r.status_code != 200:
            raise OllamaError(_describe_status(r.status_code, _error_text(r)))
        try:
            return str(r.json().get("version", ""))
        except (ValueError, AttributeError) as exc:
            raise OllamaError(
                f"по адресу {self.base_url} отвечает не Ollama: проверь адрес и порт"
            ) from exc

    async def list_models(self) -> list[str]:
        try:
            async with self._client() as c:
                r = await c.get("/api/tags")
        except httpx.HTTPError as exc:
            raise self._wrap(exc) from exc
        if r.status_code != 200:
            raise OllamaError(_describe_status(r.status_code, _error_text(r)))
        try:
            models = r.json().get("models") or []
            return sorted(str(m.get("name") or m.get("model")) for m in models)
        except (ValueError, AttributeError) as exc:
            raise OllamaError(
                f"по адресу {self.base_url} отвечает не Ollama: проверь адрес и порт"
            ) from exc

    # ---------- chat ----------

    @staticmethod
    def body(
        model: str,
        messages: list[dict[str, str]],
        *,
        temperature: float,
        max_tokens: int,
        context_length: int,
        json_mode: bool,
        stream: bool,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "stream": stream,
            "keep_alive": KEEP_ALIVE,
            "options": {
                "temperature": temperature,
                "num_predict": max_tokens,
                "num_ctx": context_length,
            },
            # Thinking eats num_predict and slows a local model down a lot; the story does
            # not need it. Models that cannot switch it off reject this and are retried.
            "think": False,
        }
        if json_mode:
            # Ollama constrains the output to valid JSON with a grammar, which small local
            # models need: on their own they often break the director's plan.
            body["format"] = "json"
        return body

    async def chat(self, body: dict[str, Any]) -> str:
        data = await self._post_json(body)
        content = str((data.get("message") or {}).get("content") or "")
        if not content.strip() and data.get("done_reason") == "length":
            raise OllamaError(
                "модель исчерпала лимит токенов, не дописав ответ. Попробуй другую модель"
            )
        return content

    async def _post_json(self, body: dict[str, Any]) -> dict[str, Any]:
        body = {**body, "stream": False}
        async with self._client() as c:
            while True:
                try:
                    r = await c.post("/api/chat", json=body)
                except httpx.HTTPError as exc:
                    raise self._wrap(exc) from exc
                if _think_rejected(r.status_code, body, _error_text(r)):
                    body = {k: v for k, v in body.items() if k != "think"}
                    continue
                if r.status_code != 200:
                    raise OllamaError(
                        _describe_status(r.status_code, _error_text(r), body["model"])
                    )
                data = r.json()
                if isinstance(data, dict) and data.get("error"):
                    raise OllamaError(f"Ollama: {data['error']}")
                return data if isinstance(data, dict) else {}

    async def chat_stream(self, body: dict[str, Any]) -> AsyncIterator[str]:
        body = {**body, "stream": True}
        got_text = False
        done_reason = None
        async with self._client() as c:
            while True:
                try:
                    async with c.stream("POST", "/api/chat", json=body) as r:
                        if r.status_code != 200:
                            await r.aread()
                            detail = _error_text(r)
                            if _think_rejected(r.status_code, body, detail):
                                body = {k: v for k, v in body.items() if k != "think"}
                                continue
                            raise OllamaError(
                                _describe_status(r.status_code, detail, body["model"])
                            )
                        async for line in r.aiter_lines():
                            if not line.strip():
                                continue
                            try:
                                chunk = json.loads(line)
                            except ValueError:
                                continue
                            if chunk.get("error"):
                                raise OllamaError(f"Ollama: {chunk['error']}")
                            text = (chunk.get("message") or {}).get("content") or ""
                            if text:
                                got_text = True
                                yield text
                            if chunk.get("done"):
                                done_reason = chunk.get("done_reason")
                    break
                except httpx.HTTPError as exc:
                    raise self._wrap(exc) from exc
        if not got_text and done_reason == "length":
            raise OllamaError(
                "модель исчерпала лимит токенов, не дописав ответ. Попробуй другую модель"
            )
