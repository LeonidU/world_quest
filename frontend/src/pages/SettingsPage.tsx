import { useEffect, useState, type FormEvent } from "react";
import {
  DEFAULT_OLLAMA_CONTEXT,
  KIND_LABELS,
  isLocalKind,
  newId,
  OLLAMA_CONTEXT_CHOICES,
  PROVIDER_PRESETS,
  testProvider,
} from "../game/api";
import { useSaveSettings, useSettings } from "../game/hooks";
import {
  ROLE_KEYS,
  type ConnectionCheck,
  type ProviderInput,
  type ProviderKind,
  type RoleBinding,
  type RoleKey,
  type Settings,
} from "../game/types";
import { AppShell, Ornament, Panel } from "../ui";

const ROLES: Record<RoleKey, { title: string; text: string }> = {
  narrator: {
    title: "Рассказчик",
    text: "Пишет сам текст истории: сцены, последствия поступков, вплетает реплики персонажей. Обязательная роль.",
  },
  director: {
    title: "Режиссёр",
    text: "Перед каждым ответом решает, что произойдёт, кто заговорит и как появится новый персонаж. Отвечает JSON-планом.",
  },
  npc_voice: { title: "Голос NPC", text: "Говорит за спутников и встречных: держит их характер и манеру речи." },
  npc_cards: { title: "Генератор карточек NPC", text: "Придумывает новых персонажей по ходу истории и при создании мира." },
  fact_keeper: {
    title: "Летописец фактов",
    text: "После каждого ответа выписывает факты в книгу фактов, чтобы мир не противоречил себе. Здесь важна точность: слабой локальной модели эту роль лучше не давать. Температуру держи низкой.",
  },
};

type FormProvider = ProviderInput & { apiKeyHint: string | null };
type FormState = { providers: FormProvider[]; roles: Record<RoleKey, RoleBinding> };

const toForm = (s: Settings): FormState => ({
  providers: s.providers.map((p) => ({ ...p, apiKey: "" })),
  roles: structuredClone(s.roles),
});

export function SettingsPage() {
  const settings = useSettings();
  if (!settings.data) return <AppShell><p className="muted">Открываем ризницу…</p></AppShell>;
  return <SettingsForm initial={settings.data} />;
}

const keyPlaceholder = (p: { baseUrl: string; kind: ProviderKind }) =>
  p.kind === "ollama"
    ? "не нужен для своей Ollama"
    : p.kind === "llamacpp"
      ? "только если запущен с --api-key"
      : p.baseUrl.includes("openrouter.ai")
        ? "sk-or-…"
        : "sk-…";

const formatTokens = (n: number) => (n >= 1024 ? `${Math.round(n / 1024)}k` : String(n));

function OllamaHelp() {
  return (
    <details className="local-help">
      <summary>Как подключить локальную Ollama</summary>
      <ol>
        <li>
          Скачай модель: <code>ollama pull название</code>. Список скачанных: <code>ollama list</code>. Для
          повествования на русском бери модель от 7–8B и больше; самые маленькие путают JSON-план режиссёра.
        </li>
        <li>
          Если World Quest запущен через Docker, оставь адрес <code>http://host.docker.internal:11434</code>:
          так контейнер видит твой компьютер. Без Docker (dev-режим) пиши <code>http://localhost:11434</code>.
        </li>
        <li>
          На Linux Ollama по умолчанию слушает только 127.0.0.1, и из контейнера её не видно. Открой её для
          Docker: <code>sudo systemctl edit ollama.service</code>, в секции [Service] добавь строку{" "}
          <code>Environment="OLLAMA_HOST=0.0.0.0:11434"</code>, затем{" "}
          <code>sudo systemctl daemon-reload && sudo systemctl restart ollama</code>. Порт 11434 при этом
          стоит закрыть файрволом от внешней сети. На macOS и Windows с Docker Desktop это не нужно.
        </li>
        <li>
          Нажми «Проверить соединение»: подтянется список моделей, и их можно выбрать ниже, в ролях.
        </li>
        <li>
          Контекст — сколько токенов модель видит за раз: описание мира, карточки и последние ходы. Мало
          контекста — модель забывает начало, много — нужно больше видеопамяти. 16k — разумное начало.
        </li>
      </ol>
    </details>
  );
}

function LlamaCppHelp() {
  return (
    <details className="local-help">
      <summary>Как подключить llama.cpp (llama-server)</summary>
      <ol>
        <li>
          Запусти сервер с моделью в формате GGUF:{" "}
          <code>llama-server -m путь/к/модели.gguf -c 16384 --host 0.0.0.0 --port 9931</code>. Модель можно сразу
          скачать с Hugging Face: <code>-hf автор/репозиторий:Q4_K_M</code> вместо <code>-m</code>. Для повествования
          на русском бери модель от 7–8B и больше.
        </li>
        <li>
          Если World Quest запущен через Docker, оставь адрес <code>http://host.docker.internal:9931</code>. Без
          Docker (dev-режим) пиши <code>http://localhost:9931</code>.
        </li>
        <li>
          <code>--host 0.0.0.0</code> нужен, чтобы сервер был виден из контейнера: по умолчанию llama-server слушает
          только 127.0.0.1. Порт 9931 стоит закрыть файрволом от внешней сети.
        </li>
        <li>
          Порт задай явно. В новых сборках (с октября 2026) он по умолчанию 9931, в старых 8080, а 8080 на твоём
          компьютере уже занят самим World Quest.
        </li>
        <li>
          Контекст задаётся только при запуске, ключом <code>-c</code>: здесь его не поменять. «Проверить
          соединение» покажет, сколько вышло. 16k — разумное начало.
        </li>
        <li>
          Если на сервере одна модель, её имя подставится в роли само. Чтобы выбирать из нескольких, запусти{" "}
          <code>llama-server --models-dir папка_с_gguf</code>: он подгружает модели по запросу.
        </li>
      </ol>
    </details>
  );
}

function SettingsForm({ initial }: { initial: Settings }) {
  const save = useSaveSettings();
  const [form, setForm] = useState<FormState>(() => toForm(initial));
  const [checks, setChecks] = useState<Record<string, ConnectionCheck | "pending">>({});
  const [saved, setSaved] = useState(false);

  // Functional updates: a connection check finishes later and must not undo edits made meanwhile.
  const touch = (change: (f: FormState) => FormState) => {
    setForm(change);
    setSaved(false);
  };
  const updateProvider = (id: string, patch: Partial<FormProvider>) =>
    touch((f) => ({ ...f, providers: f.providers.map((p) => (p.id === id ? { ...p, ...patch } : p)) }));
  const updateRole = (key: RoleKey, patch: Partial<RoleBinding>) =>
    touch((f) => ({ ...f, roles: { ...f.roles, [key]: { ...f.roles[key], ...patch } } }));

  const check = async (p: FormProvider) => {
    setChecks((c) => ({ ...c, [p.id]: "pending" }));
    const { apiKeyHint: _hint, ...input } = p;
    const result = await testProvider(input);
    setChecks((c) => ({ ...c, [p.id]: result }));
    // Show the address the server will actually use, e.g. without a pasted /chat/completions.
    if (result.baseUrl && result.baseUrl !== p.baseUrl) updateProvider(p.id, { baseUrl: result.baseUrl });
    // A fresh Ollama has no preset model: take the first installed one for roles left empty.
    if (result.ok && result.models.length > 0) {
      touch((f) => {
        let roles = f.roles;
        for (const key of ROLE_KEYS) {
          if (roles[key].providerId === p.id && !roles[key].model.trim()) {
            roles = { ...roles, [key]: { ...roles[key], model: result.models[0] } };
          }
        }
        return roles === f.roles ? f : { ...f, roles };
      });
    }
  };

  const addProvider = (presetKey: string) => {
    const preset = PROVIDER_PRESETS[presetKey];
    const id = newId();
    const provider: FormProvider = {
      id,
      name: preset.label,
      kind: preset.kind,
      baseUrl: preset.baseUrl,
      apiKey: "",
      apiKeyHint: null,
      contextLength: preset.kind === "ollama" ? DEFAULT_OLLAMA_CONTEXT : null,
    };
    touch((f) => {
      const roles = structuredClone(f.roles);
      // The first provider becomes the narrator's, so one provider is enough to start playing.
      if (!roles.narrator.providerId) roles.narrator = { ...roles.narrator, providerId: id, model: preset.model ?? "" };
      return { providers: [...f.providers, provider], roles };
    });
    // A local server needs no key, so its models can be fetched right away.
    if (isLocalKind(preset.kind)) void check(provider);
  };
  const removeProvider = (id: string) =>
    touch((f) => {
      const roles = structuredClone(f.roles);
      for (const r of Object.values(roles)) if (r.providerId === id) r.providerId = null;
      return { providers: f.providers.filter((p) => p.id !== id), roles };
    });

  // Saved local providers: fetch their model lists on opening, it costs nothing.
  useEffect(() => {
    const timer = setTimeout(() => {
      for (const p of initial.providers) if (isLocalKind(p.kind)) void check({ ...p, apiKey: "" });
    }, 0);
    return () => clearTimeout(timer);
    // Once, on opening; the timer keeps React's double effect run in dev from checking twice.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const onSubmit = (e: FormEvent) => {
    e.preventDefault();
    const input = { providers: form.providers.map(({ apiKeyHint: _hint, ...p }) => p), roles: form.roles };
    save.mutate(input, {
      onSuccess: (s) => {
        setForm(toForm(s));
        setSaved(true);
      },
    });
  };

  const modelsFor = (providerId: string | null) => {
    const c = providerId ? checks[providerId] : undefined;
    return c && c !== "pending" ? c.models : [];
  };

  return (
    <AppShell>
      <div className="page-head">
        <h1>Настройки</h1>
      </div>
      <Ornament glyph="⚜" />
      <p className="muted hint">
        Ключи API хранятся на сервере в зашифрованном виде и обратно в браузер не отдаются: здесь видны только их
        последние символы.
      </p>

      <form onSubmit={onSubmit} className="settings" noValidate>
        <Panel>
          <div className="row">
            <h2>Провайдеры LLM</h2>
            <span className="spacer" />
            <button type="button" className="ghost" onClick={() => addProvider("deepseek")}>+ DeepSeek</button>
            <button type="button" className="ghost" onClick={() => addProvider("openrouter")}>+ OpenRouter</button>
            <button type="button" className="ghost" onClick={() => addProvider("ollama")}>+ Ollama</button>
            <button type="button" className="ghost" onClick={() => addProvider("llamacpp")}>+ llama.cpp</button>
            <button type="button" className="ghost" onClick={() => addProvider("openai")}>+ OpenAI-совместимый</button>
            <button type="button" className="ghost" onClick={() => addProvider("anthropic")}>+ Anthropic</button>
          </div>
          <p className="muted hint">
            OpenAI-совместимый адрес подходит для OpenAI, OpenRouter, DeepSeek и LM Studio. Для Ollama и llama.cpp есть свои типы. Адрес
            нужен базовый, например https://openrouter.ai/api/v1; если вставить полный путь с /chat/completions,
            лишнее отрежется само. Модели OpenRouter называются как на их сайте: qwen/qwen4-35b-a3b.
          </p>
          {form.providers.some((p) => p.kind === "ollama") && <OllamaHelp />}
          {form.providers.some((p) => p.kind === "llamacpp") && <LlamaCppHelp />}
          {form.providers.length === 0 && <p className="muted empty">Пока ни одного провайдера. Добавь хотя бы один.</p>}
          {form.providers.map((p, i) => {
            const c = checks[p.id];
            return (
              <div key={p.id} className="provider">
                <div className="grid-2">
                  <label>
                    Название
                    <input aria-label={`Название провайдера ${i + 1}`} value={p.name} onChange={(e) => updateProvider(p.id, { name: e.target.value })} />
                  </label>
                  <label>
                    Тип API
                    <select value={p.kind} onChange={(e) => updateProvider(p.id, { kind: e.target.value as ProviderKind })}>
                      {Object.entries(KIND_LABELS).map(([k, label]) => (
                        <option key={k} value={k}>{label}</option>
                      ))}
                    </select>
                  </label>
                </div>
                <div className="grid-2">
                  <label>
                    Адрес API
                    <input value={p.baseUrl} onChange={(e) => updateProvider(p.id, { baseUrl: e.target.value })} />
                  </label>
                  <label>
                    {isLocalKind(p.kind) ? "Ключ API (не обязателен)" : "Ключ API"}
                    <input
                      type="password"
                      autoComplete="off"
                      aria-label={`Ключ API провайдера ${i + 1}`}
                      value={p.apiKey ?? ""}
                      onChange={(e) => updateProvider(p.id, { apiKey: e.target.value })}
                      placeholder={p.apiKeyHint ? `сохранён, ${p.apiKeyHint}` : keyPlaceholder(p)}
                    />
                  </label>
                </div>
                {p.kind === "ollama" && (
                  <div className="grid-2">
                    <label>
                      Контекст, токенов
                      <select
                        aria-label={`Контекст провайдера ${i + 1}`}
                        value={p.contextLength ?? DEFAULT_OLLAMA_CONTEXT}
                        onChange={(e) => updateProvider(p.id, { contextLength: Number(e.target.value) })}
                      >
                        {OLLAMA_CONTEXT_CHOICES.map((n) => (
                          <option key={n} value={n}>
                            {formatTokens(n)}
                            {n === DEFAULT_OLLAMA_CONTEXT ? " (по умолчанию)" : ""}
                          </option>
                        ))}
                      </select>
                    </label>
                    <p className="muted hint provider-note">
                      Без этого Ollama на обычной видеокарте даёт модели всего 4k токенов и молча обрезает
                      начало: описание мира и карточки героев.
                    </p>
                  </div>
                )}
                {p.kind === "llamacpp" && (
                  <p className="muted hint provider-note">
                    Размер контекста задаётся при запуске llama-server ключом <code>-c</code>; проверка соединения
                    покажет, сколько у него сейчас.
                  </p>
                )}
                <div className="row">
                  <button type="button" className="ghost" disabled={c === "pending"} onClick={() => check(p)}>
                    {c === "pending" ? "Проверяем…" : "Проверить соединение"}
                  </button>
                  {c && c !== "pending" && (
                    <span className={c.ok ? "check ok" : "check error"} role="status">
                      {c.ok ? `✓ ${c.message}. Моделей: ${c.models.length}` : `✗ ${c.message}`}
                    </span>
                  )}
                  <span className="spacer" />
                  <button type="button" className="link" onClick={() => removeProvider(p.id)}>Удалить</button>
                </div>
              </div>
            );
          })}
        </Panel>

        <Panel>
          <h2>Кто чем говорит</h2>
          <p className="muted hint">
            Каждой роли можно назначить своего провайдера и модель. Роль без провайдера берёт провайдера и модель
            рассказчика, так что для начала достаточно настроить только его.
          </p>
          <div className="roles">
            {ROLE_KEYS.map((key) => {
              const r = form.roles[key];
              const models = modelsFor(r.providerId);
              const unknownModel = models.length > 0 && r.model.trim() !== "" && !models.includes(r.model.trim());
              return (
                <fieldset key={key} className="role">
                  <legend>{ROLES[key].title}</legend>
                  <p className="muted">{ROLES[key].text}</p>
                  <div className="grid-3">
                    <label>
                      Провайдер
                      <select
                        aria-label={`Провайдер: ${ROLES[key].title}`}
                        value={r.providerId ?? ""}
                        onChange={(e) => updateRole(key, { providerId: e.target.value || null })}
                      >
                        <option value="">{key === "narrator" ? "не выбран" : "как у рассказчика"}</option>
                        {form.providers.map((p) => (
                          <option key={p.id} value={p.id}>{p.name || "без названия"}</option>
                        ))}
                      </select>
                    </label>
                    <label>
                      Модель
                      <input
                        list={`models-${key}`}
                        value={r.model}
                        onChange={(e) => updateRole(key, { model: e.target.value })}
                        placeholder={models[0] ?? "название модели"}
                      />
                      <datalist id={`models-${key}`}>
                        {models.map((m) => <option key={m} value={m} />)}
                      </datalist>
                      {unknownModel && (
                        <span className="check error" role="alert">
                          У провайдера нет такой модели, проверь название
                        </span>
                      )}
                    </label>
                    <label>
                      Температура: {r.temperature.toFixed(1)}
                      <input
                        type="range"
                        min={0}
                        max={2}
                        step={0.1}
                        value={r.temperature}
                        onChange={(e) => updateRole(key, { temperature: Number(e.target.value) })}
                      />
                    </label>
                  </div>
                </fieldset>
              );
            })}
          </div>
        </Panel>

        <div className="row">
          <span className="spacer" />
          {save.isError && <span className="check error" role="alert">✗ {save.error.message}</span>}
          {saved && <span className="check ok" role="status">Сохранено</span>}
          <button type="submit" disabled={save.isPending}>{save.isPending ? "Сохраняем…" : "Сохранить"}</button>
        </div>
      </form>
    </AppShell>
  );
}
