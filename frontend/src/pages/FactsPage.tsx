import { useState, type FormEvent } from "react";
import { Link, useParams } from "react-router";
import { useDeleteFact, useFacts, useReadChronicle, useSaveFact, useWorld } from "../game/hooks";
import { FACT_KINDS, type Fact, type FactBook, type FactInput, type FactKind } from "../game/types";
import { AppShell, Panel } from "../ui";

const KINDS: Record<FactKind, { one: string; many: string; subject: string; object: string }> = {
  status: { one: "Состояние", many: "Состояния", subject: "Кто или что", object: "Связано с" },
  location: { one: "Место", many: "Кто где", subject: "Кто или что", object: "Где" },
  possession: { one: "Владение", many: "У кого что", subject: "Вещь", object: "У кого" },
  relation: { one: "Отношение", many: "Отношения", subject: "Кто", object: "К кому" },
  promise: { one: "Обещание", many: "Обещания и договоры", subject: "Кто", object: "Кому" },
  event: { one: "Событие", many: "События и сведения", subject: "О ком или о чём", object: "Связано с" },
};

const plain = (f: Fact): FactInput => ({
  kind: f.kind,
  subject: f.subject,
  object: f.object,
  state: f.state,
  text: f.text,
  pinned: f.pinned,
  knownBy: f.knownBy,
});

/** The book of facts: what the world holds to be true. The player can correct and pin it. */
export function FactsPage() {
  const { worldId = "" } = useParams();
  const world = useWorld(worldId);
  const book = useFacts(worldId);
  const save = useSaveFact(worldId);
  const remove = useDeleteFact(worldId);
  const reading = useReadChronicle(worldId);
  /** A fact being corrected, "new" for one being written, null for neither. */
  const [editing, setEditing] = useState<string | null>(null);
  const [showOld, setShowOld] = useState(false);
  const [query, setQuery] = useState("");

  if (world.isError || book.isError) {
    return (
      <AppShell>
        <Panel className="empty-state">
          <p>{world.isError ? "Такого мира нет в библиотеке." : `Книга не открывается: ${book.error?.message}`}</p>
          <Link to="/">К списку миров</Link>
        </Panel>
      </AppShell>
    );
  }
  if (!world.data || !book.data) {
    return <AppShell><p className="muted">Раскрываем книгу фактов…</p></AppShell>;
  }

  const data = book.data;
  const names = new Map(data.characters.map((c) => [c.id, c.name]));
  const byId = new Map(data.facts.map((f) => [f.id, f]));
  const old = data.facts.filter((f) => f.supersededBy !== null).length;
  const needle = query.trim().toLowerCase();
  const shown = data.facts.filter(
    (f) =>
      (showOld || f.supersededBy === null) &&
      (!needle || `${f.text} ${f.subject} ${f.object}`.toLowerCase().includes(needle)),
  );
  const open = (id: string | null) => {
    save.reset();
    setEditing(id);
  };
  const form = (fact: Fact | null) => (
    <FactForm
      book={data}
      initial={
        fact
          ? plain(fact)
          : {
              kind: "event",
              subject: "",
              object: "",
              state: null,
              text: "",
              pinned: true,
              knownBy: data.characters.filter((c) => c.name === world.data.persona.name).map((c) => c.id),
            }
      }
      saving={save.isPending}
      error={save.isError ? save.error.message : null}
      onSave={(input) => save.mutate({ id: fact?.id ?? null, fact: input }, { onSuccess: () => setEditing(null) })}
      onCancel={() => open(null)}
    />
  );

  return (
    <AppShell>
      <div className="page-head">
        <h1>Книга фактов</h1>
        <span className="spacer" />
        <Link to={`/worlds/${worldId}/play`} className="btn ghost">Вернуться в игру</Link>
      </div>
      <p className="muted form-intro">
        Что в мире «{world.data.title}» считается истиной. Рассказчик и режиссёр видят факты о текущей сцене, а каждый
        персонаж только те, что знает сам. Летописец может ошибиться: исправь запись, и со следующего хода мир поверит тебе.
      </p>

      {!data.enabled && <p className="error" role="alert">Книга фактов выключена на сервере (WQ_FACTS=false).</p>}
      {(data.pending > 0 || reading.busy) && data.enabled && (
        <Panel className="facts-pending">
          <p>
            Не прочитано строк летописи: <strong>{data.pending}</strong>.
            {data.error && <> Последняя попытка не удалась: {data.error}.</>}
          </p>
          <div className="row">
            {reading.busy ? (
              <button key="stop" type="button" className="ghost" onClick={reading.stop}>Читаем… Остановить</button>
            ) : (
              <button key="read" type="button" onClick={reading.start}>Прочитать летопись</button>
            )}
          </div>
          {reading.error && <p className="error" role="alert">{reading.error}</p>}
        </Panel>
      )}

      <div className="row facts-tools">
        <input
          type="search"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="Имя, место или слово"
          aria-label="Искать в книге фактов"
        />
        {old > 0 && (
          <label className="check-line">
            <input type="checkbox" checked={showOld} onChange={(e) => setShowOld(e.target.checked)} />
            <span>Показать прежние ({old})</span>
          </label>
        )}
        <span className="spacer" />
        <button type="button" onClick={() => open("new")} disabled={editing === "new"}>Записать факт</button>
      </div>

      {editing === "new" && <Panel className="fact-new">{form(null)}</Panel>}

      {shown.length === 0 && (
        <p className="muted empty">
          {data.facts.length === 0 ? "Книга пуста. Факты появятся после первого хода." : "Ничего не нашлось."}
        </p>
      )}
      {FACT_KINDS.map((kind) => {
        const facts = shown.filter((f) => f.kind === kind);
        if (facts.length === 0) return null;
        return (
          <section key={kind} className="fact-group">
            <h2>{KINDS[kind].many}</h2>
            <ul className="facts">
              {facts.map((f) => (
                <li key={f.id} className={f.supersededBy ? "fact old" : "fact"}>
                  {editing === f.id ? (
                    form(f)
                  ) : (
                    <FactRow
                      fact={f}
                      knowers={f.knownBy.map((k) => names.get(k)).filter((n): n is string => !!n)}
                      everyone={data.characters.length}
                      replacedBy={f.supersededBy ? (byId.get(f.supersededBy)?.text ?? "") : ""}
                      busy={save.isPending || remove.isPending}
                      onPin={() => save.mutate({ id: f.id, fact: { ...plain(f), pinned: !f.pinned } })}
                      onEdit={() => open(f.id)}
                      onDelete={() => remove.mutate(f.id)}
                    />
                  )}
                </li>
              ))}
            </ul>
          </section>
        );
      })}
      {editing === null && save.isError && <p className="error" role="alert">{save.error.message}</p>}
      {remove.isError && <p className="error" role="alert">{remove.error.message}</p>}
    </AppShell>
  );
}

function FactRow(props: {
  fact: Fact;
  knowers: string[];
  everyone: number;
  replacedBy: string;
  busy: boolean;
  onPin: () => void;
  onEdit: () => void;
  onDelete: () => void;
}) {
  const f = props.fact;
  const [confirming, setConfirming] = useState(false);
  const who =
    props.knowers.length === 0
      ? "не знает никто"
      : props.knowers.length === props.everyone && props.everyone > 1
        ? "знают все"
        : `знают: ${props.knowers.join(", ")}`;
  return (
    <>
      <div className="fact-body">
        <p>
          {f.pinned && <span className="pin" title="Закреплён: летописец его не заменит">☩ </span>}
          {f.text}
        </p>
        <small>
          {who}
          {f.manual ? " · записано тобой" : f.source && <> · из строки «{f.source.length > 90 ? `${f.source.slice(0, 90)}…` : f.source}»</>}
          {props.replacedBy && <> · заменён: {props.replacedBy}</>}
        </small>
      </div>
      <div className="fact-actions">
        {confirming ? (
          <>
            <button type="button" className="link danger-link" disabled={props.busy} onClick={props.onDelete} autoFocus>
              Точно вычеркнуть
            </button>
            <button type="button" className="link" onClick={() => setConfirming(false)}>Отмена</button>
          </>
        ) : (
          <>
            {!f.supersededBy && (
              <button type="button" className="link" disabled={props.busy} onClick={props.onPin}>
                {f.pinned ? "Открепить" : "Закрепить"}
              </button>
            )}
            <button type="button" className="link" disabled={props.busy} onClick={props.onEdit}>Править</button>
            <button type="button" className="link" disabled={props.busy} onClick={() => setConfirming(true)}>Вычеркнуть</button>
          </>
        )}
      </div>
    </>
  );
}

function FactForm(props: {
  book: FactBook;
  initial: FactInput;
  saving: boolean;
  error: string | null;
  onSave: (fact: FactInput) => void;
  onCancel: () => void;
}) {
  const [draft, setDraft] = useState(props.initial);
  const set = (patch: Partial<FactInput>) => setDraft((d) => ({ ...d, ...patch }));
  const ready = draft.text.trim() !== "" && draft.subject.trim() !== "";
  const { characters, names } = props.book;
  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (ready && !props.saving) props.onSave(draft);
  };
  return (
    <form className="fact-form" onSubmit={submit}>
      <label>
        Факт одной фразой
        <textarea
          rows={2}
          maxLength={500}
          autoFocus
          value={draft.text}
          onChange={(e) => set({ text: e.target.value })}
          placeholder="Ключ от крипты хранится у брата Амвросия"
        />
      </label>
      <div className="grid-3">
        <label>
          Вид
          <select value={draft.kind} onChange={(e) => set({ kind: e.target.value as FactKind })}>
            {FACT_KINDS.map((k) => <option key={k} value={k}>{KINDS[k].one}</option>)}
          </select>
        </label>
        <label>
          {KINDS[draft.kind].subject}
          <input list="fact-names" maxLength={200} value={draft.subject} onChange={(e) => set({ subject: e.target.value })} />
        </label>
        <label>
          {KINDS[draft.kind].object}
          <input
            list="fact-names"
            maxLength={200}
            value={draft.object}
            onChange={(e) => set({ object: e.target.value })}
            placeholder="необязательно"
          />
        </label>
      </div>
      <datalist id="fact-names">
        {names.map((n) => <option key={n} value={n} />)}
      </datalist>
      {draft.kind === "status" && (
        <label className="fact-state">
          Жив или мёртв
          <select
            value={draft.state ?? ""}
            onChange={(e) => set({ state: (e.target.value || null) as FactInput["state"] })}
          >
            <option value="">факт не об этом</option>
            <option value="alive">жив</option>
            <option value="dead">мёртв</option>
          </select>
        </label>
      )}
      <fieldset className="fact-knowers">
        <legend>Кто это знает</legend>
        {characters.map((c) => (
          <label key={c.id} className="check-line">
            <input
              type="checkbox"
              checked={draft.knownBy.includes(c.id)}
              onChange={(e) =>
                set({ knownBy: e.target.checked ? [...draft.knownBy, c.id] : draft.knownBy.filter((k) => k !== c.id) })
              }
            />
            <span>{c.name}</span>
          </label>
        ))}
      </fieldset>
      <label className="check-line">
        <input type="checkbox" checked={draft.pinned} onChange={(e) => set({ pinned: e.target.checked })} />
        <span>Закрепить: летописец не сможет заменить этот факт</span>
      </label>
      <div className="row">
        <button type="submit" disabled={!ready || props.saving}>{props.saving ? "Записываем…" : "Сохранить"}</button>
        <button type="button" className="ghost" onClick={props.onCancel}>Отмена</button>
      </div>
      {props.error && <p className="error" role="alert">{props.error}</p>}
    </form>
  );
}
