import { useState, type FormEvent } from "react";
import { Link, useLocation, useNavigate } from "react-router";
import { useLogin } from "../auth/useAuth";
import { Brand, Ornament, Panel } from "../ui";

export function LoginPage() {
  const [login, setLogin] = useState("");
  const [password, setPassword] = useState("");
  const mutation = useLogin();
  const navigate = useNavigate();
  const location = useLocation();
  const from = (location.state as { from?: string } | null)?.from ?? "/";

  const onSubmit = (e: FormEvent) => {
    e.preventDefault();
    mutation.mutate({ login, password }, { onSuccess: () => navigate(from, { replace: true }) });
  };

  return (
    <main className="auth-page">
      <Panel arched className="auth-card">
        <header>
          <h1><Brand size="lg" /></h1>
          <h2>Вход</h2>
        </header>
        <Ornament />
        <form onSubmit={onSubmit}>
          <label>
            Имя пользователя или email
            <input value={login} onChange={(e) => setLogin(e.target.value)} autoComplete="username" required />
          </label>
          <label>
            Пароль
            <input
              type="password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              autoComplete="current-password"
              required
            />
          </label>
          {mutation.isError && <p className="error" role="alert">{mutation.error.message}</p>}
          <button type="submit" disabled={mutation.isPending}>
            {mutation.isPending ? "Входим…" : "Войти"}
          </button>
        </form>
        <p className="muted switch">
          Нет аккаунта? <Link to="/register">Зарегистрироваться</Link>
        </p>
      </Panel>
      <p className="motto">Что записано во тьме, прочтётся при свече.</p>
    </main>
  );
}
