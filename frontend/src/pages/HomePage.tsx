import { useCurrentUser, useLogout } from "../auth/useAuth";

export function HomePage() {
  const { data: user } = useCurrentUser();
  const logout = useLogout();

  return (
    <div className="app">
      <header className="topbar">
        <strong>World Quest</strong>
        <span className="spacer" />
        <span className="muted">{user?.username}</span>
        <button className="link" onClick={() => logout.mutate()} disabled={logout.isPending}>
          Выйти
        </button>
      </header>
      <main className="content">
        <h1>Мои миры</h1>
        <p className="muted">Здесь появятся миры и кампании. Создание мира — следующий этап.</p>
      </main>
    </div>
  );
}
