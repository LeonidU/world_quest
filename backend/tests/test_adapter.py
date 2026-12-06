import json
from typing import Any

import httpx2 as httpx
import openai
import pytest

from app.llm.adapter import LLM, ChatMessage, LLMError, is_openrouter, normalize_base_url

OR = "https://openrouter.ai/api/v1"


@pytest.mark.parametrize(
    ("kind", "raw", "expected"),
    [
        ("openai-compatible", "https://openrouter.ai/api/v1/chat/completions", OR),
        ("openai-compatible", " https://openrouter.ai/api/v1/ ", OR),
        ("openai-compatible", "openrouter.ai/api/v1/models", OR),
        ("openai-compatible", "https://api.deepseek.com", "https://api.deepseek.com"),
        ("openai-compatible", "localhost:1234/v1/chat/completions", "http://localhost:1234/v1"),
        ("anthropic", "https://api.anthropic.com/v1/messages", "https://api.anthropic.com"),
        ("openai-compatible", "", ""),
    ],
)
def test_normalize_base_url(kind: Any, raw: str, expected: str) -> None:
    assert normalize_base_url(kind, raw) == expected


def test_is_openrouter() -> None:
    assert is_openrouter(OR)
    assert not is_openrouter("https://api.deepseek.com")
    assert not is_openrouter("https://openrouter.ai.evil.example/api/v1")


def _llm(base_url: str, handler: Any) -> tuple[LLM, list[dict[str, Any]]]:
    seen: list[dict[str, Any]] = []

    def record(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        seen.append({"url": str(request.url), "body": body, "headers": dict(request.headers)})
        response: httpx.Response = handler(body)
        return response

    llm = LLM("openai-compatible", base_url, "sk-test", "qwen/qwen4-35b-a3b", 0.7)
    assert llm._openai is not None
    llm._openai = openai.AsyncOpenAI(
        api_key="sk-test",
        base_url=llm._openai.base_url,
        default_headers={"X-Title": "World Quest"} if llm.openrouter else None,
        max_retries=0,
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(record)),
    )
    return llm, seen


def _ok(content: str, finish: str = "stop") -> httpx.Response:
    return httpx.Response(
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
                    "finish_reason": finish,
                }
            ],
        },
    )


def _err(status: int, message: str) -> httpx.Response:
    return httpx.Response(status, json={"error": {"code": status, "message": message}})


async def test_openrouter_full_path_and_reasoning_off() -> None:
    llm, seen = _llm(OR + "/chat/completions", lambda body: _ok('{"a": 1}'))
    assert await llm.complete_json("sys", [ChatMessage("user", "hi")]) == {"a": 1}
    assert seen[0]["url"] == OR + "/chat/completions"
    assert seen[0]["body"]["reasoning"] == {"effort": "none"}
    assert seen[0]["body"]["response_format"] == {"type": "json_object"}


async def test_degrades_json_mode_then_reasoning() -> None:
    def handler(body: dict[str, Any]) -> httpx.Response:
        if "response_format" in body or "reasoning" in body:
            return _err(400, "unsupported parameter")
        return _ok('Вот: {"a": 2}')

    llm, seen = _llm(OR, handler)
    assert await llm.complete_json("sys", [ChatMessage("user", "hi")]) == {"a": 2}
    assert len(seen) == 3
    assert "reasoning" in seen[1]["body"] and "response_format" not in seen[1]["body"]


async def test_no_reasoning_param_for_other_providers() -> None:
    llm, seen = _llm("https://api.deepseek.com", lambda body: _ok("ok"))
    assert await llm.complete("sys", [ChatMessage("user", "hi")]) == "ok"
    assert "reasoning" not in seen[0]["body"]


async def test_empty_answer_cut_by_length() -> None:
    llm, _ = _llm(OR, lambda body: _ok("", finish="length"))
    with pytest.raises(LLMError, match="лимит токенов"):
        await llm.complete("sys", [ChatMessage("user", "hi")])


@pytest.mark.parametrize(
    ("status", "message", "expected"),
    [
        (401, "No auth credentials found", "не принял ключ"),
        (402, "Insufficient credits", "не хватает денег"),
        (400, "qwen/nope is not a valid model ID", "qwen/nope is not a valid model ID"),
        (404, "No endpoints found", "No endpoints found"),
    ],
)
async def test_readable_errors(status: int, message: str, expected: str) -> None:
    llm, _ = _llm(OR, lambda body: _err(status, message))
    with pytest.raises(LLMError, match=expected) as info:
        await llm.complete("sys", [ChatMessage("user", "hi")])
    assert "Error code" not in str(info.value)
