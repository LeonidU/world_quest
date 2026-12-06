import type { ReactNode } from "react";
import { NavLink } from "react-router";
import { useCurrentUser, useLogout } from "../auth/useAuth";
import { Brand } from "./Brand";

/** Top bar with navigation, shared by every screen behind the login. */
export function AppShell({ children, wide = false }: { children: ReactNode; wide?: boolean }) {
  const { data: user } = useCurrentUser();
  const logout = useLogout();

  return (
    <div className="app">
      <header className="topbar">
        <NavLink to="/" className="brand-link" aria-label="На главную">
          <Brand />
        </NavLink>
        <nav className="mainnav">
          <NavLink to="/" end>Миры</NavLink>
          <NavLink to="/worlds/new">Новый мир</NavLink>
          <NavLink to="/settings">Настройки</NavLink>
        </nav>
        <span className="spacer" />
        <span className="user">{user?.username}</span>
        <button className="ghost" onClick={() => logout.mutate()} disabled={logout.isPending}>
          Выйти
        </button>
      </header>
      <main className={wide ? "content wide" : "content"}>{children}</main>
    </div>
  );
}

/** Small banner that marks a screen as running on stub data. */
export function StubNote({ children }: { children: ReactNode }) {
  return (
    <p className="stub-note" role="note">
      <span aria-hidden="true">☩</span> {children}
    </p>
  );
}
