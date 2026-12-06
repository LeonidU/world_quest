import { useEffect, useRef, useState, type FormEvent, type KeyboardEvent } from "react";
import { Link, useParams } from "react-router";
import { useCampaign, useRegenerate, useRestart, useSendTurn, useSetCompanion, useWorld } from "../mock/hooks";
import type { Character, Message } from "../mock/types";
import { AppShell, Panel, StubNote } from "../ui";

const ANIMATE = import.meta.env.MODE !== "test";

/**
 * Reveals text gradually, the way a streamed LLM answer will arrive.
 * The caller remounts the component (via `key`) to restart the animation.
 */
function useTypewriter(text: string, active: boolean) {
  const [shown, setShown] = useState(active ? 0 : text.length);
  useEffect(() => {
    if (!active) return;
    const timer = setInterval(() => {
      setShown((n) => {
        if (n >= text.length) {
          clearInterval(timer);
          return n;
        }
        return n + 3;
      });
    }, 16);
    return () => clearInterval(timer);
  }, [text, active]);
  return text.slice(0, shown);
}

function Paragraphs({ text }: { text: string }) {
  return text.split(/\n{2,}/).map((p, i) => <p key={i}>{p}</p>);
}

function NarratorMessage({ message, animate }: { message: Message; animate: boolean }) {
  const text = useTypewriter(message.text, animate);
  return (
    <div className="msg narrator manuscript">
      <Paragraphs text={text} />
    </div>
  );
}

export function GamePage() {
  const { worldId = "" } = useParams();
  const world = useWorld(worldId);
  const campaign = useCampaign(worldId);
  const send = useSendTurn(worldId);
  const regenerate = useRegenerate(worldId);
  const restart = useRestart(worldId);
  const setCompanion = useSetCompanion(worldId);

  const [action, setAction] = useState("");
  const [openId, setOpenId] = useState<string | null>(null);
  const [freshId, setFreshId] = useState<string | null>(null);
  const endRef = useRef<HTMLDivElement>(null);

  const messages = campaign.data?.messages ?? [];
  const lastId = messages.at(-1)?.id;
  useEffect(() => {
    endRef.current?.scrollIntoView?.({ behavior: "smooth", block: "end" });
  }, [lastId]);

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

  const busy = send.isPending || regenerate.isPending;
  const { companions, encountered } = campaign.data;
  const all = [...companions, ...encountered];
  const open = all.find((c) => c.id === openId) ?? null;
  const canRegenerate = messages.at(-1)?.role === "narrator" && messages.length > 1;

  const markFresh = (c: { messages: Message[] }) => ANIMATE && setFreshId(c.messages.at(-1)?.id ?? null);

  const onSubmit = (e?: FormEvent) => {
    e?.preventDefault();
    const text = action.trim();
    if (!text || busy) return;
    send.mutate(text, { onSuccess: (c) => { setAction(""); markFresh(c); } });
  };
  const onKeyDown = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && !e.shiftKey) {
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
        <button
          className="ghost"
          onClick={() => {
            if (window.confirm("Начать летопись заново? Вся история этого прохождения будет стёрта.")) restart.mutate();
          }}
        >
          Начать заново
        </button>
      </div>
      <StubNote>Заглушка: рассказчик отвечает заготовками, иногда приводя нового NPC.</StubNote>

      <div className="game">
        <Panel className="story">
          <div className="log" aria-live="polite">
            {messages.length === 0 && <p className="muted">Летопись пуста. Сделай первый шаг.</p>}
            {messages.map((m) =>
              m.role === "narrator" ? (
                <NarratorMessage key={m.id === freshId ? `${m.id}-fresh` : m.id} message={m} animate={m.id === freshId} />
              ) : m.role === "player" ? (
                <div key={m.id} className="msg player">
                  <span className="who">{world.data.persona.name}</span>
                  <Paragraphs text={m.text} />
                </div>
              ) : (
                <p key={m.id} className="msg system">{m.text}</p>
              ),
            )}
            {busy && <p className="msg pending">Перо скрипит по пергаменту…</p>}
            <div ref={endRef} />
          </div>

          <form className="turn" onSubmit={onSubmit}>
            <textarea
              rows={3}
              value={action}
              onChange={(e) => setAction(e.target.value)}
              onKeyDown={onKeyDown}
              placeholder="Что ты делаешь? Enter отправит, Shift+Enter перенесёт строку"
              aria-label="Твой ход"
              disabled={busy}
            />
            <div className="turn-actions">
              <button type="submit" disabled={busy || !action.trim()}>Действовать</button>
              <button
                type="button"
                className="ghost"
                disabled={busy || !canRegenerate}
                onClick={() => regenerate.mutate(undefined, { onSuccess: markFresh })}
                title="Переписать последний ответ рассказчика"
              >
                Переписать
              </button>
            </div>
          </form>
          {(send.isError || regenerate.isError) && (
            <p className="error" role="alert">Рассказчик молчит. Попробуй ещё раз.</p>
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
              character={open}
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
  onToggleCompanion: (join: boolean) => void;
  onClose: () => void;
}) {
  const c = props.character;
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
        <button type="button" className="ghost" disabled title="Появится вместе с бэкендом">
          Править карточку
        </button>
      </div>
    </Panel>
  );
}
