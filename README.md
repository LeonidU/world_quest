# World Quest

Веб-приложение для интерактивных миров: игрок путешествует по миру, который пишет LLM, и встречает NPC, сгенерированных по ходу повествования.

Архитектура и план этапов: [World Quest — архитектура](https://claude.ai/artifact/NJtJrTBV4eWxbiEBagxsnx).

Сейчас готовы каркас (регистрация, сессии, Docker Compose, CI), готичная тема, экраны миров и **черновик игрового цикла с настоящей LLM**.

## Как устроен ход

Каждый ход игрока проходит через четыре роли LLM (провайдер и модель для каждой задаются в «Настройках»; роль без провайдера берёт настройки рассказчика):

1. **Режиссёр** получает мир, героя, спутников, недавнюю историю и действие игрока и возвращает JSON-план: что происходит, кто говорит, появляется ли новый персонаж.
2. **Генератор карточек NPC** пишет карточки новых персонажей. Правило: у каждого, кто в сцене заговорил или действует, есть карточка. Режиссёр обязан перечислить в `new_npcs` всех, кого приводит сам ход истории (позвали и он пришёл, откликнулся, вошёл), а если он назвал в репликах кого-то без карточки, код всё равно её создаёт (до `WQ_MAX_NEW_NPCS`, 3 за ход). Случайных незнакомцев добавляет бросок: шанс `WQ_ENCOUNTER_CHANCE` (0.3) после паузы `WQ_ENCOUNTER_COOLDOWN_TURNS` (3 хода).
3. **Голос NPC** пишет реплики выбранных персонажей (до двух за ход, параллельно).
4. **Рассказчик** собирает всё в текст и стримит его в браузер через SSE.
5. **Проверка новых лиц** (модель генератора карточек): после ответа рассказчика она ищет в тексте тех, кто говорил или действовал без карточки, и карточки создаются для них. Выключается `WQ_NPC_SCAN=false`.

Под каждым ответом есть свёрнутый блок «За кулисами» с планом режиссёра и репликами NPC, чтобы было видно, как работают роли. Промпты лежат в `backend/app/game/prompts.py`, цикл хода в `backend/app/game/engine.py`, адаптер провайдеров (OpenAI-совместимый и Anthropic) в `backend/app/llm/adapter.py`.

### Как подключить DeepSeek

«Настройки» → «+ DeepSeek» (адрес `https://api.deepseek.com`, модель `deepseek-flash` подставятся сами) → вставь ключ → «Проверить соединение» → «Сохранить». Ключ хранится на сервере зашифрованным (AES-256-GCM); ключ шифрования берётся из `WQ_SECRET_KEY` или генерируется при первом старте в томе `backend-data`.

### Как подключить локальную Ollama

«Настройки» → «+ Ollama». Ollama идёт через свой родной API (`/api/chat`), а не через OpenAI-совместимый: только так можно задать размер контекста (`num_ctx`) в каждом запросе, иначе на видеокарте меньше 24 ГБ Ollama даёт модели 4k токенов и молча обрезает описание мира. Ключ не нужен, список моделей подтягивается из `/api/tags`. Ответы режиссёра идут с `format: "json"`, размышления выключены (`think: false`), модель держится в памяти 30 минут.

- Через Docker адрес `http://host.docker.internal:11434` (в `docker-compose.yml` для этого есть `extra_hosts`). На Linux Ollama должна слушать не только 127.0.0.1: `sudo systemctl edit ollama.service` → `[Service]` `Environment="OLLAMA_HOST=0.0.0.0:11434"` → `sudo systemctl daemon-reload && sudo systemctl restart ollama`. Порт 11434 стоит закрыть файрволом от внешней сети.
- Без Docker адрес `http://localhost:11434`.
- Ожидание одного ответа ограничено `WQ_OLLAMA_TIMEOUT_SECONDS` (по умолчанию 600 с). Пока модель думает, сервер шлёт в поток пустые пинги, чтобы nginx и браузер не рвали соединение.

### Как подключить llama.cpp (llama-server)

«Настройки» → «+ llama.cpp». Чат идёт через OpenAI-совместимый `/v1` у llama-server, а проверка соединения через его собственные `/health` и `/props`: она показывает сборку и размер контекста. Ключ нужен, только если сервер запущен с `--api-key`. Ответы режиссёра идут с `response_format: json_object`, размышления выключены (`chat_template_kwargs.enable_thinking=false`, `reasoning_effort=none`).

- Запуск: `llama-server -m модель.gguf -c 16384 --host 0.0.0.0 --port 9931` (или `-hf автор/репозиторий:Q4_K_M`). `--host 0.0.0.0` нужен, чтобы сервер был виден из Docker; порт 9931 стоит закрыть файрволом от внешней сети.
- Порт задавай явно: с llama.cpp 0.7.0 (октябрь 2026) по умолчанию 9931, раньше был 8080, а 8080 занят самим World Quest. Если по адресу никого нет, а на другом из этих портов отвечает llama-server, проверка соединения это подскажет.
- Через Docker адрес `http://host.docker.internal:9931`, без Docker `http://localhost:9931`.
- Контекст задаётся только при запуске ключом `-c`. Если проверка показывает меньше 8k, World Quest предупредит.
- Несколько моделей: `llama-server --models-dir папка` (модели грузятся по запросу), их список появится в ролях.
- Ожидание одного ответа ограничено `WQ_LLAMACPP_TIMEOUT_SECONDS` (по умолчанию 600 с).

## Стек

| Часть | Технологии |
|---|---|
| Бэкенд (`backend/`) | Python 3.12+, FastAPI, Pydantic v2, SQLAlchemy 2 (async, asyncpg), Alembic, argon2id (pwdlib) |
| Фронтенд (`frontend/`) | Vite, React 19, TypeScript, React Router, TanStack Query, openapi-fetch |
| БД | PostgreSQL 16 с pgvector |
| Инструменты | uv, ruff, mypy, pytest; oxlint, Vitest, Testing Library |

## Запуск всего стека в Docker

```bash
docker compose up --build
```

Приложение откроется на http://localhost:8080. Миграции применяются автоматически при старте бэкенда.

## Локальная разработка

Нужны Python 3.12+, [uv](https://docs.astral.sh/uv/), Node 22 и PostgreSQL (можно поднять только БД: `docker compose up db`).

```bash
# Бэкенд: http://localhost:8000, документация API на /api/docs
cd backend
cp .env.example .env          # при необходимости поправь WQ_DATABASE_URL
uv sync
uv run alembic upgrade head
uv run uvicorn app.main:app --reload

# Фронтенд: http://localhost:5173, /api проксируется на :8000
cd frontend
npm install
npm run dev
```

## Тесты и проверки

```bash
# Бэкенд (нужна тестовая БД; по умолчанию worldquest_test у пользователя wq/wq)
cd backend
uv run pytest
uv run ruff check . && uv run ruff format --check . && uv run mypy app tests

# Фронтенд
cd frontend
npm test && npm run lint && npm run typecheck
```

Тестовую БД можно задать через `WQ_DATABASE_URL`. Тесты прогоняют настоящие миграции Alembic с нуля.

## Контракт API

Типы фронтенда генерируются из OpenAPI-схемы бэкенда. После изменения API:

```bash
cd backend && uv run python -m scripts.export_openapi   # пишет frontend/openapi.json
cd ../frontend && npm run gen:api                       # обновляет src/api/schema.d.ts
```

CI падает, если схема или типы устарели.

## Авторизация

- Пароли хешируются argon2id.
- Сессия хранится на сервере (таблица `auth_sessions`), в браузере только httpOnly cookie `wq_session` с `SameSite=Lax`. В БД лежит SHA-256 токена, а не сам токен.
- Выход удаляет сессию на сервере, старая cookie перестаёт работать.
- Неудачные входы ограничены: 10 попыток за 15 минут на пару IP и логин (в памяти процесса; при нескольких процессах бэкенда перенести в Redis).
- За HTTPS включи `WQ_COOKIE_SECURE=true`.
