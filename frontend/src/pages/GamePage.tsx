import { useEffect, useRef, useState, type FormEvent, type KeyboardEvent, type ReactNode, type RefObject } from "react";
import { Link, useParams } from "react-router";
import {
  useAutoScene,
  useCampaign,
  useDeleteCharacter,
  useDeleteMessage,
  useEditMessage,
  useRestart,
  useSetCompanion,
  useTurn,
  useUpdateCharacter,
  useWorld,
  type AutoProgress,
  type TurnProgress,
} from "../game/hooks";
import type { Backstage, Character, Message } from "../game/types";
import { parseMarkup, splitRemark, wrapAction } from "../game/markup";
import type { LiveLine } from "../game/api";
import { RichText as Paragraphs } from "../game/RichText";
import { AppShell, Panel } from "../ui";

function NarratorMessage({ message }: { message: Message }) {
  const meta = message.meta;
  // Answers written before characters spoke for themselves are one long manuscript.
  const single = !!meta && meta.intent === undefined;
  return (
    <div className={single || !meta ? "msg narrator manuscript" : "msg narrator line"}>
      <Paragraphs text={message.text} />
      {meta && (single ? <BackstageNotes meta={meta} /> : <LineNotes meta={meta} />)}
    </div>
  );
}

/** "Имя: (ремарка) реплика": a character's own line, in its own box. */
function Speech({ name, text, children }: { name: string; text: string; children?: ReactNode }) {
  const { remark, rest } = splitRemark(text);
  const [first = [], ...more] = parseMarkup(rest);
  return (
    <div className="msg npc line">
      <p>
        <span className="who">{name}:</span>{" "}
        {remark && <i className="remark">({remark})</i>}{remark && " "}
        {first.map((s, j) => (
          <span key={j} className={s.kind}>{s.text}</span>
        ))}
      </p>
      {more.map((segments, i) => (
        <p key={i}>
          {segments.map((s, j) => (
            <span key={j} className={s.kind}>{s.text}</span>
          ))}
        </p>
      ))}
      {children}
    </div>
  );
}

function NpcLine({ message }: { message: Message }) {
  return (
    <Speech name={message.meta?.speaker ?? "?"} text={message.text}>
      {message.meta && <LineNotes meta={message.meta} />}
    </Speech>
  );
}

/** What the director wanted from a line; on the first line of an answer, its whole plan. */
function LineNotes({ meta }: { meta: Backstage }) {
  const d = meta.director;
  const facts = meta.facts ?? [];
  if (!meta.intent && !meta.scene && !d && facts.length === 0) return null;
  return (
    <details className="backstage">
      <summary>За кулисами</summary>
      {meta.scene && <p><em>Сцена:</em> {meta.scene}</p>}
      {d?.hook && <p><em>Зацепка:</em> {d.hook}</p>}
      {d?.lines && d.lines.length > 0 && (
        <p>
          <em>Порядок:</em>{" "}
          {d.lines.map((l) => (l.speaker === "NARRATOR" ? "рассказчик" : l.speaker)).join(" → ")}
        </p>
      )}
      {meta.intent && <p><em>Замысел:</em> {meta.intent}</p>}
      {facts.length > 0 && (
        <details className="facts-used">
          <summary>Факты перед глазами: {facts.length}</summary>
          <ul>{facts.map((f, i) => <li key={i}>{f}</li>)}</ul>
        </details>
      )}
      {meta.encounterRolled !== undefined && (
        <p><em>Бросок встречи:</em> {meta.encounterRolled ? "выпала встреча" : "без встречи"}</p>
      )}
      {d?.error && <p className="error">Режиссёр: {d.error}</p>}
      {d?.new_npc_error && <p className="error">Генератор карточек: {d.new_npc_error}</p>}
    </details>
  );
}

/** A line being written or already written but not yet saved. */
function Live({ line }: { line: LiveLine }) {
  if (line.role === "npc") return <Speech name={line.name} text={line.text || "…"} />;
  if (!line.text) return null;
  return (
    <div className="msg narrator line">
      <Paragraphs text={line.text} />
    </div>
  );
}

/** God mode: the line being written right now. */
function LiveGodLine({ progress }: { progress: AutoProgress }) {
  return (
    <>
      {progress.current && <Live line={progress.current} />}
      {progress.status && <p className="msg pending">{progress.status}</p>}
    </>
  );
}

/** God mode: watch the characters, start and stop the scene, send the will of the gods. */
function GodControls(props: {
  defaultLimit: number;
  started: boolean;
  progress: AutoProgress | null;
  onRun: (limit: number, direction: string) => Promise<boolean>;
  onStop: () => void;
}) {
  const [limit, setLimit] = useState(props.defaultLimit);
  const [direction, setDirection] = useState("");
  const busy = props.progress !== null;
  const start = (e?: FormEvent) => {
    e?.preventDefault();
    if (busy) return;
    const n = Math.min(200, Math.max(1, Math.round(limit) || props.defaultLimit));
    const text = direction.trim();
    setDirection("");
    void props.onRun(n, text).then((ok) => {
      if (!ok && text) setDirection(text);
    });
  };
  return (
    <form className="turn god-controls" onSubmit={start}>
      <textarea
        rows={2}
        value={direction}
        onChange={(e) => setDirection(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Enter" && !e.shiftKey) {
            e.preventDefault();
            start();
          }
        }}
        placeholder="Воля богов (необязательно): поворот событий, которому герои подчинятся. Например: «В ворота монастыря стучат»"
        aria-label="Воля богов"
        disabled={busy}
      />
      <div className="turn-actions">
        {busy ? (
          // Distinct keys: reusing one <button> would turn the stop click into a submit.
          <button key="stop" type="button" onClick={props.onStop} title="Остановить сцену; сказанное сохранится">
            Остановить
          </button>
        ) : (
          <button key="run" type="submit">{props.started ? "Продолжить" : "Пусть говорят"}</button>
        )}
        <label className="god-limit-inline" title="Сколько реплик напишут герои за эту сцену">
          <input
            type="number"
            min={1}
            max={200}
            value={limit}
            disabled={busy}
            onChange={(e) => setLimit(Number(e.target.value))}
            aria-label="Лимит реплик"
          />
          <span>реплик</span>
        </label>
        {busy && (
          <small className="muted god-count">
            {props.progress!.written} из {props.progress!.limit}
          </small>
        )}
      </div>
    </form>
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
  /** Asks to delete this line and everything after it. */
  onDelete: () => void;
  doomed: boolean;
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
      <div className={props.doomed ? "msg player doomed" : "msg player"}>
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
          <button
            type="button"
            className="link line-delete"
            disabled={props.disabled}
            onClick={props.onDelete}
            aria-label="Удалить реплику"
            title="Стереть эту реплику и всё, что было после неё"
          >
            Удалить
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

/** Asks before the chronicle is cut at a line: what goes cannot be brought back. */
function RollbackConfirm(props: {
  count: number;
  busy: boolean;
  error: string | null;
  onConfirm: () => void;
  onCancel: () => void;
}) {
  const later = props.count - 1;
  return (
    <div className="rollback-confirm" role="alertdialog" aria-label="Стереть часть летописи">
      <p>
        <strong>
          Стереть эту запись{later > 0 ? ` и ${later} ${plural(later, "следующую", "следующие", "следующих")}` : ""}?
        </strong>{" "}
        Летопись вернётся к этому месту: уйдут и твои реплики, и ответы рассказчика, а персонажи,
        появившиеся позже, исчезнут. Вернуть стёртое нельзя.
      </p>
      <div className="row">
        <button type="button" className="danger" disabled={props.busy} onClick={props.onConfirm} autoFocus>
          {props.busy ? "Стираем…" : "Стереть"}
        </button>
        <button type="button" className="ghost" disabled={props.busy} onClick={props.onCancel}>
          Отмена
        </button>
      </div>
      {props.error && <p className="error" role="alert">{props.error}</p>}
    </div>
  );
}

function plural(n: number, one: string, few: string, many: string) {
  const d = n % 10;
  const h = n % 100;
  if (d === 1 && h !== 11) return one;
  if (d >= 2 && d <= 4 && (h < 12 || h > 14)) return few;
  return many;
}

/** God mode: the will of the gods the player sent; it can be taken back with what followed. */
function GodWill(props: { message: Message; disabled: boolean; doomed: boolean; onDelete: () => void }) {
  return (
    <div className={props.doomed ? "god-will-row doomed" : "god-will-row"}>
      <p className="msg system god-will">{props.message.text}</p>
      <button
        type="button"
        className="link line-delete"
        disabled={props.disabled}
        onClick={props.onDelete}
        aria-label="Удалить волю богов"
        title="Стереть эту волю богов и всё, что было после неё"
      >
        Удалить
      </button>
    </div>
  );
}

/** The turn being written right now: player's action, then the answer line by line. */
function LiveTurn({ progress, personaName }: { progress: TurnProgress; personaName: string }) {
  return (
    <>
      {progress.action !== null && (
        <div className="msg player">
          <span className="who">{personaName}</span>
          <Paragraphs text={progress.action} />
        </div>
      )}
      {progress.lines.map((line, i) => (
        <Live key={i} line={line} />
      ))}
      {progress.current && <Live line={progress.current} />}
      {progress.status && <p className="msg pending">{progress.status}</p>}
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
  const deleteMessage = useDeleteMessage(worldId);
  const deleteCharacter = useDeleteCharacter(worldId);
  const [doomFrom, setDoomFrom] = useState<string | null>(null);
  const auto = useAutoScene(worldId);

  const [action, setAction] = useState("");
  const [openId, setOpenId] = useState<string | null>(null);
  const endRef = useRef<HTMLDivElement>(null);
  const [inputRef, markAction] = useActionMarkup(action, setAction);

  const messages = campaign.data?.messages ?? [];
  const lastId = messages.at(-1)?.id;
  const streamed =
    (turn.progress?.lines.length ?? 0) +
    (turn.progress?.current?.text.length ?? 0) +
    (auto.progress?.current?.text.length ?? 0);
  useEffect(() => {
    endRef.current?.scrollIntoView?.({ behavior: "smooth", block: "end" });
  }, [lastId, streamed, turn.busy, auto.busy]);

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

  const god = world.data.godMode;
  const busy = turn.busy || auto.busy;
  const { companions } = campaign.data;
  const encountered = [...campaign.data.encountered, ...(turn.progress?.newcomers ?? [])];
  const persona = world.data.persona;
  const all = [...companions, ...encountered];
  const open = all.find((c) => c.id === openId) ?? null;
  // The last answer: the narration and characters' lines after the player's last line.
  const lastPlayer = messages.findLastIndex((m) => m.role === "player");
  const canRegenerate =
    !god &&
    lastPlayer >= 0 &&
    lastPlayer < messages.length - 1 &&
    messages.slice(lastPlayer + 1).every((m) => m.role === "narrator" || m.role === "npc");
  // While an answer is being rewritten, hide the old one.
  const shown = turn.progress?.action === null && canRegenerate ? messages.slice(0, lastPlayer + 1) : messages;
  // A line about to be deleted: it and everything after it are dimmed until confirmed.
  const doomIndex = doomFrom === null || busy ? -1 : messages.findIndex((m) => m.id === doomFrom);
  const askDelete = (id: string) => {
    deleteMessage.reset();
    setDoomFrom(id);
  };
  const confirmDelete = () => {
    if (doomFrom) deleteMessage.mutate(doomFrom, { onSuccess: () => setDoomFrom(null) });
  };

  const onSubmit = (e?: FormEvent) => {
    e?.preventDefault();
    const text = action.trim();
    if (!text || busy) return;
    setAction("");
    void turn.run(text).then((c) => {
      if (!c) setAction(text); // give the action back so it can be resent
    });
  };
  const answeredLineId = canRegenerate ? messages[lastPlayer].id : undefined;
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
          {god ? (
            <p className="muted">
              <span className="god-badge">Режим Бога</span> Ты наблюдаешь свыше;{" "}
              <strong className="persona-name">{persona.name}</strong> говорит сам, как и все остальные.
            </p>
          ) : (
            <p className="muted">
              Ты — <strong className="persona-name">{persona.name}</strong>
              {persona.summary && `, ${persona.summary.charAt(0).toLowerCase()}${persona.summary.slice(1)}`}
            </p>
          )}
        </div>
        <span className="spacer" />
        <div className="game-actions">
        <Link to={`/worlds/${worldId}/facts`} className="btn ghost" title="Что в этом мире истинно и кто об этом знает">
          Книга фактов
        </Link>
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
            {shown.length === 0 && !busy && (
              <p className="muted">{god ? "Летопись пуста. Дай героям слово." : "Летопись пуста. Сделай первый шаг."}</p>
            )}
            {shown.map((m, i) => {
              const doomed = doomIndex >= 0 && i >= doomIndex;
              const own = m.role === "player" || (m.role === "system" && !!m.meta?.god);
              const line =
                m.role === "narrator" ? (
                  <NarratorMessage message={m} />
                ) : m.role === "player" ? (
                  <PlayerLine
                    message={m}
                    personaName={world.data.persona.name}
                    answersLast={m.id === answeredLineId}
                    disabled={busy || deleteMessage.isPending}
                    saving={editMessage.isPending}
                    onSave={saveLine(m.id)}
                    onDelete={() => askDelete(m.id)}
                    doomed={doomed}
                  />
                ) : m.role === "npc" ? (
                  <NpcLine message={m} />
                ) : m.meta?.god ? (
                  <GodWill
                    message={m}
                    disabled={busy || deleteMessage.isPending}
                    doomed={doomed}
                    onDelete={() => askDelete(m.id)}
                  />
                ) : (
                  <p className="msg system">{m.text}</p>
                );
              return (
                <div key={m.id} className={doomed && !own ? "doomed" : undefined}>
                  {line}
                  {i === doomIndex && (
                    <RollbackConfirm
                      count={messages.length - doomIndex}
                      busy={deleteMessage.isPending}
                      error={deleteMessage.isError ? deleteMessage.error.message : null}
                      onConfirm={confirmDelete}
                      onCancel={() => setDoomFrom(null)}
                    />
                  )}
                </div>
              );
            })}
            {turn.progress && <LiveTurn progress={turn.progress} personaName={world.data.persona.name} />}
            {auto.progress && <LiveGodLine progress={auto.progress} />}
            <div ref={endRef} />
          </div>

          {god ? (
            <GodControls
              key={world.data.godReplyLimit}
              defaultLimit={world.data.godReplyLimit}
              started={messages.some((m) => m.role === "npc")}
              progress={auto.progress}
              onRun={auto.run}
              onStop={auto.stop}
            />
          ) : (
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
          )}
          {turn.error && (
            <p className="error" role="alert">Рассказчик молчит: {turn.error}</p>
          )}
          {campaign.data.memoryError && !busy && (
            <p className="memory-note" role="status">
              Ответ сохранён, но факты из него ещё не записаны ({campaign.data.memoryError}). Летописец попробует снова
              на следующем ходу; можно и вручную, в <Link to={`/worlds/${worldId}/facts`}>книге фактов</Link>.
            </p>
          )}
          {auto.error && (
            <p className="error" role="alert">Сцена прервалась: {auto.error}</p>
          )}
        </Panel>

        <aside className="cast">
          {god && (
            <section>
              <h3>Главный герой</h3>
              <div className="companion persona-card">
                <span className="sigil" aria-hidden="true">{persona.name[0]}</span>
                <div>
                  <strong>{persona.name}</strong>
                  <small>{persona.summary}</small>
                  <em>
                    управляется ИИ · <Link to={`/worlds/${worldId}/edit`}>править</Link>
                  </em>
                </div>
              </div>
            </section>
          )}
          <CharacterList
            title="Спутники"
            empty={god ? "Герой странствует один." : "Ты странствуешь один."}
            items={companions}
            openId={openId}
            onToggle={(id) => setOpenId(openId === id ? null : id)}
          />
          <CharacterList
            title="Встреченные"
            empty={god ? "Мир ещё никого не послал навстречу." : "Мир ещё никого не послал тебе навстречу."}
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
              inWorld={world.data.companions.some((c) => c.id === open.id)}
              deleting={deleteCharacter.isPending}
              deleteError={
                deleteCharacter.isError && deleteCharacter.variables === open.id ? deleteCharacter.error.message : null
              }
              onDelete={() => deleteCharacter.mutate(open.id, { onSuccess: () => setOpenId(null) })}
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
  /** An initial companion of the world: a restart brings them back. */
  inWorld: boolean;
  deleting: boolean;
  deleteError: string | null;
  onDelete: () => void;
  onClose: () => void;
}) {
  const c = props.character;
  const [draft, setDraft] = useState<Character | null>(null);
  const [confirming, setConfirming] = useState(false);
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
        {!confirming && (
          <button type="button" className="ghost danger-ghost" onClick={() => setConfirming(true)}>
            Удалить
          </button>
        )}
      </div>
      {confirming && (
        <div className="rollback-confirm" role="alertdialog" aria-label="Удалить персонажа">
          <p>
            <strong>Вычеркнуть персонажа «{c.name}» из этой истории?</strong> Карточка исчезнет, и
            рассказчик перестанет его знать; уже сказанное останется в летописи.
            {props.inWorld && " Начальный спутник останется в описании мира и вернётся, если начать заново."}
          </p>
          <div className="row">
            <button type="button" className="danger" disabled={props.deleting} onClick={props.onDelete} autoFocus>
              {props.deleting ? "Вычёркиваем…" : "Вычеркнуть"}
            </button>
            <button type="button" className="ghost" disabled={props.deleting} onClick={() => setConfirming(false)}>
              Отмена
            </button>
          </div>
          {props.deleteError && <p className="error" role="alert">{props.deleteError}</p>}
        </div>
      )}
    </Panel>
  );
}
