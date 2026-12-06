import { useState, type FormEvent } from "react";
import { newId, PROVIDER_PRESETS, testProvider, type ConnectionCheck } from "../mock/api";
import { useSaveSettings, useSettings } from "../mock/hooks";
import { ROLE_KEYS, type ProviderInput, type ProviderKind, type RoleBinding, type RoleKey, type Settings } from "../mock/types";
import { AppShell, Ornament, Panel, StubNote } from "../ui";

const ROLES: Record<RoleKey, { title: string; text: string }> = {
  narrator: { title: "Мир и рассказчик", text: "Ведёт повествование: описывает сцены, последствия поступков, решает, кто появится." },
  persona: { title: "Персона", text: "Пишет от лица твоего героя: подсказки ходов и автодополнение реплик." },
  companions: { title: "Спутники и NPC", text: "Говорит голосами персонажей, держит их характер и память." },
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

  const addProvider = (kind: ProviderKind) => {
    const preset = PROVIDER_PRESETS[kind];
    touch({
      ...form,
      providers: [...form.providers, { id: newId(), name: preset.label, kind, baseUrl: preset.baseUrl, apiKey: "", apiKeyHint: null }],
    });
  };
  const removeProvider = (id: string) => {
    const roles = structuredClone(form.roles);
    for (const r of Object.values(roles)) if (r.providerId === id) r.providerId = null;
    touch({ providers: form.providers.filter((p) => p.id !== id), roles });
  };

  const check = async (p: FormProvider) => {
    setChecks((c) => ({ ...c, [p.id]: "pending" }));
    const result = await testProvider(p, Boolean(p.apiKeyHint));
    setChecks((c) => ({ ...c, [p.id]: result }));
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
      <StubNote>
        Заглушка: настройки хранятся в этом браузере, соединение по-настоящему не проверяется. Сам ключ не сохраняется,
        остаются только его последние символы, как будет и на сервере.
      </StubNote>

      <form onSubmit={onSubmit} className="settings" noValidate>
        <Panel>
          <div className="row">
            <h2>Провайдеры LLM</h2>
            <span className="spacer" />
            <button type="button" className="ghost" onClick={() => addProvider("openai-compatible")}>+ OpenAI-совместимый</button>
            <button type="button" className="ghost" onClick={() => addProvider("anthropic")}>+ Anthropic</button>
          </div>
          <p className="muted hint">
            OpenAI-совместимый адрес подходит для OpenAI, OpenRouter, DeepSeek, локальных Ollama и LM Studio.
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
                      {Object.entries(PROVIDER_PRESETS).map(([k, v]) => (
                        <option key={k} value={k}>{v.label}</option>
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
                      placeholder={p.apiKeyHint ? `сохранён, ${p.apiKeyHint}` : "sk-…"}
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
            Каждой части мира можно назначить своего провайдера и модель. Позже эти значения можно будет переопределить
            для отдельного мира.
          </p>
          <div className="roles">
            {ROLE_KEYS.map((key) => {
              const r = form.roles[key];
              const models = modelsFor(r.providerId);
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
                        <option value="">не выбран</option>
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
          {saved && <span className="check ok" role="status">Сохранено</span>}
          <button type="submit" disabled={save.isPending}>{save.isPending ? "Сохраняем…" : "Сохранить"}</button>
        </div>
      </form>
    </AppShell>
  );
}
