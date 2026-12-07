import asyncio
import json
from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest
from httpx import AsyncClient
from sqlalchemy import select

from app.api.worlds import _with_keepalive
from app.db import SessionLocal
from app.game import llm_settings
from app.llm.adapter import LLM, ChatMessage, LLMError, normalize_base_url
from app.llm.ollama import OllamaClient
from app.models import UserSettings
from tests.test_auth import register

BASE = "http://host.docker.internal:11434"


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("http://host.docker.internal:11434/api/chat", BASE),
        ("host.docker.internal:11434/v1/chat/completions", BASE),
        ("192.168.1.5:11434/api", "http://192.168.1.5:11434"),
        ("http://localhost:11434/", "http://localhost:11434"),
    ],
)
def test_normalize_ollama(raw: str, expected: str) -> None:
    assert normalize_base_url("ollama", raw) == expected


def _llm(handler: Any, context_length: int | None = None) -> tuple[LLM, list[dict[str, Any]]]:
    seen: list[dict[str, Any]] = []

    def record(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content) if request.content else {}
        seen.append({"url": str(request.url), "body": body})
        response: httpx.Response = handler(request.url.path, body)
        return response

    llm = LLM("ollama", BASE + "/api/chat", "", "qwen4:8b", 0.7, context_length)
    assert llm._ollama is not None
    llm._ollama = OllamaClient(BASE, transport=httpx.MockTransport(record))
    return llm, seen


def _answer(content: str, reason: str = "stop") -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "model": "m",
            "message": {"role": "assistant", "content": content},
            "done": True,
            "done_reason": reason,
        },
    )


async def test_json_mode_context_and_no_thinking() -> None:
    llm, seen = _llm(lambda path, body: _answer('{"scene": "тьма"}'), context_length=32768)
    plan = await llm.complete_json("sys", [ChatMessage("user", "иду")])
    assert plan == {"scene": "тьма"}
    req = seen[0]
    assert req["url"] == BASE + "/api/chat"
    body = req["body"]
    assert body["format"] == "json"
    assert body["think"] is False
    assert body["stream"] is False
    assert body["keep_alive"] == "30m"
    assert body["options"] == {"temperature": 0.7, "num_predict": 1024, "num_ctx": 32768}
    assert body["messages"][0] == {"role": "system", "content": "sys"}


async def test_default_context_and_plain_text() -> None:
    llm, seen = _llm(lambda path, body: _answer("Ворота скрипят."))
    assert await llm.complete("sys", [ChatMessage("user", "иду")]) == "Ворота скрипят."
    assert "format" not in seen[0]["body"]
    assert seen[0]["body"]["options"]["num_ctx"] == 16384


async def test_retries_without_think_when_model_cannot() -> None:
    def handler(path: str, body: dict[str, Any]) -> httpx.Response:
        if "think" in body:
            return httpx.Response(400, json={"error": '"m" does not support thinking'})
        return _answer("ok")

    llm, seen = _llm(handler)
    assert await llm.complete("sys", [ChatMessage("user", "x")]) == "ok"
    assert len(seen) == 2 and "think" not in seen[1]["body"]


async def test_stream() -> None:
    lines = [
        {"message": {"role": "assistant", "content": "Свечи "}, "done": False},
        {"message": {"role": "assistant", "content": "гаснут."}, "done": False},
        {"message": {"role": "assistant", "content": ""}, "done": True, "done_reason": "stop"},
    ]
    payload = "\n".join(json.dumps(x, ensure_ascii=False) for x in lines) + "\n"
    llm, seen = _llm(lambda path, body: httpx.Response(200, text=payload))
    out = [t async for t in llm.stream("sys", [ChatMessage("user", "x")])]
    assert "".join(out) == "Свечи гаснут."
    assert seen[0]["body"]["stream"] is True


async def test_missing_model_is_explained() -> None:
    llm, _ = _llm(
        lambda path, body: httpx.Response(
            404, json={"error": "model 'qwen4:8b' not found, try pulling it first"}
        )
    )
    with pytest.raises(LLMError, match="ollama pull qwen4:8b"):
        await llm.complete("sys", [ChatMessage("user", "x")])


async def test_unreachable_explains_docker() -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    client = OllamaClient("http://localhost:11434", transport=httpx.MockTransport(refuse))
    with pytest.raises(Exception, match="host.docker.internal"):
        await client.list_models()
    client = OllamaClient(BASE, transport=httpx.MockTransport(refuse))
    with pytest.raises(Exception, match="OLLAMA_HOST"):
        await client.version()


async def test_list_models() -> None:
    tags = {"models": [{"name": "qwen4:8b", "model": "qwen4:8b"}, {"name": "gemma4:12b"}]}
    client = OllamaClient(
        BASE, transport=httpx.MockTransport(lambda r: httpx.Response(200, json=tags))
    )
    assert await client.list_models() == ["gemma4:12b", "qwen4:8b"]


async def test_settings_store_context_length(client: AsyncClient) -> None:
    await register(client)
    provider = {"id": "ol", "name": "Ollama", "kind": "ollama", "baseUrl": BASE + "/api"}
    body: dict[str, Any] = {
        "providers": [{**provider, "contextLength": 32768}],
        "roles": {"narrator": {"providerId": "ol", "model": "qwen4:8b", "temperature": 0.8}},
    }
    r = await client.put("/api/settings", json=body)
    assert r.status_code == 200, r.text
    out = r.json()["providers"][0]
    assert out["contextLength"] == 32768
    assert out["baseUrl"] == BASE
    assert out["apiKeyHint"] is None
    async with SessionLocal() as db:
        us = (await db.execute(select(UserSettings))).scalar_one()
        llm = llm_settings.llm_for(us, "director")
        assert llm.kind == "ollama" and llm.context_length == 32768

    body["providers"][0]["contextLength"] = 100
    assert (await client.put("/api/settings", json=body)).status_code == 422


async def test_keepalive_pings_while_silent() -> None:
    async def slow() -> AsyncIterator[str]:
        yield "a"
        await asyncio.sleep(0.25)
        yield "b"

    out = [x async for x in _with_keepalive(slow(), interval=0.1)]
    assert out[0] == "a" and out[-1] == "b"
    assert out.count(": ping\n\n") >= 1
