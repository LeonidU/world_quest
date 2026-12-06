import createClient from "openapi-fetch";
import type { components, paths } from "./schema";

export type User = components["schemas"]["UserOut"];

// Same origin: Vite proxies /api in dev, nginx does it in production.
// The session lives in an httpOnly cookie, so nothing is stored in JS.
export const api = createClient<paths>({
  baseUrl: window.location.origin,
  credentials: "same-origin",
  // Resolve fetch at call time (lets tests stub it).
  fetch: (request) => globalThis.fetch(request),
});

/** Turns a FastAPI error body into a message a person can read. */
export function errorMessage(error: unknown, fallback = "Что-то пошло не так"): string {
  if (error && typeof error === "object" && "detail" in error) {
    const detail = (error as { detail: unknown }).detail;
    if (typeof detail === "string") return translate(detail);
    if (Array.isArray(detail) && detail.length > 0) {
      const first = detail[0] as { loc?: unknown[]; msg?: string };
      const field = first.loc?.at(-1);
      return field ? `${fieldName(String(field))}: ${first.msg ?? "неверное значение"}` : fallback;
    }
  }
  return fallback;
}

const MESSAGES: Record<string, string> = {
  "Invalid login or password": "Неверный логин или пароль",
  "Username or email is already taken": "Имя пользователя или email уже заняты",
  "Too many failed attempts, try again later": "Слишком много неудачных попыток, попробуй позже",
  "Not authenticated": "Нужно войти",
};

function translate(detail: string): string {
  return MESSAGES[detail] ?? detail;
}

function fieldName(field: string): string {
  return { username: "Имя пользователя", email: "Email", password: "Пароль", login: "Логин" }[field] ?? field;
}
