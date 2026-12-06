import { Link } from "react-router";
import { useDeleteWorld, useWorlds } from "../mock/hooks";
import { AppShell, Ornament, Panel, StubNote } from "../ui";

export function HomePage() {
  const { data: worlds, isPending } = useWorlds();
  const remove = useDeleteWorld();

  return (
    <AppShell>
      <div className="page-head">
        <h1>Мои миры</h1>
        <span className="spacer" />
        <Link to="/worlds/new" className="btn">Создать мир</Link>
      </div>
      <Ornament glyph="❦" />
      <StubNote>Миры пока хранятся только в этом браузере: сервер для них ещё не готов.</StubNote>

      {isPending && <p className="muted">Отпираем библиотеку…</p>}

      {worlds && worlds.length === 0 && (
        <Panel className="empty-state">
          <div className="manuscript">
            <p>
              Полки библиотеки пока пусты. Здесь, под сводами, будут храниться твои миры: их летописи, их
              обитатели и тайны, которые они не спешат открывать. Каждый мир начинается с трёх вещей:
              того, кто странствует, земли, по которой он идёт, и спутников, что идут рядом.
            </p>
          </div>
          <div className="actions">
            <Link to="/worlds/new" className="btn">Начать летопись</Link>
          </div>
        </Panel>
      )}

      {worlds && worlds.length > 0 && (
        <ul className="world-list">
          {worlds.map((w) => (
            <li key={w.id}>
              <Panel as="article" className="world-card">
                <h2>{w.title}</h2>
                {w.tone && <p className="tone">{w.tone}</p>}
                <p className="desc">{w.description}</p>
                <p className="muted meta">
                  Странник: {w.persona.name} · Спутников: {w.companions.length} · Записей в лорбуке: {w.lorebook.length}
                </p>
                <div className="row">
                  <Link to={`/worlds/${w.id}/play`} className="btn">Войти в мир</Link>
                  <button
                    className="ghost"
                    onClick={() => {
                      if (window.confirm(`Сжечь летопись «${w.title}»? Это нельзя отменить.`)) remove.mutate(w.id);
                    }}
                  >
                    Удалить
                  </button>
                </div>
              </Panel>
            </li>
          ))}
        </ul>
      )}
    </AppShell>
  );
}
