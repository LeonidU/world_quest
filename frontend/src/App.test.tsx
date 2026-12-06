import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";
import { App } from "./App";

function json(status: number, body: unknown) {
  return new Response(body === null ? null : JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

const USER = { id: "1", username: "leonid", email: "leo@example.com", created_at: "2026-12-06T00:00:00Z" };

function renderApp(path: string) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[path]}>
        <App />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

function mockFetch(handler: (url: string, init: Request) => Response) {
  const fn = vi.fn(async (input: RequestInfo | URL) => {
    const req = input instanceof Request ? input : new Request(String(input));
    return handler(new URL(req.url).pathname, req);
  });
  vi.stubGlobal("fetch", fn);
  return fn;
}

afterEach(() => vi.unstubAllGlobals());

describe("auth flow", () => {
  it("redirects anonymous users to the login page", async () => {
    mockFetch(() => json(401, { detail: "Not authenticated" }));
    renderApp("/");
    expect(await screen.findByRole("heading", { name: "Вход" })).toBeInTheDocument();
  });

  it("logs in and shows the home page", async () => {
    let loggedIn = false;
    mockFetch((path) => {
      if (path === "/api/auth/login") {
        loggedIn = true;
        return json(200, USER);
      }
      return loggedIn ? json(200, USER) : json(401, { detail: "Not authenticated" });
    });
    renderApp("/login");
    const user = userEvent.setup();
    await user.type(await screen.findByLabelText("Имя пользователя или email"), "leonid");
    await user.type(screen.getByLabelText("Пароль"), "correct horse");
    await user.click(screen.getByRole("button", { name: "Войти" }));
    expect(await screen.findByRole("heading", { name: "Мои миры" })).toBeInTheDocument();
    expect(screen.getByText("leonid")).toBeInTheDocument();
  });

  it("shows a translated error on bad credentials", async () => {
    mockFetch((path) =>
      path === "/api/auth/login"
        ? json(401, { detail: "Invalid login or password" })
        : json(401, { detail: "Not authenticated" }),
    );
    renderApp("/login");
    const user = userEvent.setup();
    await user.type(await screen.findByLabelText("Имя пользователя или email"), "leonid");
    await user.type(screen.getByLabelText("Пароль"), "wrong");
    await user.click(screen.getByRole("button", { name: "Войти" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Неверный логин или пароль");
  });

  it("checks that the two passwords match before registering", async () => {
    const fetchMock = mockFetch(() => json(401, { detail: "Not authenticated" }));
    renderApp("/register");
    const user = userEvent.setup();
    await user.type(await screen.findByLabelText("Имя пользователя"), "leonid");
    await user.type(screen.getByLabelText("Email"), "leo@example.com");
    await user.type(screen.getByLabelText("Пароль (не короче 8 символов)"), "correct horse");
    await user.type(screen.getByLabelText("Пароль ещё раз"), "different one");
    await user.click(screen.getByRole("button", { name: "Создать аккаунт" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Пароли не совпадают");
    const calls = fetchMock.mock.calls.map(([input]) => String((input as Request).url ?? input));
    expect(calls.some((u) => u.includes("/api/auth/register"))).toBe(false);
  });
});
