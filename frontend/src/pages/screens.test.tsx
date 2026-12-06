import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "../App";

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

beforeEach(() => {
  localStorage.clear();
  vi.stubGlobal(
    "fetch",
    vi.fn(async () => new Response(JSON.stringify(USER), { status: 200, headers: { "Content-Type": "application/json" } })),
  );
});
afterEach(() => vi.unstubAllGlobals());

describe("home", () => {
  it("lists the sample world", async () => {
    renderApp("/");
    expect(await screen.findByRole("heading", { name: "Обитель Святого Мавра" })).toBeInTheDocument();
  });
});

describe("world creation", () => {
  it("sends the user back to the step with a missing field, then creates the world", async () => {
    renderApp("/worlds/new");
    const user = userEvent.setup();
    await user.click(await screen.findByRole("tab", { name: /Мир/ }));
    await user.type(screen.getByLabelText("Название"), "Соляные копи");
    await user.type(screen.getByLabelText("Описание мира"), "Подземный город шахтёров.");
    await user.click(screen.getByRole("button", { name: "Создать мир" }));

    // Persona name is missing: the persona tab opens with the error.
    expect(await screen.findByText("Дай страннику имя")).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: /Странник/ })).toHaveAttribute("aria-selected", "true");

    await user.type(screen.getByLabelText(/^Имя/), "Ганс");
    await user.click(screen.getByRole("tab", { name: /Спутники/ }));
    await user.click(screen.getByRole("button", { name: "+ Спутник вручную" }));
    await user.type(screen.getByLabelText("Имя спутника 1"), "Грета");
    await user.click(screen.getByRole("button", { name: "Создать мир" }));

    expect(await screen.findByRole("heading", { name: "Соляные копи" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Грета/ })).toBeInTheDocument();
  });
});

describe("game", () => {
  it("shows the player's action and the narrator's answer", async () => {
    renderApp("/worlds/sample-st-maur/play");
    const user = userEvent.setup();
    const input = await screen.findByLabelText("Твой ход");
    await user.type(input, "Я закрываю дверь");
    await user.click(screen.getByRole("button", { name: "Действовать" }));
    expect(await screen.findByText("Я закрываю дверь")).toBeInTheDocument();
    expect(document.querySelectorAll(".msg.narrator")).toHaveLength(2);
  });

  it("opens a character card and lets the companion leave", async () => {
    renderApp("/worlds/sample-st-maur/play");
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: /Ильза/ }));
    const card = document.querySelector(".character-card") as HTMLElement;
    await user.click(within(card).getByRole("button", { name: "Отпустить" }));
    expect(await screen.findByText("Ильза покидает отряд.")).toBeInTheDocument();
  });
});

describe("settings", () => {
  it("binds a provider to a role and keeps only a hint of the key", async () => {
    renderApp("/settings");
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "+ Anthropic" }));
    await user.type(screen.getByLabelText("Ключ API провайдера 1"), "sk-secret-1234");
    await user.selectOptions(screen.getByLabelText("Провайдер: Генератор карточек NPC"), "Anthropic");
    await user.click(screen.getByRole("button", { name: "Сохранить" }));

    expect(await screen.findByText("Сохранено")).toBeInTheDocument();
    expect(screen.getByLabelText("Ключ API провайдера 1")).toHaveAttribute("placeholder", "сохранён, …1234");
    expect(JSON.stringify({ ...localStorage })).not.toContain("sk-secret");
  });
});
