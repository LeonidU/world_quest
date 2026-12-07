"""llama.cpp's own server (llama-server).

Chat goes through its OpenAI-compatible /v1 API (see adapter.py): it takes response_format
for JSON and chat_template_kwargs to switch thinking off. The service endpoints here are
llama.cpp's own: /health (503 while the model loads) and /props (the context window,
which llama-server fixes at start with -c and cannot change per request).

The default port is 9931 since llama.cpp 0.7.0 (October 2026); older builds use 8080.
"""

from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit, urlunsplit

import httpx

DEFAULT_PORT = 9931
OLD_DEFAULT_PORT = 8080
DEFAULT_BASE_URL = f"http://host.docker.internal:{DEFAULT_PORT}"
# Below this the world description, cards and chronicle do not fit in one prompt.
MIN_GOOD_CONTEXT = 8192


class LlamaCppError(Exception):
    """A readable message about a failed llama-server call."""


@dataclass(frozen=True)
class ServerInfo:
    n_ctx: int | None
    model: str
    build: str


def connect_hint(base_url: str) -> str:
    parts = urlsplit(base_url)
    host = (parts.hostname or "").lower()
    text = f"не удалось достучаться до llama-server по адресу {base_url}. Проверь, что он запущен"
    if host in ("localhost", "127.0.0.1", "::1"):
        text += (
            ". Если World Quest работает в Docker, localhost внутри контейнера — это сам "
            f"контейнер: укажи http://host.docker.internal:{parts.port or DEFAULT_PORT}"
        )
    elif host == "host.docker.internal":
        text += (
            " с ключом --host 0.0.0.0 (по умолчанию он слушает только 127.0.0.1, "
            "и из Docker его не видно)"
        )
    text += (
        f". Порт по умолчанию {DEFAULT_PORT} в новых сборках и {OLD_DEFAULT_PORT} в старых; "
        "проще всего задать его явно ключом --port"
    )
    return text


def timeout_text(seconds: float) -> str:
    return (
        f"llama-server не ответил за {int(seconds)} с. Модель может быть слишком большой "
        "для этой машины; попробуй модель поменьше или квантизацию полегче"
    )


def describe_status(status: int, detail: str) -> str | None:
    """Messages for llama-server's own errors; None means 'use the generic text'."""
    low = detail.lower()
    if status == 503 and "loading" in low:
        return "llama-server ещё загружает модель, подожди немного и попробуй снова"
    if "context" in low and ("exceed" in low or "size" in low):
        return (
            "запрос не поместился в контекст llama-server. Перезапусти его с окном побольше, "
            "например -c 16384"
        )
    if status == 401:
        return "llama-server не принял ключ API (401): проверь значение --api-key"
    return None


def _other_port_url(base_url: str) -> str | None:
    parts = urlsplit(base_url)
    port = parts.port
    if port not in (DEFAULT_PORT, OLD_DEFAULT_PORT) or not parts.hostname:
        return None
    other = OLD_DEFAULT_PORT if port == DEFAULT_PORT else DEFAULT_PORT
    netloc = parts.netloc.rsplit(":", 1)[0] + f":{other}"
    return urlunsplit((parts.scheme, netloc, "", "", ""))


def _is_llama_health(r: httpx.Response) -> bool:
    """True only for llama-server's own /health answer, not for any web page on that port
    (with Docker, port 8080 of the host is usually World Quest itself)."""
    try:
        body = r.json()
    except ValueError:
        return False
    if not isinstance(body, dict):
        return False
    if r.status_code == 200:
        return body.get("status") == "ok"
    err = body.get("error")
    return r.status_code == 503 and isinstance(err, dict) and err.get("type") == "unavailable_error"


class LlamaCppClient:
    def __init__(
        self,
        base_url: str,
        api_key: str = "",
        *,
        timeout: float = 20.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self._headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        self._timeout = httpx.Timeout(timeout, connect=5.0)
        self._transport = transport

    def _client(self, base_url: str | None = None) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            base_url=base_url or self.base_url,
            headers=self._headers,
            timeout=self._timeout,
            transport=self._transport,
        )

    async def info(self) -> ServerInfo:
        """Checks /health, then reads /props. Raises LlamaCppError with a readable text."""
        try:
            async with self._client() as c:
                health = await c.get("/health")
                if health.status_code == 503:
                    raise LlamaCppError(
                        "llama-server на связи, но ещё загружает модель: подожди и проверь снова"
                    )
                if not _is_llama_health(health):
                    raise LlamaCppError(
                        f"по адресу {self.base_url} отвечает не llama-server "
                        f"(/health вернул {health.status_code}). Проверь порт"
                    )
                props = await c.get("/props")
        except httpx.HTTPError as exc:
            raise LlamaCppError(await self._connect_failure()) from exc
        return _parse_props(props)

    async def _connect_failure(self) -> str:
        """Tells the user when llama-server answers on the other default port."""
        text = connect_hint(self.base_url)
        other = _other_port_url(self.base_url)
        if other is None:
            return text
        try:
            async with self._client(other) as c:
                r = await c.get("/health")
        except httpx.HTTPError:
            return text
        if _is_llama_health(r):
            return (
                f"по адресу {self.base_url} никого нет, а на {other} отвечает llama-server: "
                f"поменяй адрес на {other}"
            )
        return text


def _parse_props(r: httpx.Response) -> ServerInfo:
    # /props needs the key when --api-key is set; it is optional for us, so a refusal there
    # is reported but anything else unexpected just leaves the details blank.
    if r.status_code == 401:
        raise LlamaCppError("llama-server не принял ключ API (401): проверь значение --api-key")
    body: Any = {}
    if r.status_code == 200:
        try:
            body = r.json()
        except ValueError:
            body = {}
    if not isinstance(body, dict):
        body = {}
    settings = body.get("default_generation_settings")
    n_ctx = settings.get("n_ctx") if isinstance(settings, dict) else None
    if not isinstance(n_ctx, int):
        n_ctx = body.get("n_ctx") if isinstance(body.get("n_ctx"), int) else None
    model = body.get("model_alias") or body.get("model_path") or ""
    build = body.get("build_info") or ""
    return ServerInfo(
        n_ctx=n_ctx if isinstance(n_ctx, int) and n_ctx > 0 else None,
        model=str(model).replace("\\", "/").rsplit("/", 1)[-1],
        build=str(build),
    )


def context_note(n_ctx: int | None) -> str:
    if n_ctx is None:
        return ""
    if n_ctx < MIN_GOOD_CONTEXT:
        return (
            f", но контекст всего {n_ctx} токенов: описание мира и летопись не поместятся. "
            "Перезапусти llama-server с -c 16384; если -c уже стоит, а цифра меньше, "
            "добавь -np 1: контекст делится между параллельными слотами"
        )
    return f", контекст {n_ctx} токенов"
