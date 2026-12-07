import { useEffect, useRef, useState, type FormEvent, type KeyboardEvent, type RefObject } from "react";
import { Link, useParams } from "react-router";
import {
  useCampaign,
  useEditMessage,
  useRestart,
  useSetCompanion,
  useTurn,
  useUpdateCharacter,
  useWorld,
  type TurnProgress,
} from "../game/hooks";
import type { Backstage, Character, Message } from "../game/types";
import { wrapAction } from "../game/markup";
import { RichText as Paragraphs } from "../game/RichText";
import { AppShell, Panel } from "../ui";

function NarratorMessage({ message }: { message: Message }) {
  return (
    <div className="msg narrator manuscript">
      <Paragraphs text={message.text} />
      {message.meta && <BackstageNotes meta={message.meta} />}
    </div>
  );
}

/** What the director planned and what the NPCs said, folded away. Useful while tuning prompts. */
function BackstageNotes({ meta }: { meta: Backstage }) {
  const d = meta.director ?? {};
  return (
    <details className="backstage">
      <summary>За кулисами</summary>
      {d.scene && <p><em>Режиссёр:</em> {d.scene}</p>}
      {d.hook && <p><em>Зацепка:</em> {d.hook}</p>}
      {d.new_npc?.concept && <p><em>Новый персонаж:</em> {d.new_npc.concept}</p>}
      <p>
        <em>Бросок встречи:</em> {meta.encounterRolled ? "выпала встреча" : "без встречи"}
      </p>
      {(meta.voices ?? []).map((v, i) => (
        <div key={i} className="voice"><em>{v.name}:</em> <Paragraphs text={v.text} /></div>
      ))}
      {d.error && <p className="error">Режиссёр: {d.error}</p>}
      {d.new_npc_error && <p className="error">Генератор карточек: {d.new_npc_error}</p>}
    </details>
  );
}

/** Ctrl+I and the *Действие* button: wrap the selection of a textarea in asterisks. */
function useActionMarkup(value: string, setValue: (v: string) => void): [RefObject<HTMLTextAreaElement | null>, () => void] {
  const ref = useRef<HTMLTextAreaElement>(null);
  const mark = () => {
    const el = ref.current;
    if (!el) return;
    const next = wrapAction(value, el.selectionStart, el.selectionEnd);
    setValue(next.value);
    requestAnimationFrame(() => {
      el.focus();
      el.setSelectionRange(next.caret, next.caret);
    });
  };
  return [ref, mark];
}

/**
 * A line the player sent, with a way to correct it. Only the text changes: answers
 * written after it stay. The last answered line can also get a fresh answer.
 */
function PlayerLine(props: {
  message: Message;
  personaName: string;
  /** The line the last narrator answer replies to: it can be rewritten after the edit. */
  answersLast: boolean;
  disabled: boolean;
  saving: boolean;
  onSave: (text: string, rewrite: boolean) => Promise<unknown>;
}) {
  const { message } = props;
  const [draft, setDraft] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [ref, mark] = useActionMarkup(draft ?? "", setDraft);

  const text = draft?.trim() ?? "";
  const unchanged = text === message.text;
  const save = (rewrite: boolean) => {
    if (!text || props.saving || props.disabled) return;
    if (unchanged && !rewrite) {
      setDraft(null);
      return;
    }
    setError(null);
    props.onSave(text, rewrite).then(
      () => setDraft(null),
      (e: unknown) => setError(e instanceof Error ? e.message : String(e)),
    );
  };
  const onKeyDown = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "i") {
      e.preventDefault();
      mark();
    } else if ((e.ctrlKey || e.metaKey) && e.key === "Enter") {
      e.preventDefault();
      save(false);
    } else if (e.key === "Escape") {
      e.preventDefault();
      setDraft(null);
    }
  };

  if (draft === null) {
    return (
      <div className="msg player">
        <div className="who-row">
          <span className="who">{props.personaName}</span>
          {message.meta?.edited && <small className="edited" title="Реплика исправлена после отправки">исправлено</small>}
          <button
            type="button"
            className="link line-edit"
            disabled={props.disabled}
            onClick={() => setDraft(message.text)}
            aria-label="Править реплику"
            title="Исправить эту реплику"
          >
            Править
          </button>
        </div>
        <Paragraphs text={message.text} />
      </div>
    );
  }

  return (
    <form
      className="msg player line-editor"
      onSubmit={(e) => {
        e.preventDefault();
        save(false);
      }}
    >
      <span className="who">{props.personaName}</span>
      <textarea
        ref={ref}
        autoFocus
        rows={Math.min(8, Math.max(2, draft.split("\n").length + 1))}
        value={draft}
        onChange={(e) => setDraft(e.target.value)}
        onKeyDown={onKeyDown}
        aria-label="Правка реплики"
      />
      <small className="hint">
        {props.answersLast
          ? "Сохрани, и рассказчик учтёт правку в следующих ходах, или перепиши его ответ под новую реплику."
          : "Ответы после этой реплики останутся прежними; рассказчик увидит исправленный текст со следующего хода."}
        {" "}Ctrl+Enter сохранит, Esc отменит.
      </small>
      <div className="row">
        <button type="submit" disabled={props.saving || props.disabled || !text}>
          {props.saving ? "Записываем…" : "Сохранить"}
        </button>
        {props.answersLast && (
          <button
            type="button"
            disabled={props.saving || props.disabled || !text}
            onClick={() => save(true)}
            title="Сохранить реплику и написать ответ на неё заново"
          >
            Сохранить и переписать ответ
          </button>
        )}
        <button type="button" className="ghost" onClick={mark} title="Обернуть выделенное в *звёздочки* (Ctrl+I)">
          *Действие*
        </button>
        <button type="button" className="ghost" onClick={() => setDraft(null)}>
          Отмена
        </button>
      </div>
      {error && <p className="error" role="alert">{error}</p>}
    </form>
  );
}

/** The turn being written right now: player's action, then narration as it streams in. */
function LiveTurn({ progress, personaName }: { progress: TurnProgress; personaName: string }) {
  return (
    <>
      {progress.action !== null && (
        <div className="msg player">
          <span className="who">{personaName}</span>
          <Paragraphs text={progress.action} />
        </div>
      )}
      {progress.text && (
        <div className="msg narrator manuscript">
          <Paragraphs text={progress.text} />
        </div>
      )}
      <p className="msg pending">{progress.status}</p>
    </>
  );
}

export function GamePage() {
  const { worldId = "" } = useParams();
  const world = useWorld(worldId);
  const campaign = useCampaign(worldId);
  const turn = useTurn(worldId);
  const restart = useRestart(worldId);
  const setCompanion = useSetCompanion(worldId);
  const updateCharacter = useUpdateCharacter(worldId);
  const editMessage = useEditMessage(worldId);

  const [action, setAction] = useState("");
  const [openId, setOpenId] = useState<string | null>(null);
  const endRef = useRef<HTMLDivElement>(null);
  const [inputRef, markAction] = useActionMarkup(action, setAction);

  const messages = campaign.data?.messages ?? [];
  const lastId = messages.at(-1)?.id;
  const streamed = turn.progress?.text.length ?? 0;
  useEffect(() => {
    endRef.current?.scrollIntoView?.({ behavior: "smooth", block: "end" });
  }, [lastId, streamed, turn.busy]);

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
  if (!world.data || !campaign.data) {
    return <AppShell><p className="muted">Раскрываем летопись…</p></AppShell>;
  }

  const busy = turn.busy;
  const { companions } = campaign.data;
  const encountered = [...campaign.data.encountered, ...(turn.progress?.newcomers ?? [])];
  const all = [...companions, ...encountered];
  const open = all.find((c) => c.id === openId) ?? null;
  const canRegenerate = messages.at(-1)?.role === "narrator" && messages.at(-2)?.role === "player";
  // While an answer is being rewritten, hide the old one.
  const shown = turn.progress?.action === null ? messages.slice(0, -1) : messages;

  const onSubmit = (e?: FormEvent) => {
    e?.preventDefault();
    const text = action.trim();
    if (!text || busy) return;
    setAction("");
    void turn.run(text).then((c) => {
      if (!c) setAction(text); // give the action back so it can be resent
    });
  };
  const answeredLineId = canRegenerate ? messages.at(-2)?.id : undefined;
  const saveLine = (id: string) => async (text: string, rewrite: boolean) => {
    if (text !== messages.find((m) => m.id === id)?.text) {
      await editMessage.mutateAsync({ id, text });
    }
    if (rewrite) void turn.run(null);
  };
  const onKeyDown = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "i") {
      e.preventDefault();
      markAction();
    } else if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      onSubmit();
    }
  };

  return (
    <AppShell wide>
      <div className="game-head">
        <div>
          <h1>{world.data.title}</h1>
          <p className="muted">
            Ты — <strong className="persona-name">{world.data.persona.name}</strong>
            {world.data.persona.summary && `, ${world.data.persona.summary.charAt(0).toLowerCase()}${world.data.persona.summary.slice(1)}`}
          </p>
        </div>
        <span className="spacer" />
        <div className="game-actions">
        <Link to={`/worlds/${worldId}/edit`} className="btn ghost" title="Персона, мир, лорбук и спутники; история сохранится">
          Править мир
        </Link>
        <button
          className="ghost"
          onClick={() => {
            if (window.confirm("Начать летопись заново? Вся история этого прохождения будет стёрта.")) restart.mutate();
          }}
        >
          Начать заново
        </button>
        </div>
      </div>

      <div className="game">
        <Panel className="story">
          <div className="log" aria-live="polite">
            {shown.length === 0 && !busy && <p className="muted">Летопись пуста. Сделай первый шаг.</p>}
            {shown.map((m) =>
              m.role === "narrator" ? (
                <NarratorMessage key={m.id} message={m} />
              ) : m.role === "player" ? (
                <PlayerLine
                  key={m.id}
                  message={m}
                  personaName={world.data.persona.name}
                  answersLast={m.id === answeredLineId}
                  disabled={busy}
                  saving={editMessage.isPending}
                  onSave={saveLine(m.id)}
                />
              ) : (
                <p key={m.id} className="msg system">{m.text}</p>
              ),
            )}
            {turn.progress && <LiveTurn progress={turn.progress} personaName={world.data.persona.name} />}
            <div ref={endRef} />
          </div>

          <form className="turn" onSubmit={onSubmit}>
            <textarea
              ref={inputRef}
              rows={3}
              value={action}
              onChange={(e) => setAction(e.target.value)}
              onKeyDown={onKeyDown}
              placeholder="*Что ты делаешь*, а без звёздочек то, что говоришь вслух. Enter отправит, Shift+Enter перенесёт строку"
              aria-label="Твой ход"
              disabled={busy}
            />
            <div className="turn-actions">
              <button type="submit" disabled={busy || !action.trim()}>Действовать</button>
              <button
                type="button"
                className="ghost"
                disabled={busy}
                onClick={markAction}
                title="Обернуть выделенное в *звёздочки*: это действие, а не речь (Ctrl+I)"
              >
                *Действие*
              </button>
              <button
                type="button"
                className="ghost"
                disabled={busy || !canRegenerate}
                onClick={() => void turn.run(null)}
                title="Переписать последний ответ рассказчика"
              >
                Переписать
              </button>
            </div>
          </form>
          {turn.error && (
            <p className="error" role="alert">Рассказчик молчит: {turn.error}</p>
          )}
        </Panel>

        <aside className="cast">
          <CharacterList
            title="Спутники"
            empty="Ты странствуешь один."
            items={companions}
            openId={openId}
            onToggle={(id) => setOpenId(openId === id ? null : id)}
          />
          <CharacterList
            title="Встреченные"
            empty="Мир ещё никого не послал тебе навстречу."
            items={encountered}
            openId={openId}
            onToggle={(id) => setOpenId(openId === id ? null : id)}
          />
          {open && (
            <CharacterCard
              key={open.id}
              character={open}
              saving={updateCharacter.isPending}
              saveError={updateCharacter.isError ? updateCharacter.error.message : null}
              onSave={(card, done) => updateCharacter.mutate(card, { onSuccess: done })}
              isCompanion={companions.some((c) => c.id === open.id)}
              busy={setCompanion.isPending}
              onToggleCompanion={(join) => setCompanion.mutate({ id: open.id, join })}
              onClose={() => setOpenId(null)}
            />
          )}
        </aside>
      </div>
    </AppShell>
  );
}

function CharacterList(props: {
  title: string;
  empty: string;
  items: Character[];
  openId: string | null;
  onToggle: (id: string) => void;
}) {
  return (
    <section>
      <h3>{props.title} <small className="count">{props.items.length}</small></h3>
      {props.items.length === 0 ? (
        <p className="muted empty">{props.empty}</p>
      ) : (
        <ul className="companions">
          {props.items.map((c) => (
            <li key={c.id}>
              <button
                type="button"
                className={`companion ${props.openId === c.id ? "selected" : ""}`}
                aria-expanded={props.openId === c.id}
                onClick={() => props.onToggle(c.id)}
              >
                <span className="sigil" aria-hidden="true">{c.name[0]}</span>
                <div>
                  <strong>{c.name}</strong>
                  <small>{c.role}</small>
                  {c.origin === "generated" && <em>встречен в пути</em>}
                </div>
              </button>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

function CharacterCard(props: {
  character: Character;
  isCompanion: boolean;
  busy: boolean;
  saving: boolean;
  saveError: string | null;
  onSave: (card: Character, done: () => void) => void;
  onToggleCompanion: (join: boolean) => void;
  onClose: () => void;
}) {
  const c = props.character;
  const [draft, setDraft] = useState<Character | null>(null);
  const set = (k: "name" | "role" | "description" | "personality") => (v: string) =>
    setDraft((d) => (d ? { ...d, [k]: v } : d));

  if (draft) {
    return (
      <Panel className="character-card card-edit" as="section">
        <form
          onSubmit={(e) => {
            e.preventDefault();
            if (draft.name.trim()) props.onSave(draft, () => setDraft(null));
          }}
        >
          <h3>Правка карточки</h3>
          <label>
            Имя
            <input value={draft.name} onChange={(e) => set("name")(e.target.value)} aria-label="Имя персонажа" />
          </label>
          <label>
            Роль
            <input value={draft.role} onChange={(e) => set("role")(e.target.value)} />
          </label>
          <label>
            Описание
            <textarea rows={3} value={draft.description} onChange={(e) => set("description")(e.target.value)} />
          </label>
          <label>
            Характер и манера речи
            <textarea rows={3} value={draft.personality} onChange={(e) => set("personality")(e.target.value)} />
          </label>
          <small className="hint muted">Рассказчик и голос персонажа увидят новую карточку со следующего хода.</small>
          <div className="row">
            <button type="submit" disabled={props.saving || !draft.name.trim()}>
              {props.saving ? "Записываем…" : "Сохранить"}
            </button>
            <button type="button" className="ghost" onClick={() => setDraft(null)}>
              Отмена
            </button>
          </div>
          {props.saveError && <p className="error" role="alert">{props.saveError}</p>}
        </form>
      </Panel>
    );
  }

  return (
    <Panel className="character-card" as="section">
      <div className="row">
        <span className="sigil" aria-hidden="true">{c.name[0]}</span>
        <div className="grow">
          <h3>{c.name}</h3>
          <p className="muted char-role">{c.role}</p>
        </div>
        <button type="button" className="link" onClick={props.onClose} aria-label="Закрыть карточку">✕</button>
      </div>
      {c.description && <p>{c.description}</p>}
      {c.personality && (
        <p className="muted"><em>Характер:</em> {c.personality}</p>
      )}
      <div className="row">
        <button type="button" className="ghost" disabled={props.busy} onClick={() => props.onToggleCompanion(!props.isCompanion)}>
          {props.isCompanion ? "Отпустить" : "Позвать с собой"}
        </button>
        <button type="button" className="ghost" onClick={() => setDraft({ ...c })}>
          Править карточку
        </button>
      </div>
    </Panel>
  );
}
