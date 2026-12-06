import { useState, type FormEvent } from "react";
import { KIND_LABELS, newId, PROVIDER_PRESETS, testProvider } from "../game/api";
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

const keyPlaceholder = (baseUrl: string) => (baseUrl.includes("openrouter.ai") ? "sk-or-…" : "sk-…");

function SettingsForm({ initial }: { initial: Settings }) {
  const save = useSaveSettings();
  const [form, setForm] = useState<FormState>(() => toForm(initial));
  const [checks, setChecks] = useState<Record<string, ConnectionCheck | "pending">>({});
  const [saved, setSaved] = useState(false);

  const touch = (next: FormState) => {
    setForm(next);
    setSaved(false);
  };
  const updateProvider = (id: string, patch: Partial<FormProvider>) =>
    touch({ ...form, providers: form.providers.map((p) => (p.id === id ? { ...p, ...patch } : p)) });
  const updateRole = (key: RoleKey, patch: Partial<RoleBinding>) =>
    touch({ ...form, roles: { ...form.roles, [key]: { ...form.roles[key], ...patch } } });

  const addProvider = (presetKey: string) => {
    const preset = PROVIDER_PRESETS[presetKey];
    const id = newId();
    const roles = structuredClone(form.roles);
    // The first provider becomes the narrator's, so one provider is enough to start playing.
    if (!roles.narrator.providerId) roles.narrator = { ...roles.narrator, providerId: id, model: preset.model ?? "" };
    touch({
      providers: [
        ...form.providers,
        { id, name: preset.label, kind: preset.kind, baseUrl: preset.baseUrl, apiKey: "", apiKeyHint: null },
      ],
      roles,
    });
  };
  const removeProvider = (id: string) => {
    const roles = structuredClone(form.roles);
    for (const r of Object.values(roles)) if (r.providerId === id) r.providerId = null;
    touch({ providers: form.providers.filter((p) => p.id !== id), roles });
  };

  const check = async (p: FormProvider) => {
    setChecks((c) => ({ ...c, [p.id]: "pending" }));
    const { apiKeyHint: _hint, ...input } = p;
    const result = await testProvider(input);
    setChecks((c) => ({ ...c, [p.id]: result }));
    // Show the address the server will actually use, e.g. without a pasted /chat/completions.
    if (result.baseUrl && result.baseUrl !== p.baseUrl) updateProvider(p.id, { baseUrl: result.baseUrl });
  };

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
            <button type="button" className="ghost" onClick={() => addProvider("openai")}>+ OpenAI-совместимый</button>
            <button type="button" className="ghost" onClick={() => addProvider("anthropic")}>+ Anthropic</button>
          </div>
          <p className="muted hint">
            OpenAI-совместимый адрес подходит для OpenAI, OpenRouter, DeepSeek, локальных Ollama и LM Studio. Адрес
            нужен базовый, например https://openrouter.ai/api/v1; если вставить полный путь с /chat/completions,
            лишнее отрежется само. Модели OpenRouter называются как на их сайте: qwen/qwen4-35b-a3b.
          </p>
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
                    Ключ API
                    <input
                      type="password"
                      autoComplete="off"
                      aria-label={`Ключ API провайдера ${i + 1}`}
                      value={p.apiKey ?? ""}
                      onChange={(e) => updateProvider(p.id, { apiKey: e.target.value })}
                      placeholder={p.apiKeyHint ? `сохранён, ${p.apiKeyHint}` : keyPlaceholder(p.baseUrl)}
                    />
                  </label>
                </div>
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
