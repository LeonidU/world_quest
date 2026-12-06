import { useCurrentUser, useLogout } from "../auth/useAuth";
import { Brand, Ornament, Panel } from "../ui";

export function HomePage() {
  const { data: user } = useCurrentUser();
  const logout = useLogout();

  return (
    <div className="app">
      <header className="topbar">
        <Brand />
        <span className="spacer" />
        <span className="user">{user?.username}</span>
        <button className="ghost" onClick={() => logout.mutate()} disabled={logout.isPending}>
          Выйти
        </button>
      </header>
      <main className="content">
        <div className="page-head">
          <h1>Мои миры</h1>
        </div>
        <Ornament glyph="❦" />
        <Panel className="empty-state">
          <div className="manuscript">
            <p>
              Полки библиотеки пока пусты. Здесь, под сводами, будут храниться твои миры: их летописи, их
              обитатели и тайны, которые они не спешат открывать. Каждый мир начинается с трёх вещей:
              того, кто странствует, земли, по которой он идёт, и спутников, что идут рядом.
            </p>
          </div>
          <p className="muted note">Создание мира появится на следующем этапе.</p>
          <div className="actions">
            <button disabled title="Появится на следующем этапе">
              Начать летопись
            </button>
          </div>
        </Panel>
      </main>
    </div>
  );
}
