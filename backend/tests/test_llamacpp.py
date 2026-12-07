import json
from typing import Any

import httpx
import httpx2
import openai
import pytest

from app.llm.adapter import LLM, ChatMessage, LLMError, normalize_base_url
from app.llm.llamacpp import LlamaCppClient, LlamaCppError, context_note

BASE = "http://host.docker.internal:9931"


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("http://host.docker.internal:9931/v1/chat/completions", BASE),
        ("host.docker.internal:9931/v1", BASE),
        ("http://host.docker.internal:9931/health", BASE),
        ("192.168.1.5:8080", "http://192.168.1.5:8080"),
        ("http://localhost:9931/", "http://localhost:9931"),
    ],
)
def test_normalize_llamacpp(raw: str, expected: str) -> None:
    assert normalize_base_url("llamacpp", raw) == expected


def _llm(handler: Any) -> tuple[LLM, list[dict[str, Any]]]:
    seen: list[dict[str, Any]] = []

    def record(request: httpx2.Request) -> httpx2.Response:
        body = json.loads(request.content)
        seen.append({"url": str(request.url), "body": body})
        response: httpx2.Response = handler(body)
        return response

    llm = LLM("llamacpp", BASE + "/v1/chat/completions", "", "qwen4-8b-q4_k_m.gguf", 0.7)
    assert llm._openai is not None
    assert str(llm._openai.base_url).rstrip("/") == BASE + "/v1"
    llm._openai = openai.AsyncOpenAI(
        api_key="no-key",
        base_url=llm._openai.base_url,
        max_retries=0,
        http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(record)),
    )
    return llm, seen


def _ok(content: str) -> httpx2.Response:
    return httpx2.Response(
        200,
        json={
            "id": "x",
            "object": "chat.completion",
            "created": 0,
            "model": "m",
            "choices": [
                {
                    "index": 0,
                    "message": {"role": "assistant", "content": content},
                    "finish_reason": "stop",
                }
            ],
        },
    )


async def test_json_mode_and_thinking_off() -> None:
    llm, seen = _llm(lambda body: _ok('{"a": 1}'))
    assert await llm.complete_json("sys", [ChatMessage("user", "hi")]) == {"a": 1}
    body = seen[0]["body"]
    assert seen[0]["url"] == BASE + "/v1/chat/completions"
    assert body["response_format"] == {"type": "json_object"}
    assert body["chat_template_kwargs"] == {"enable_thinking": False}
    assert body["reasoning_effort"] == "none"


async def test_old_server_rejecting_extras_is_retried() -> None:
    def handler(body: dict[str, Any]) -> httpx2.Response:
        if "reasoning_effort" in body:
            return httpx2.Response(400, json={"error": {"code": 400, "message": "bad"}})
        return _ok("ok")

    llm, seen = _llm(handler)
    assert await llm.complete("sys", [ChatMessage("user", "hi")]) == "ok"
    assert len(seen) == 2


async def test_context_overflow_is_explained() -> None:
    message = "the request exceeds the available context size, try increasing it"
    llm, _ = _llm(
        lambda body: httpx2.Response(
            400,
            json={"error": {"code": 400, "message": message, "type": "exceed_context_size_error"}},
        )
    )
    with pytest.raises(LLMError, match="-c 16384"):
        await llm.complete("sys", [ChatMessage("user", "hi")])


async def test_unreachable_server_hint() -> None:
    def refuse(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError("refused", request=request)

    llm = LLM("llamacpp", BASE, "", "m", 0.7)
    llm._openai = openai.AsyncOpenAI(
        api_key="no-key",
        base_url=BASE + "/v1",
        max_retries=0,
        http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(refuse)),
    )
    with pytest.raises(LLMError, match="--host 0.0.0.0"):
        await llm.complete("sys", [ChatMessage("user", "hi")])


def _server(routes: dict[str, httpx.Response]) -> httpx.MockTransport:
    def handle(request: httpx.Request) -> httpx.Response:
        key = f"{request.url.port}{request.url.path}"
        if key not in routes:
            raise httpx.ConnectError("refused", request=request)
        return routes[key]

    return httpx.MockTransport(handle)


async def test_info_reads_context_and_model() -> None:
    props = {
        "default_generation_settings": {"n_ctx": 16384},
        "model_path": "/models/qwen4-8b-q4_k_m.gguf",
        "build_info": "b10240-abc",
    }
    transport = _server(
        {
            "9931/health": httpx.Response(200, json={"status": "ok"}),
            "9931/props": httpx.Response(200, json=props),
        }
    )
    info = await LlamaCppClient(BASE, transport=transport).info()
    assert info.n_ctx == 16384
    assert info.model == "qwen4-8b-q4_k_m.gguf"
    assert info.build == "b10240-abc"


async def test_info_while_loading() -> None:
    loading = {"error": {"code": 503, "message": "Loading model", "type": "unavailable_error"}}
    transport = _server({"9931/health": httpx.Response(503, json=loading)})
    with pytest.raises(LlamaCppError, match="загружает модель"):
        await LlamaCppClient(BASE, transport=transport).info()


async def test_suggests_the_other_default_port() -> None:
    transport = _server({"8080/health": httpx.Response(200, json={"status": "ok"})})
    with pytest.raises(LlamaCppError, match="http://host.docker.internal:8080"):
        await LlamaCppClient(BASE, transport=transport).info()


async def test_ignores_world_quest_itself_on_8080() -> None:
    # With Docker, port 8080 of the host is World Quest's own web page.
    transport = _server({"8080/health": httpx.Response(200, text="<!doctype html>")})
    with pytest.raises(LlamaCppError, match="--host 0.0.0.0") as info:
        await LlamaCppClient(BASE, transport=transport).info()
    assert "8080 отвечает" not in str(info.value)


def test_context_note() -> None:
    assert "-c 16384" in context_note(4096)
    assert context_note(32768) == ", контекст 32768 токенов"
    assert context_note(None) == ""
