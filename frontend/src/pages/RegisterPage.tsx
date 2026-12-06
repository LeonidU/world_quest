import { useState, type FormEvent } from "react";
import { Link, useNavigate } from "react-router";
import { useRegister } from "../auth/useAuth";
import { Brand, Ornament, Panel } from "../ui";

export function RegisterPage() {
  const [username, setUsername] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [password2, setPassword2] = useState("");
  const [localError, setLocalError] = useState<string | null>(null);
  const mutation = useRegister();
  const navigate = useNavigate();

  const onSubmit = (e: FormEvent) => {
    e.preventDefault();
    if (password !== password2) {
      setLocalError("Пароли не совпадают");
      return;
    }
    setLocalError(null);
    mutation.mutate({ username, email, password }, { onSuccess: () => navigate("/", { replace: true }) });
  };

  const error = localError ?? (mutation.isError ? mutation.error.message : null);

  return (
    <main className="auth-page">
      <Panel arched className="auth-card">
        <header>
          <h1><Brand size="lg" /></h1>
          <h2>Регистрация</h2>
        </header>
        <Ornament />
        <form onSubmit={onSubmit}>
          <label>
            Имя пользователя
            <input
              value={username}
              onChange={(e) => setUsername(e.target.value)}
              autoComplete="username"
              minLength={3}
              maxLength={32}
              pattern="[A-Za-z0-9_]+"
              title="Латиница, цифры и _, от 3 до 32 символов"
              required
            />
          </label>
          <label>
            Email
            <input type="email" value={email} onChange={(e) => setEmail(e.target.value)} autoComplete="email" required />
          </label>
          <label>
            Пароль (не короче 8 символов)
            <input
              type="password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              autoComplete="new-password"
              minLength={8}
              maxLength={128}
              required
            />
          </label>
          <label>
            Пароль ещё раз
            <input
              type="password"
              value={password2}
              onChange={(e) => setPassword2(e.target.value)}
              autoComplete="new-password"
              required
            />
          </label>
          {error && <p className="error" role="alert">{error}</p>}
          <button type="submit" disabled={mutation.isPending}>
            {mutation.isPending ? "Создаём…" : "Создать аккаунт"}
          </button>
        </form>
        <p className="muted switch">
          Уже есть аккаунт? <Link to="/login">Войти</Link>
        </p>
      </Panel>
      <p className="motto">Что записано во тьме, прочтётся при свече.</p>
    </main>
  );
}
