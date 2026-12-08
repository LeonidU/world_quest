import { useState, type FormEvent, type ReactNode } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router";
import { newId } from "../game/api";
import { useCreateWorld, useGenerateCharacter, useUpdateWorld, useWorld } from "../game/hooks";
import type { Character, LoreEntry, Persona, WorldDraft } from "../game/types";
import { AppShell, Ornament, Panel } from "../ui";

const STEPS = [
  { key: "persona", title: "Странник", hint: "Кем ты будешь в этом мире" },
  { key: "world", title: "Мир", hint: "Земля, её тон и лорбук" },
  { key: "companions", title: "Спутники", hint: "Кто идёт рядом с самого начала" },
] as const;
type StepKey = (typeof STEPS)[number]["key"];

const EMPTY_PERSONA: Persona = { name: "", summary: "", appearance: "", backstory: "" };

const blankCharacter = (): Character => ({
  id: newId(),
  name: "",
  role: "",
  description: "",
  personality: "",
  origin: "initial",
});

type Errors = Partial<Record<"personaName" | "title" | "description" | "companions", string>>;

function validate(d: WorldDraft): Errors {
  const e: Errors = {};
  if (!d.persona.name.trim()) e.personaName = "Дай страннику имя";
  if (!d.title.trim()) e.title = "У мира должно быть название";
  if (!d.description.trim()) e.description = "Опиши мир хотя бы парой фраз";
  if (d.companions.some((c) => !c.name.trim())) e.companions = "У каждого спутника должно быть имя";
  return e;
}

const stepOf = (e: Errors): StepKey | null =>
  e.personaName ? "persona" : e.title || e.description ? "world" : e.companions ? "companions" : null;

export function WorldCreatePage() {
  const create = useCreateWorld();
  const navigate = useNavigate();
  return (
    <WorldForm
      heading="Новый мир"
      submitLabel="Создать мир"
      pending={create.isPending}
      error={create.isError ? create.error.message : null}
      onSubmit={(draft) => create.mutate(draft, { onSuccess: (w) => navigate(`/worlds/${w.id}/play`) })}
    />
  );
}

/** Edits a world, also one being played: changes apply from the next turn, the chronicle stays. */
export function WorldEditPage() {
  const { worldId = "" } = useParams();
  const [params] = useSearchParams();
  const backTo = params.get("from") === "list" ? "/" : `/worlds/${worldId}/play`;
  const world = useWorld(worldId);
  const update = useUpdateWorld(worldId);
  const navigate = useNavigate();

  if (world.isError) {
    return (
      <AppShell>
        <Panel className="empty-state">
          <p>Такого мира нет в библиотеке.</p>
          <Link to="/">К списку миров</Link>
        </Panel>
      </AppShell>
    );
  }
  if (!world.data) return <AppShell><p className="muted">Раскрываем летопись…</p></AppShell>;

  return (
    <WorldForm
      key={world.data.id}
      heading={`Правка мира «${world.data.title}»`}
      intro="Летопись уже начатой игры сохранится. Изменения подхватятся со следующего хода."
      initial={world.data}
      editing
      submitLabel="Сохранить"
      pending={update.isPending}
      error={update.isError ? update.error.message : null}
      cancelTo={backTo}
      onSubmit={(draft) => update.mutate(draft, { onSuccess: () => navigate(backTo) })}
    />
  );
}

const EMPTY_DRAFT: WorldDraft = {
  persona: EMPTY_PERSONA,
  title: "",
  tone: "",
  description: "",
  opening: "",
  lorebook: [],
  companions: [],
  godMode: false,
  godReplyLimit: 12,
};

function WorldForm(props: {
  heading: string;
  intro?: string;
  initial?: WorldDraft;
  editing?: boolean;
  submitLabel: string;
  pending: boolean;
  error: string | null;
  cancelTo?: string;
  onSubmit: (draft: WorldDraft) => void;
}) {
  const init = props.initial ?? EMPTY_DRAFT;
  const editing = props.editing ?? false;
  const [step, setStep] = useState<StepKey>("persona");
  const [persona, setPersona] = useState<Persona>(init.persona);
  const [title, setTitle] = useState(init.title);
  const [tone, setTone] = useState(init.tone);
  const [description, setDescription] = useState(init.description);
  const [opening, setOpening] = useState(init.opening);
  const [lorebook, setLorebook] = useState<LoreEntry[]>(init.lorebook);
  const [companions, setCompanions] = useState<Character[]>(init.companions);
  const [godMode, setGodMode] = useState(init.godMode);
  const [godReplyLimit, setGodReplyLimit] = useState(init.godReplyLimit);
  const [errors, setErrors] = useState<Errors>({});

  const stepIndex = STEPS.findIndex((s) => s.key === step);

  const onSubmit = (ev: FormEvent) => {
    ev.preventDefault();
    const draft: WorldDraft = {
      persona,
      title,
      tone,
      description,
      opening,
      lorebook,
      companions,
      godMode,
      godReplyLimit: Math.min(200, Math.max(1, Math.round(godReplyLimit) || 12)),
    };
    const found = validate(draft);
    setErrors(found);
    const bad = stepOf(found);
    if (bad) {
      setStep(bad);
      return;
    }
    props.onSubmit(draft);
  };

  const setP = (k: keyof Persona) => (v: string) => setPersona((p) => ({ ...p, [k]: v }));

  return (
    <AppShell>
      <div className="page-head">
        <h1>{props.heading}</h1>
      </div>
      <Ornament glyph="✠" />
      {props.intro && <p className="muted form-intro">{props.intro}</p>}

      <ol className="steps" role="tablist" aria-label="Части мира">
        {STEPS.map((s, i) => (
          <li key={s.key}>
            <button
              type="button"
              role="tab"
              aria-selected={step === s.key}
              className={step === s.key ? "step active" : "step"}
              onClick={() => setStep(s.key)}
            >
              <span className="num">{["I", "II", "III"][i]}</span>
              <span className="title">{s.title}</span>
              <small>{s.hint}</small>
            </button>
          </li>
        ))}
      </ol>

      <form onSubmit={onSubmit} noValidate>
        <Panel className="create-panel">
          {step === "persona" && (
            <fieldset>
              <legend>Странник</legend>
              <GodModeToggle
                on={godMode}
                limit={godReplyLimit}
                editing={editing}
                onToggle={setGodMode}
                onLimit={setGodReplyLimit}
              />
              <Field label="Имя" error={errors.personaName}>
                <input value={persona.name} onChange={(e) => setP("name")(e.target.value)} placeholder="Мартин из Вормса" />
              </Field>
              <Field label="Кто он">
                <input
                  value={persona.summary}
                  onChange={(e) => setP("summary")(e.target.value)}
                  placeholder="Странствующий клирик, присланный епископом с ревизией"
                />
              </Field>
              <Field label="Внешность">
                <textarea rows={2} value={persona.appearance} onChange={(e) => setP("appearance")(e.target.value)} />
              </Field>
              <Field label="Предыстория, цели и тайны" hint="Это прочтёт рассказчик, но не другие персонажи.">
                <textarea rows={5} value={persona.backstory} onChange={(e) => setP("backstory")(e.target.value)} />
              </Field>
            </fieldset>
          )}

          {step === "world" && (
            <fieldset>
              <legend>Мир</legend>
              <Field label="Название" error={errors.title}>
                <input value={title} onChange={(e) => setTitle(e.target.value)} placeholder="Обитель Святого Мавра" />
              </Field>
              <Field label="Жанр и тон" hint="Например: готический детектив, тихий ужас, XIII век.">
                <input value={tone} onChange={(e) => setTone(e.target.value)} />
              </Field>
              <Field label="Описание мира" error={errors.description}>
                <textarea rows={6} value={description} onChange={(e) => setDescription(e.target.value)} />
              </Field>
              <Field
                label="Первая сцена"
                hint={
                  editing
                    ? "Уже начатую летопись она не изменит: новая первая сцена появится после «Начать заново»."
                    : "С неё начнётся летопись. Можно оставить пустой, тогда рассказчик начнёт сам."
                }
              >
                <textarea rows={4} value={opening} onChange={(e) => setOpening(e.target.value)} />
              </Field>
              <LorebookEditor entries={lorebook} onChange={setLorebook} />
            </fieldset>
          )}

          {step === "companions" && (
            <fieldset>
              <legend>Спутники</legend>
              <p className="muted">
                Начальные NPC, которые идут с тобой с первой сцены. Остальных персонажей мир будет порождать сам по ходу
                истории. Спутников может и не быть.
              </p>
              {editing && (
                <p className="muted hint">
                  В идущей игре новый спутник сразу присоединится к отряду, а убранный покинет историю. Карточки тех,
                  кого ты встретил в пути, правятся прямо на экране игры.
                </p>
              )}
              {errors.companions && <p className="error" role="alert">{errors.companions}</p>}
              <CompanionsEditor items={companions} onChange={setCompanions} world={{ title, tone, description, persona: persona.name }} />
            </fieldset>
          )}
        </Panel>

        <div className="row wizard-nav">
          <button type="button" className="ghost" disabled={stepIndex === 0} onClick={() => setStep(STEPS[stepIndex - 1].key)}>
            Назад
          </button>
          <span className="spacer" />
          {props.cancelTo && (
            <Link to={props.cancelTo} className="btn ghost">
              Отмена
            </Link>
          )}
          {stepIndex < STEPS.length - 1 && (
            <button type="button" className="ghost" onClick={() => setStep(STEPS[stepIndex + 1].key)}>
              Далее: {STEPS[stepIndex + 1].title}
            </button>
          )}
          <button type="submit" disabled={props.pending}>
            {props.pending ? "Записываем…" : props.submitLabel}
          </button>
        </div>
        {props.error && <p className="error" role="alert">Не удалось сохранить мир: {props.error}</p>}
        {Object.keys(errors).length > 0 && (
          <p className="error" role="alert">Не всё заполнено: проверь отмеченные поля.</p>
        )}
      </form>
    </AppShell>
  );
}

/** God mode: the persona becomes one more NPC and the characters talk on their own. */
function GodModeToggle(props: {
  on: boolean;
  limit: number;
  editing: boolean;
  onToggle: (on: boolean) => void;
  onLimit: (n: number) => void;
}) {
  return (
    <div className={props.on ? "god-mode on" : "god-mode"}>
      <label className="check">
        <input type="checkbox" checked={props.on} onChange={(e) => props.onToggle(e.target.checked)} />
        <span>
          <strong>Режим Бога</strong>
          <small className="hint">
            Странником тоже управляет ИИ: он становится ещё одним персонажем, а ты наблюдаешь, как герои говорят
            друг с другом, пока ты их не остановишь или не кончится лимит реплик. Между сценами можно ниспослать
            «волю богов».
            {props.editing && " В идущей игре режим сменится сразу, летопись сохранится."}
          </small>
        </span>
      </label>
      {props.on && (
        <label className="god-limit">
          Реплик за одну сцену
          <input
            type="number"
            min={1}
            max={200}
            value={props.limit}
            onChange={(e) => props.onLimit(Number(e.target.value))}
          />
          <small className="hint">Перед каждым запуском число можно поменять на экране игры.</small>
        </label>
      )}
    </div>
  );
}

function Field({ label, hint, error, children }: { label: string; hint?: string; error?: string; children: ReactNode }) {
  return (
    <label className={error ? "field invalid" : "field"}>
      {label}
      {children}
      {hint && <small className="hint">{hint}</small>}
      {error && <small className="error">{error}</small>}
    </label>
  );
}

function LorebookEditor({ entries, onChange }: { entries: LoreEntry[]; onChange: (e: LoreEntry[]) => void }) {
  const update = (id: string, patch: Partial<LoreEntry>) =>
    onChange(entries.map((e) => (e.id === id ? { ...e, ...patch } : e)));

  return (
    <section className="lorebook">
      <div className="row">
        <h3>Лорбук <small className="muted">(необязательно)</small></h3>
        <span className="spacer" />
        <button type="button" className="ghost" disabled title="Появится на втором этапе">
          Импорт
        </button>
        <button type="button" className="ghost" onClick={() => onChange([...entries, { id: newId(), keys: [], content: "" }])}>
          + Запись
        </button>
      </div>
      <p className="muted hint">
        Факты о мире, которые рассказчик подтягивает, когда в истории встречаются ключевые слова.
      </p>
      {entries.map((e, i) => (
        <div key={e.id} className="lore-entry">
          <label>
            Ключевые слова, через запятую
            <input
              aria-label={`Ключевые слова записи ${i + 1}`}
              defaultValue={e.keys.join(", ")}
              onBlur={(ev) => update(e.id, { keys: ev.target.value.split(",").map((k) => k.trim()).filter(Boolean) })}
              placeholder="скрипторий, библиотека"
            />
          </label>
          <label>
            Текст
            <textarea rows={3} value={e.content} onChange={(ev) => update(e.id, { content: ev.target.value })} />
          </label>
          <button type="button" className="link" onClick={() => onChange(entries.filter((x) => x.id !== e.id))}>
            Удалить запись
          </button>
        </div>
      ))}
    </section>
  );
}

type WorldContext = { title: string; tone: string; description: string; persona: string };

function CompanionsEditor(props: { items: Character[]; onChange: (c: Character[]) => void; world: WorldContext }) {
  const { items, onChange, world } = props;
  const [hint, setHint] = useState("");
  const generate = useGenerateCharacter();
  const update = (id: string, patch: Partial<Character>) =>
    onChange(items.map((c) => (c.id === id ? { ...c, ...patch } : c)));

  return (
    <div className="companion-editor">
      {items.map((c, i) => (
        <Panel key={c.id} as="div" className="companion-form">
          <div className="row">
            <span className="sigil" aria-hidden="true">{c.name.trim()[0] ?? "?"}</span>
            <h3>{c.name.trim() || `Спутник ${i + 1}`}</h3>
            <span className="spacer" />
            <button type="button" className="link" onClick={() => onChange(items.filter((x) => x.id !== c.id))}>
              Убрать
            </button>
          </div>
          <div className="grid-2">
            <label>
              Имя
              <input aria-label={`Имя спутника ${i + 1}`} value={c.name} onChange={(e) => update(c.id, { name: e.target.value })} />
            </label>
            <label>
              Роль
              <input value={c.role} onChange={(e) => update(c.id, { role: e.target.value })} placeholder="Травница из деревни" />
            </label>
          </div>
          <label>
            Описание
            <textarea rows={2} value={c.description} onChange={(e) => update(c.id, { description: e.target.value })} />
          </label>
          <label>
            Характер и манера речи
            <textarea rows={2} value={c.personality} onChange={(e) => update(c.id, { personality: e.target.value })} />
          </label>
        </Panel>
      ))}

      <div className="row add-companion">
        <button type="button" className="ghost" onClick={() => onChange([...items, blankCharacter()])}>
          + Спутник вручную
        </button>
        <span className="muted">или</span>
        <input
          className="grow"
          value={hint}
          onChange={(e) => setHint(e.target.value)}
          placeholder="Подсказка для генератора: «старый звонарь, знает легенды»"
          aria-label="Подсказка для генератора карточки"
        />
        <button
          type="button"
          disabled={generate.isPending}
          onClick={() =>
            generate.mutate(
              {
                hint,
                worldTitle: world.title,
                worldTone: world.tone,
                worldDescription: world.description,
                existingNames: [...items.map((c) => c.name), world.persona].filter(Boolean),
              },
              { onSuccess: (c) => { onChange([...items, c]); setHint(""); } },
            )
          }
        >
          {generate.isPending ? "Пишем карточку…" : "Сгенерировать"}
        </button>
      </div>
      {generate.isError && <p className="error" role="alert">{generate.error.message}</p>}
    </div>
  );
}
