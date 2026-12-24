import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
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

/* ---------- A tiny in-memory backend behind the fetch stub ---------- */

const WORLD = {
  id: "w1",
  title: "Обитель Святого Мавра",
  tone: "Готический детектив",
  description: "Горный монастырь.",
  opening: "Колокол отзвонил к повечерию.",
  lorebook: [],
  persona: { name: "Мартин", summary: "Клирик.", appearance: "", backstory: "" },
  companions: [
    { id: "c1", name: "Брат Амвросий", role: "Хранитель", description: "", personality: "", origin: "initial" },
    { id: "c2", name: "Ильза", role: "Травница", description: "", personality: "", origin: "initial" },
  ],
  godMode: false,
  godReplyLimit: 12,
  createdAt: "2026-12-06T12:00:00Z",
};

type Json = Record<string, unknown>;
let db: { worlds: Json[]; campaign: Json; book: Json; settings: Json; lastSettingsBody: string; lastAutoBody?: string };

function freshDb() {
  return {
    worlds: [structuredClone(WORLD) as Json],
    campaign: {
      worldId: "w1",
      messages: [{ id: "m1", role: "narrator", text: WORLD.opening, createdAt: "", meta: null }],
      companions: structuredClone(WORLD.companions),
      encountered: [],
    } as Json,
    book: {
      facts: [
        {
          id: "f1", kind: "location", subject: "Ильза", object: "сад", state: null, text: "Ильза в саду", pinned: false,
          knownBy: ["e1", "e2"], manual: false, source: "Ильза выходит в сад.", supersededBy: "f2",
        },
        {
          id: "f2", kind: "location", subject: "Ильза", object: "крипта", state: null, text: "Ильза в крипте", pinned: false,
          knownBy: ["e2"], manual: false, source: "Ильза спускается.", supersededBy: null,
        },
      ],
      characters: [{ id: "e1", name: "Мартин" }, { id: "e2", name: "Ильза" }],
      names: ["Ильза", "Мартин", "крипта", "сад"],
      pending: 0,
      error: null,
      enabled: true,
    } as Json,
    settings: {
      providers: [],
      roles: Object.fromEntries(
        ["director", "narrator", "npc_voice", "npc_cards", "fact_keeper"].map((k) => [k, { providerId: null, model: "", temperature: 0.8 }]),
      ),
    } as Json,
    lastSettingsBody: "",
  };
}

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

async function fakeServer(input: RequestInfo | URL, init?: RequestInit): Promise<Response> {
  const req = input instanceof Request ? input : new Request(new URL(String(input), "http://localhost"), init);
  const path = new URL(req.url).pathname;
  const body = req.method === "GET" ? null : await req.text();
  const key = `${req.method} ${path}`;
  const campaign = db.campaign as { messages: Json[]; companions: Json[]; encountered: Json[] };

  if (key === "GET /api/auth/me") return json(USER);
  if (key === "GET /api/worlds") return json(db.worlds);
  if (key === "POST /api/worlds") {
    const w = { ...JSON.parse(body!), id: "w2", createdAt: "" };
    db.worlds.unshift(w);
    return json(w, 201);
  }
  if (key === "GET /api/worlds/w1" || key === "GET /api/worlds/w2") return json(db.worlds.find((w) => path.endsWith(String(w.id))));
  if (key === "GET /api/worlds/w2/campaign")
    return json({ worldId: "w2", messages: [], companions: (db.worlds[0] as Json).companions, encountered: [] });
  if (key === "GET /api/worlds/w1/campaign") return json(db.campaign);
  if (key === "POST /api/worlds/w1/campaign/turn") {
    const { action } = JSON.parse(body!);
    campaign.messages.push({ id: "p", role: "player", text: action, createdAt: "" });
    const narration = { role: "narrator", text: "Свеча гаснет.", meta: { intent: "темнеет", scene: "Темнеет" } };
    const speech = {
      role: "npc",
      text: "(шёпотом) Не здесь, странник.",
      meta: { intent: "предостеречь", scene: "Темнеет", speaker: "Брат Амвросий", characterId: "c1" },
    };
    campaign.messages.push(
      { id: "n", createdAt: "", ...narration, meta: { ...narration.meta, director: { scene: "Темнеет" }, encounterRolled: false } },
      { id: "v", createdAt: "", ...speech },
    );
    const sse = [
      ["status", { text: "Режиссёр обдумывает сцену…" }],
      ["line_start", { role: "narrator", name: "Рассказчик", characterId: null }],
      ["delta", { text: "Свеча " }],
      ["delta", { text: "гаснет." }],
      ["line", narration],
      ["line_start", { role: "npc", name: "Брат Амвросий", characterId: "c1" }],
      ["delta", { text: "(шёпотом) Не здесь, странник." }],
      ["line", speech],
      ["done", db.campaign],
    ]
      .map(([e, d]) => `event: ${e}\ndata: ${JSON.stringify(d)}\n\n`)
      .join("");
    return new Response(sse, { headers: { "Content-Type": "text/event-stream" } });
  }
  if (key === "POST /api/worlds/w1/campaign/auto") {
    db.lastAutoBody = body!;
    const { direction } = JSON.parse(body!);
    if (direction) campaign.messages.push({ id: "g", role: "system", text: `Воля богов: ${direction}`, createdAt: "", meta: { god: true } });
    const said = [
      { id: "l1", role: "npc", text: "*Хмурится.* Кто там?", createdAt: "", meta: { speaker: "Мартин", characterId: "persona", intent: "спросить" } },
      { id: "l2", role: "npc", text: "Не открывай.", createdAt: "", meta: { speaker: "Брат Амвросий", characterId: "c1", intent: "предостеречь" } },
    ];
    campaign.messages.push(...said);
    const sse = [
      ["status", { text: "Режиссёр обдумывает сцену…" }],
      ["line_start", { role: "npc", name: "Мартин", characterId: "persona" }],
      ["delta", { text: "*Хмурится.* Кто там?" }],
      ["line", said[0]],
      ["line_start", { role: "npc", name: "Брат Амвросий", characterId: "c1" }],
      ["delta", { text: "Не открывай." }],
      ["line", said[1]],
      ["done", db.campaign],
    ]
      .map(([e, d]) => `event: ${e}\ndata: ${JSON.stringify(d)}\n\n`)
      .join("");
    return new Response(sse, { headers: { "Content-Type": "text/event-stream" } });
  }
  if (key === "POST /api/worlds/w1/campaign/regenerate") {
    const at = campaign.messages.findLastIndex((m) => m.role === "player");
    const line = campaign.messages[at];
    campaign.messages = [
      ...campaign.messages.slice(0, at + 1),
      { id: "n2", role: "narrator", text: `Ответ на «${line.text}».`, createdAt: "", meta: { intent: "" } },
    ];
    const sse = [["delta", { text: "…" }], ["done", db.campaign]]
      .map(([e, d]) => `event: ${e}\ndata: ${JSON.stringify(d)}\n\n`)
      .join("");
    return new Response(sse, { headers: { "Content-Type": "text/event-stream" } });
  }
  if (key.startsWith("PUT /api/worlds/w1/campaign/messages/")) {
    const m = campaign.messages.find((x) => path.endsWith(`/${String(x.id)}`))!;
    m.text = JSON.parse(body!).text;
    m.meta = { edited: true };
    return json(db.campaign);
  }
  if (key.startsWith("DELETE /api/worlds/w1/campaign/messages/")) {
    const at = campaign.messages.findIndex((x) => path.endsWith(`/${String(x.id)}`));
    campaign.messages = campaign.messages.slice(0, at);
    return json(db.campaign);
  }
  if (key.startsWith("DELETE /api/worlds/w1/campaign/characters/")) {
    const gone = (x: Json) => path.endsWith(`/${String(x.id)}`);
    campaign.companions = campaign.companions.filter((x) => !gone(x));
    campaign.encountered = campaign.encountered.filter((x) => !gone(x));
    return json(db.campaign);
  }
  if (key === "POST /api/worlds/w1/campaign/companions") {
    const { characterId, join } = JSON.parse(body!);
    const c = campaign.companions.find((x) => x.id === characterId)!;
    if (!join) {
      campaign.companions = campaign.companions.filter((x) => x !== c);
      campaign.encountered.push(c);
      campaign.messages.push({ id: "s", role: "system", text: `${c.name} покидает отряд.`, createdAt: "" });
    }
    return json(db.campaign);
  }
  if (key === "PUT /api/worlds/w1") {
    const w = { ...JSON.parse(body!), id: "w1", createdAt: "" };
    db.worlds[0] = w;
    return json(w);
  }
  if (key.startsWith("PUT /api/worlds/w1/campaign/characters/")) {
    const card = JSON.parse(body!) as Json;
    const swap = (xs: Json[]) => xs.map((x) => (x.id === card.id ? card : x));
    campaign.companions = swap(campaign.companions);
    campaign.encountered = swap(campaign.encountered);
    return json(db.campaign);
  }
  const facts = "/api/worlds/w1/campaign/facts";
  if (key === `GET ${facts}`) return json(db.book);
  if (key === `POST ${facts}`) {
    const added = { ...JSON.parse(body!), id: "f3", manual: true, source: null, supersededBy: null };
    db.book = { ...db.book, facts: [...(db.book.facts as Json[]), added] };
    return json(db.book, 201);
  }
  if (key.startsWith(`PUT ${facts}/`)) {
    const swap = (f: Json) => (path.endsWith(`/${String(f.id)}`) ? { ...f, ...JSON.parse(body!) } : f);
    db.book = { ...db.book, facts: (db.book.facts as Json[]).map(swap) };
    return json(db.book);
  }
  if (key === `DELETE ${facts}/f2`) {
    const [f1] = db.book.facts as Json[];
    db.book = { ...db.book, facts: [{ ...f1, supersededBy: null }] };
    return json(db.book);
  }
  if (key === `POST ${facts}/read`) {
    db.book = { ...db.book, pending: Math.max(0, Number(db.book.pending) - 16) };
    return json(db.book);
  }
  if (key === "GET /api/settings") return json(db.settings);
  if (key === "POST /api/settings/test-provider") {
    if (JSON.parse(body!).provider.kind === "llamacpp") {
      return json({
        ok: true,
        message: "llama-server на связи, контекст 16384 токенов",
        models: ["qwen4-8b-q4_k_m.gguf"],
        baseUrl: "http://host.docker.internal:9931",
      });
    }
    return json({
      ok: true,
      message: "Соединение есть, ключ принят",
      models: ["qwen/qwen4-35b-a3b", "deepseek/deepseek-v4"],
      baseUrl: "https://openrouter.ai/api/v1",
    });
  }
  if (key === "PUT /api/settings") {
    db.lastSettingsBody = body!;
    const input = JSON.parse(body!) as { providers: Json[]; roles: Json };
    db.settings = {
      providers: input.providers.map(({ apiKey, ...p }) => ({ ...p, apiKeyHint: apiKey ? `…${String(apiKey).slice(-4)}` : null })),
      roles: input.roles,
    };
    return json(db.settings);
  }
  return json({ detail: `Not mocked: ${key}` }, 404);
}

beforeEach(() => {
  db = freshDb();
  vi.stubGlobal("fetch", vi.fn(fakeServer));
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

describe("god mode", () => {
  it("is switched on when the world is created", async () => {
    renderApp("/worlds/new");
    const user = userEvent.setup();
    await user.type(await screen.findByLabelText(/^Имя/), "Ганс");
    await user.click(screen.getByRole("checkbox", { name: /Режим Бога/ }));
    const limit = screen.getByLabelText(/Реплик за одну сцену/);
    await user.clear(limit);
    await user.type(limit, "30");
    await user.click(screen.getByRole("tab", { name: /Мир/ }));
    await user.type(screen.getByLabelText("Название"), "Соляные копи");
    await user.type(screen.getByLabelText("Описание мира"), "Подземный город шахтёров.");
    await user.click(screen.getByRole("button", { name: "Создать мир" }));

    expect(await screen.findByRole("heading", { name: "Соляные копи" })).toBeInTheDocument();
    expect(db.worlds[0]).toMatchObject({ godMode: true, godReplyLimit: 30 });
    expect(screen.getByText("Режим Бога")).toBeInTheDocument();
    expect(screen.queryByLabelText("Твой ход")).not.toBeInTheDocument();
    expect(screen.getByLabelText("Лимит реплик")).toHaveValue(30);
  });

  it("lets the characters talk with the will of the gods and a limit", async () => {
    db.worlds[0] = { ...db.worlds[0], godMode: true, godReplyLimit: 5 };
    renderApp("/worlds/w1/play");
    const user = userEvent.setup();
    await user.type(await screen.findByLabelText("Воля богов"), "В ворота стучат");
    const limit = screen.getByLabelText("Лимит реплик");
    await user.clear(limit);
    await user.type(limit, "2");
    await user.click(screen.getByRole("button", { name: "Пусть говорят" }));

    expect(await screen.findByText("Не открывай.")).toBeInTheDocument();
    expect(JSON.parse(db.lastAutoBody!)).toEqual({ limit: 2, direction: "В ворота стучат" });
    expect(screen.getByText("Воля богов: В ворота стучат")).toBeInTheDocument();
    const lines = document.querySelectorAll(".msg.npc .who");
    expect(Array.from(lines, (x) => x.textContent)).toEqual(["Мартин:", "Брат Амвросий:"]);
    expect(screen.getByRole("button", { name: "Продолжить" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Главный герой" })).toBeInTheDocument();
  });
});

describe("world editing", () => {
  it("opens from the game with the world's data and saves changes back", async () => {
    renderApp("/worlds/w1/play");
    const user = userEvent.setup();
    await user.click(await screen.findByRole("link", { name: "Править мир" }));
    expect(await screen.findByRole("heading", { name: /Правка мира/ })).toBeInTheDocument();
    expect(screen.getByLabelText(/^Имя/)).toHaveValue("Мартин");

    await user.click(screen.getByRole("tab", { name: /Мир/ }));
    const desc = screen.getByLabelText("Описание мира");
    await user.clear(desc);
    await user.type(desc, "Монастырь на краю ледника.");
    await user.click(screen.getByRole("tab", { name: /Спутники/ }));
    expect(screen.getByLabelText("Имя спутника 2")).toHaveValue("Ильза");
    await user.click(screen.getByRole("button", { name: "Сохранить" }));

    // Back in the game, with the chronicle intact.
    expect(await screen.findByLabelText("Твой ход")).toBeInTheDocument();
    expect(screen.getByText("Колокол отзвонил к повечерию.")).toBeInTheDocument();
    expect(db.worlds[0].description).toBe("Монастырь на краю ледника.");
  });

  it("opens from the world list and returns there", async () => {
    renderApp("/");
    const user = userEvent.setup();
    await user.click(await screen.findByRole("link", { name: "Править" }));
    await user.click(await screen.findByRole("link", { name: "Отмена" }));
    expect(await screen.findByRole("heading", { name: "Мои миры" })).toBeInTheDocument();
  });
});

describe("game", () => {
  it("edits a character card in place", async () => {
    renderApp("/worlds/w1/play");
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: /Ильза/ }));
    await user.click(screen.getByRole("button", { name: "Править карточку" }));
    const name = screen.getByLabelText("Имя персонажа");
    await user.clear(name);
    await user.type(name, "Ильза Травница");
    await user.click(screen.getByRole("button", { name: "Сохранить" }));
    expect(await screen.findByRole("heading", { name: "Ильза Травница" })).toBeInTheDocument();
  });

  it("shows the answer as separate lines: narration, then the character's own speech", async () => {
    renderApp("/worlds/w1/play");
    const user = userEvent.setup();
    const input = await screen.findByLabelText("Твой ход");
    await user.type(input, "Я закрываю дверь");
    await user.click(screen.getByRole("button", { name: "Действовать" }));
    expect(await screen.findByText("Свеча гаснет.")).toBeInTheDocument();
    expect(screen.getByText("Я закрываю дверь")).toBeInTheDocument();
    expect(document.querySelectorAll(".msg.narrator")).toHaveLength(2);
    // The character's line is its own box: "Брат Амвросий: (шёпотом) Не здесь, странник."
    const speech = document.querySelector(".msg.npc.line")!;
    expect(speech.querySelector(".who")!.textContent).toBe("Брат Амвросий:");
    expect(speech.querySelector(".remark")!.textContent).toBe("(шёпотом)");
    expect(speech.textContent).toContain("Не здесь, странник.");
    expect(screen.getAllByText("За кулисами")).toHaveLength(2);
    // The whole answer can be rewritten.
    expect(screen.getByRole("button", { name: "Переписать" })).toBeEnabled();
  });

  it("corrects the player's last line and rewrites the answer to it", async () => {
    db.campaign.messages = [
      { id: "m1", role: "narrator", text: WORLD.opening, createdAt: "", meta: null },
      { id: "p1", role: "player", text: "Жду", createdAt: "", meta: null },
      { id: "n1", role: "narrator", text: "Тишина.", createdAt: "", meta: null },
      { id: "p2", role: "player", text: "Стучу", createdAt: "", meta: null },
      { id: "n2", role: "narrator", text: "Никто не открывает.", createdAt: "", meta: null },
    ];
    renderApp("/worlds/w1/play");
    const user = userEvent.setup();
    const edits = await screen.findAllByRole("button", { name: "Править реплику" });
    expect(edits).toHaveLength(2);

    // An older line: only the text changes, no rewrite offered.
    await user.click(edits[0]);
    expect(screen.queryByRole("button", { name: "Сохранить и переписать ответ" })).not.toBeInTheDocument();
    const box = screen.getByLabelText("Правка реплики");
    await user.clear(box);
    await user.type(box, "Жду у ворот");
    await user.click(screen.getByRole("button", { name: "Сохранить" }));
    expect(await screen.findByText("Жду у ворот")).toBeInTheDocument();
    expect(screen.getByText("Тишина.")).toBeInTheDocument();
    expect(screen.getAllByText("исправлено")).toHaveLength(1);

    // The last line: saved, then the narrator answers it anew.
    await user.click(screen.getAllByRole("button", { name: "Править реплику" })[1]);
    const last = screen.getByLabelText("Правка реплики");
    await user.clear(last);
    await user.type(last, "Стучу трижды");
    await user.click(screen.getByRole("button", { name: "Сохранить и переписать ответ" }));
    expect(await screen.findByText("Ответ на «Стучу трижды».")).toBeInTheDocument();
    expect(screen.queryByText("Никто не открывает.")).not.toBeInTheDocument();
  });

  it("deletes a line with everything after it, after asking", async () => {
    db.campaign.messages = [
      { id: "m1", role: "narrator", text: WORLD.opening, createdAt: "", meta: null },
      { id: "p1", role: "player", text: "Жду", createdAt: "", meta: null },
      { id: "n1", role: "narrator", text: "Тишина.", createdAt: "", meta: null },
      { id: "p2", role: "player", text: "Стучу", createdAt: "", meta: null },
      { id: "n2", role: "narrator", text: "Никто не открывает.", createdAt: "", meta: null },
    ];
    renderApp("/worlds/w1/play");
    const user = userEvent.setup();
    const deletes = await screen.findAllByRole("button", { name: "Удалить реплику" });
    expect(deletes).toHaveLength(2);

    // Asking marks what would go; cancelling keeps everything.
    await user.click(deletes[0]);
    const ask = screen.getByRole("alertdialog");
    expect(ask).toHaveTextContent("Стереть эту запись и 3 следующие?");
    expect(document.querySelectorAll(".doomed")).toHaveLength(4);
    await user.click(within(ask).getByRole("button", { name: "Отмена" }));
    expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument();
    expect(document.querySelectorAll(".doomed")).toHaveLength(0);

    await user.click(screen.getAllByRole("button", { name: "Удалить реплику" })[0]);
    await user.click(screen.getByRole("button", { name: "Стереть" }));
    await waitFor(() => expect(screen.queryByText("Стучу")).not.toBeInTheDocument());
    expect(screen.queryByText("Жду")).not.toBeInTheDocument();
    expect(screen.queryByText("Тишина.")).not.toBeInTheDocument();
    expect(screen.getByText(WORLD.opening)).toBeInTheDocument();
    expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument();
  });

  it("deletes a character from the playthrough after asking", async () => {
    renderApp("/worlds/w1/play");
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: /Ильза/ }));
    const card = document.querySelector(".character-card") as HTMLElement;
    await user.click(within(card).getByRole("button", { name: "Удалить" }));
    const ask = within(card).getByRole("alertdialog");
    expect(ask).toHaveTextContent("вернётся, если начать заново");
    await user.click(within(ask).getByRole("button", { name: "Вычеркнуть" }));
    await waitFor(() => expect(screen.queryByRole("button", { name: /Ильза/ })).not.toBeInTheDocument());
    expect(screen.getByRole("button", { name: /Брат Амвросий/ })).toBeInTheDocument();
  });

  it("opens a character card and lets the companion leave", async () => {
    renderApp("/worlds/w1/play");
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: /Ильза/ }));
    const card = document.querySelector(".character-card") as HTMLElement;
    await user.click(within(card).getByRole("button", { name: "Отпустить" }));
    expect(await screen.findByText("Ильза покидает отряд.")).toBeInTheDocument();
  });
});

describe("settings", () => {
  it("adds DeepSeek, binds it to roles and shows only a hint of the key", async () => {
    renderApp("/settings");
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "+ DeepSeek" }));
    await user.type(screen.getByLabelText("Ключ API провайдера 1"), "sk-secret-1234");
    await user.selectOptions(screen.getByLabelText("Провайдер: Генератор карточек NPC"), "DeepSeek");
    await user.click(screen.getByRole("button", { name: "Сохранить" }));

    expect(await screen.findByText("Сохранено")).toBeInTheDocument();
    expect(screen.getByLabelText("Ключ API провайдера 1")).toHaveAttribute("placeholder", "сохранён, …1234");
    // The first provider is bound to the narrator with DeepSeek's default model.
    const sent = JSON.parse(db.lastSettingsBody);
    expect(sent.roles.narrator.model).toBe("deepseek-flash");
    expect(sent.roles.npc_cards.providerId).toBe(sent.providers[0].id);
    expect(JSON.stringify({ ...localStorage })).not.toContain("sk-secret");
  });

  it("adds llama.cpp, checks it at once and takes its model", async () => {
    renderApp("/settings");
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "+ llama.cpp" }));
    expect(screen.getByDisplayValue("http://host.docker.internal:9931")).toBeInTheDocument();
    expect(screen.getByLabelText("Ключ API провайдера 1")).toHaveAttribute("placeholder", "только если запущен с --api-key");
    expect(await screen.findByText(/llama-server на связи, контекст 16384 токенов/)).toBeInTheDocument();
    expect(screen.getByText("Как подключить llama.cpp (llama-server)")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Сохранить" }));
    expect(await screen.findByText("Сохранено")).toBeInTheDocument();
    const sent = JSON.parse(db.lastSettingsBody);
    expect(sent.providers[0].kind).toBe("llamacpp");
    expect(sent.roles.narrator.model).toBe("qwen4-8b-q4_k_m.gguf");
  });

  it("adds OpenRouter, trims a pasted endpoint and flags an unknown model", async () => {
    renderApp("/settings");
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "+ OpenRouter" }));
    const url = screen.getByDisplayValue("https://openrouter.ai/api/v1");
    await user.clear(url);
    await user.type(url, "https://openrouter.ai/api/v1/chat/completions");
    expect(screen.getByLabelText("Ключ API провайдера 1")).toHaveAttribute("placeholder", "sk-or-…");
    expect(screen.getByDisplayValue("qwen/qwen4-35b-a3b")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Проверить соединение" }));
    expect(await screen.findByText(/Соединение есть, ключ принят/)).toBeInTheDocument();
    expect(screen.getByDisplayValue("https://openrouter.ai/api/v1")).toBeInTheDocument();
    expect(screen.queryByText(/нет такой модели/)).not.toBeInTheDocument();

    const model = screen.getByDisplayValue("qwen/qwen4-35b-a3b");
    await user.clear(model);
    await user.type(model, "qwen/qwen9");
    expect(screen.getByText(/нет такой модели/)).toBeInTheDocument();
  });
});

describe("book of facts", () => {
  it("shows what is true and who knows it, and strikes a fact out", async () => {
    renderApp("/worlds/w1/facts");
    const user = userEvent.setup();
    expect(await screen.findByText("Ильза в крипте")).toBeInTheDocument();
    expect(screen.getByText(/знают: Ильза · из строки «Ильза спускается.»/)).toBeInTheDocument();
    expect(screen.queryByText("Ильза в саду")).not.toBeInTheDocument();
    await user.click(screen.getByLabelText("Показать прежние (1)"));
    expect(screen.getByText("Ильза в саду")).toBeInTheDocument();
    expect(screen.getByText(/заменён: Ильза в крипте/)).toBeInTheDocument();

    const row = screen.getByText("Ильза в крипте").closest("li")!;
    await user.click(within(row).getByRole("button", { name: "Вычеркнуть" }));
    await user.click(within(row).getByRole("button", { name: "Точно вычеркнуть" }));
    await waitFor(() => expect(screen.queryByText("Ильза в крипте")).not.toBeInTheDocument());
    expect(screen.getByText("Ильза в саду")).toBeInTheDocument();
  });

  it("writes a new fact and pins an old one", async () => {
    renderApp("/worlds/w1/facts");
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Записать факт" }));
    await user.type(screen.getByLabelText("Факт одной фразой"), "Аббат мёртв");
    await user.selectOptions(screen.getByLabelText("Вид"), "status");
    await user.type(screen.getByLabelText("Кто или что"), "Аббат");
    await user.selectOptions(screen.getByLabelText("Жив или мёртв"), "dead");
    await user.click(screen.getByLabelText("Ильза"));
    await user.click(screen.getByRole("button", { name: "Сохранить" }));
    expect(await screen.findByText("Аббат мёртв")).toBeInTheDocument();
    const added = (db.book.facts as Json[]).at(-1)!;
    // The hero knows by default; Ильза was ticked.
    expect(added).toMatchObject({ kind: "status", subject: "Аббат", state: "dead", pinned: true, knownBy: ["e1", "e2"] });

    const row = screen.getByText("Ильза в крипте").closest("li")!;
    await user.click(within(row).getByRole("button", { name: "Закрепить" }));
    expect(await within(row).findByRole("button", { name: "Открепить" })).toBeInTheDocument();
  });

  it("catches up on an old chronicle batch by batch", async () => {
    db.book.pending = 40;
    renderApp("/worlds/w1/facts");
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Прочитать летопись" }));
    await waitFor(() => expect(screen.queryByText(/Не прочитано строк/)).not.toBeInTheDocument());
    expect(db.book.pending).toBe(0);
  });

  it("tells in the game when facts could not be written", async () => {
    db.campaign.memoryError = "модель вернула не JSON";
    renderApp("/worlds/w1/play");
    expect(await screen.findByText(/факты из него ещё не записаны \(модель вернула не JSON\)/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Книга фактов" })).toHaveAttribute("href", "/worlds/w1/facts");
  });
});
