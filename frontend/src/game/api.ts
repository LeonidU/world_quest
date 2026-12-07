/**
 * Calls to the game backend. Regular endpoints go through the typed openapi-fetch
 * client; turns stream over server-sent events read from a POST response.
 */
import { api, errorMessage } from "../api/client";
import type {
  Campaign,
  Character,
  ConnectionCheck,
  ProviderInput,
  ProviderKind,
  Settings,
  SettingsInput,
  World,
  WorldDraft,
} from "./types";

export const newId = () => Math.random().toString(36).slice(2, 10);

/** Unwraps an openapi-fetch result, turning an error body into a readable Error. */
async function unwrap<T>(p: Promise<{ data?: unknown; error?: unknown }>): Promise<T> {
  const { data, error } = await p;
  if (error !== undefined) throw new Error(errorMessage(error));
  return data as T;
}

const worldPath = (worldId: string) => ({ params: { path: { world_id: worldId } } });

/* ---------- Worlds ---------- */

export const listWorlds = () => unwrap<World[]>(api.GET("/api/worlds"));
export const getWorld = (id: string) => unwrap<World>(api.GET("/api/worlds/{world_id}", worldPath(id)));
export const createWorld = (draft: WorldDraft) => unwrap<World>(api.POST("/api/worlds", { body: draft }));
export const updateWorld = (id: string, draft: WorldDraft) =>
  unwrap<World>(api.PUT("/api/worlds/{world_id}", { ...worldPath(id), body: draft }));
export const deleteWorld = (id: string) => unwrap<void>(api.DELETE("/api/worlds/{world_id}", worldPath(id)));

/* ---------- Campaign ---------- */

export const getCampaign = (worldId: string) =>
  unwrap<Campaign>(api.GET("/api/worlds/{world_id}/campaign", worldPath(worldId)));

export const restartCampaign = (worldId: string) =>
  unwrap<Campaign>(api.POST("/api/worlds/{world_id}/campaign/restart", worldPath(worldId)));

export const setCompanion = (worldId: string, characterId: string, join: boolean) =>
  unwrap<Campaign>(
    api.POST("/api/worlds/{world_id}/campaign/companions", { ...worldPath(worldId), body: { characterId, join } }),
  );

/** Rewrites the card of a companion or of someone met on the way; used from the next turn. */
export const updateCharacter = (worldId: string, card: Character) =>
  unwrap<Campaign>(
    api.PUT("/api/worlds/{world_id}/campaign/characters/{character_id}", {
      params: { path: { world_id: worldId, character_id: card.id } },
      body: card,
    }),
  );

/** Corrects a player's line. Later answers stay; the models see the new text from the next turn. */
export const editMessage = (worldId: string, messageId: string, text: string) =>
  unwrap<Campaign>(
    api.PUT("/api/worlds/{world_id}/campaign/messages/{message_id}", {
      params: { path: { world_id: worldId, message_id: messageId } },
      body: { text },
    }),
  );

export type TurnEvent =
  | { kind: "status"; text: string }
  | { kind: "npc"; character: Character }
  | { kind: "delta"; text: string };

/**
 * Plays one turn (action) or rewrites the last answer (action = null).
 * Reports progress through onEvent and resolves with the saved campaign.
 */
export async function streamTurn(
  worldId: string,
  action: string | null,
  onEvent: (e: TurnEvent) => void,
  signal?: AbortSignal,
): Promise<Campaign> {
  const base = `/api/worlds/${encodeURIComponent(worldId)}/campaign/`;
  const res = await globalThis.fetch(action === null ? base + "regenerate" : base + "turn", {
    method: "POST",
    credentials: "same-origin",
    headers: { "Content-Type": "application/json", Accept: "text/event-stream" },
    body: action === null ? undefined : JSON.stringify({ action }),
    signal,
  });
  if (!res.ok || !res.body) {
    const body: unknown = await res.json().catch(() => null);
    throw new Error(errorMessage(body, `Сервер ответил ${res.status}`));
  }

  const reader = res.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += value;
    let cut;
    while ((cut = buffer.indexOf("\n\n")) >= 0) {
      const block = buffer.slice(0, cut);
      buffer = buffer.slice(cut + 2);
      let event = "message";
      let data = "";
      for (const line of block.split("\n")) {
        if (line.startsWith("event:")) event = line.slice(6).trim();
        else if (line.startsWith("data:")) data += line.slice(5).trim();
      }
      const payload = data ? JSON.parse(data) : {};
      if (event === "done") return payload as Campaign;
      if (event === "error") throw new Error(payload.message ?? "Рассказчик молчит");
      if (event === "status" || event === "delta") onEvent({ kind: event, text: payload.text });
      if (event === "npc") onEvent({ kind: "npc", character: payload as Character });
    }
  }
  throw new Error("Соединение оборвалось до конца ответа");
}

/* ---------- NPC card generation ---------- */

export type CharacterHint = { hint: string; worldTitle: string; worldTone: string; worldDescription: string; existingNames: string[] };

export const generateCharacter = (body: CharacterHint) =>
  unwrap<Character>(api.POST("/api/characters/generate", { body }));

/* ---------- Settings ---------- */

export const getSettings = () => unwrap<Settings>(api.GET("/api/settings"));

export const saveSettings = (input: SettingsInput) => unwrap<Settings>(api.PUT("/api/settings", { body: input }));

/** Asks the provider for its model list, with the typed key or the one stored on the server. */
export const testProvider = (provider: ProviderInput) =>
  unwrap<ConnectionCheck>(api.POST("/api/settings/test-provider", { body: { provider } })).catch(
    (e: Error): ConnectionCheck => ({ ok: false, message: e.message, models: [] }),
  );

export const PROVIDER_PRESETS: Record<string, { label: string; kind: ProviderKind; baseUrl: string; model?: string }> = {
  deepseek: { label: "DeepSeek", kind: "openai-compatible", baseUrl: "https://api.deepseek.com", model: "deepseek-flash" },
  openrouter: {
    label: "OpenRouter",
    kind: "openai-compatible",
    baseUrl: "https://openrouter.ai/api/v1",
    model: "qwen/qwen4-35b-a3b",
  },
  // From inside the backend's Docker container the host machine is host.docker.internal
  // (docker-compose.yml maps it on Linux too). Without Docker: http://localhost:11434.
  ollama: { label: "Ollama", kind: "ollama", baseUrl: "http://host.docker.internal:11434" },
  // llama-server listens on 9931 since llama.cpp 0.7.0 (8080 before, which clashes with
  // World Quest's own port in Docker). Without Docker: http://localhost:9931.
  llamacpp: { label: "llama.cpp", kind: "llamacpp", baseUrl: "http://host.docker.internal:9931" },
  openai: { label: "OpenAI-совместимый", kind: "openai-compatible", baseUrl: "https://api.openai.com/v1" },
  anthropic: { label: "Anthropic", kind: "anthropic", baseUrl: "https://api.anthropic.com" },
};

export const KIND_LABELS: Record<ProviderKind, string> = {
  "openai-compatible": "OpenAI-совместимый",
  anthropic: "Anthropic",
  ollama: "Ollama (локальная)",
  llamacpp: "llama.cpp (llama-server)",
};

export const DEFAULT_OLLAMA_CONTEXT = 16384;
export const OLLAMA_CONTEXT_CHOICES = [4096, 8192, 16384, 32768, 65536, 131072];

/** Local servers need no key and cost nothing to ask, so their models are fetched at once. */
export const isLocalKind = (kind: ProviderKind) => kind === "ollama" || kind === "llamacpp";
