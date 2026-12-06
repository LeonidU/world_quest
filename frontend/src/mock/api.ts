/**
 * STUB backend. Everything here pretends to be the server: it waits a little,
 * keeps data in localStorage and invents narration from canned text.
 * Swap these functions for real `api.GET/POST` calls when the endpoints exist;
 * the hooks in ./hooks.ts and the pages will not need to change.
 */
import { DEFAULT_SETTINGS, NARRATION, NPC_POOL, SAMPLE_WORLD } from "./seed";
import type {
  Campaign,
  Character,
  Message,
  ProviderInput,
  ProviderKind,
  Settings,
  SettingsInput,
  World,
  WorldDraft,
} from "./types";

const PREFIX = "wq-stub:";
const LATENCY = import.meta.env.MODE === "test" ? 0 : 350;

const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));
const now = () => new Date().toISOString();
export const newId = () => Math.random().toString(36).slice(2, 10);
const pick = <T,>(xs: T[]) => xs[Math.floor(Math.random() * xs.length)];

function load<T>(key: string, fallback: T): T {
  const raw = localStorage.getItem(PREFIX + key);
  if (raw === null) return structuredClone(fallback);
  try {
    return JSON.parse(raw) as T;
  } catch {
    return structuredClone(fallback);
  }
}
function save(key: string, value: unknown) {
  localStorage.setItem(PREFIX + key, JSON.stringify(value));
}

/* ---------- Worlds ---------- */

export async function listWorlds(): Promise<World[]> {
  await sleep(LATENCY);
  return load<World[]>("worlds", [SAMPLE_WORLD]);
}

export async function getWorld(id: string): Promise<World> {
  const world = (await listWorlds()).find((w) => w.id === id);
  if (!world) throw new Error("Мир не найден");
  return world;
}

export async function createWorld(draft: WorldDraft): Promise<World> {
  const worlds = await listWorlds();
  const world: World = { ...draft, id: newId(), createdAt: now() };
  save("worlds", [world, ...worlds]);
  return world;
}

export async function deleteWorld(id: string): Promise<void> {
  const worlds = await listWorlds();
  save("worlds", worlds.filter((w) => w.id !== id));
  localStorage.removeItem(PREFIX + "campaign:" + id);
}

/* ---------- Campaign (one playthrough per world for now) ---------- */

function freshCampaign(world: World): Campaign {
  return {
    worldId: world.id,
    messages: world.opening.trim() ? [{ id: newId(), role: "narrator", text: world.opening, createdAt: now() }] : [],
    companions: world.companions,
    encountered: [],
  };
}

export async function getCampaign(worldId: string): Promise<Campaign> {
  const world = await getWorld(worldId);
  return load<Campaign>("campaign:" + worldId, freshCampaign(world));
}

export async function restartCampaign(worldId: string): Promise<Campaign> {
  const campaign = freshCampaign(await getWorld(worldId));
  save("campaign:" + worldId, campaign);
  return campaign;
}

/** Chance that the stub narrator brings a new character into the scene. */
const SPAWN_CHANCE = 0.35;

function narrate(campaign: Campaign, avoid = ""): { text: string; newcomer: Character | null } {
  const known = new Set([...campaign.companions, ...campaign.encountered].map((c) => c.name));
  const unknown = NPC_POOL.filter((n) => !known.has(n.name));
  const previous = campaign.messages.filter((m) => m.role === "narrator").at(-1)?.text ?? "";
  let text = pick(NARRATION.filter((n) => !previous.startsWith(n) && !avoid.startsWith(n)));
  let newcomer: Character | null = null;
  if (unknown.length > 0 && Math.random() < SPAWN_CHANCE) {
    const base = pick(unknown);
    newcomer = { ...base, id: newId(), origin: "generated" };
    text += `\n\nИз полумрака выступает незнакомец. Это ${base.name.toLowerCase()}, ${base.role.toLowerCase()}. ${base.description}`;
  }
  return { text, newcomer };
}

export type TurnResult = { campaign: Campaign; reply: Message; newcomer: Character | null };

/** The player acts; the narrator answers. The real version will stream over SSE. */
export async function sendTurn(worldId: string, action: string): Promise<TurnResult> {
  const campaign = await getCampaign(worldId);
  await sleep(LATENCY * 2);
  campaign.messages.push({ id: newId(), role: "player", text: action, createdAt: now() });
  return addNarration(campaign);
}

/** Throw away the last narrator message and write another one. */
export async function regenerate(worldId: string): Promise<TurnResult> {
  const campaign = await getCampaign(worldId);
  await sleep(LATENCY * 2);
  const last = campaign.messages.at(-1);
  let avoid = "";
  if (last?.role === "narrator" && campaign.messages.length > 1) avoid = campaign.messages.pop()!.text;
  return addNarration(campaign, avoid);
}

function addNarration(campaign: Campaign, avoid = ""): TurnResult {
  const { text, newcomer } = narrate(campaign, avoid);
  const reply: Message = { id: newId(), role: "narrator", text, createdAt: now() };
  campaign.messages.push(reply);
  if (newcomer) campaign.encountered.push(newcomer);
  save("campaign:" + campaign.worldId, campaign);
  return { campaign, reply, newcomer };
}

/** Move a character between "travels with you" and "met along the way". */
export async function setCompanion(worldId: string, characterId: string, join: boolean): Promise<Campaign> {
  const campaign = await getCampaign(worldId);
  const [from, to] = join ? ["encountered", "companions"] as const : ["companions", "encountered"] as const;
  const idx = campaign[from].findIndex((c) => c.id === characterId);
  if (idx >= 0) {
    const [character] = campaign[from].splice(idx, 1);
    campaign[to].push(character);
    campaign.messages.push({
      id: newId(),
      role: "system",
      text: join ? `${character.name} теперь идёт с тобой.` : `${character.name} покидает отряд.`,
      createdAt: now(),
    });
  }
  save("campaign:" + worldId, campaign);
  return campaign;
}

/* ---------- NPC card generation ---------- */

/** Stands in for the "NPC cards" LLM: returns a ready character card. */
export async function generateCharacter(hint: string): Promise<Character> {
  await sleep(LATENCY * 2);
  const base = pick(NPC_POOL);
  return {
    ...base,
    id: newId(),
    origin: "initial",
    description: hint.trim() ? `${base.description} (Подсказка: ${hint.trim()})` : base.description,
  };
}

/* ---------- Settings ---------- */

export async function getSettings(): Promise<Settings> {
  await sleep(LATENCY);
  return load<Settings>("settings", DEFAULT_SETTINGS);
}

export async function saveSettings(input: SettingsInput): Promise<Settings> {
  const current = await getSettings();
  const providers = input.providers.map(({ apiKey, ...p }) => {
    const old = current.providers.find((o) => o.id === p.id);
    // Like the real server: keep only a hint, never the key itself.
    const apiKeyHint = apiKey ? `…${apiKey.slice(-4)}` : (old?.apiKeyHint ?? null);
    return { ...p, apiKeyHint };
  });
  const ids = new Set(providers.map((p) => p.id));
  const roles = structuredClone(input.roles);
  for (const binding of Object.values(roles)) {
    if (binding.providerId && !ids.has(binding.providerId)) binding.providerId = null;
  }
  const settings: Settings = { providers, roles };
  save("settings", settings);
  return settings;
}

export type ConnectionCheck = { ok: boolean; message: string; models: string[] };

const SAMPLE_MODELS: Record<ProviderKind, string[]> = {
  "openai-compatible": ["gpt-5.2", "gpt-5.2-mini", "deepseek-chat", "llama-4-70b"],
  anthropic: ["claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5"],
};

/** Pretends to call the provider's model list. Fails only if there's nothing to call. */
export async function testProvider(p: ProviderInput, hasStoredKey: boolean): Promise<ConnectionCheck> {
  await sleep(LATENCY * 2);
  if (!p.baseUrl.trim()) return { ok: false, message: "Не указан адрес API", models: [] };
  if (!p.apiKey && !hasStoredKey) return { ok: false, message: "Не указан ключ API", models: [] };
  return { ok: true, message: "Заглушка: соединение не проверялось по-настоящему", models: SAMPLE_MODELS[p.kind] };
}

export const PROVIDER_PRESETS: Record<ProviderKind, { label: string; baseUrl: string }> = {
  "openai-compatible": { label: "OpenAI-совместимый", baseUrl: "https://api.openai.com/v1" },
  anthropic: { label: "Anthropic", baseUrl: "https://api.anthropic.com" },
};
