/**
 * Calls to the game backend. Regular endpoints go through the typed openapi-fetch
 * client; turns stream over server-sent events read from a POST response.
 */
import { api, errorMessage } from "../api/client";
import type {
  Campaign,
  Character,
  ConnectionCheck,
  FactBook,
  FactInput,
  Message,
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

/** Removes a character from this playthrough; what they said stays in the chronicle. */
export const deleteCharacter = (worldId: string, characterId: string) =>
  unwrap<Campaign>(
    api.DELETE("/api/worlds/{world_id}/campaign/characters/{character_id}", {
      params: { path: { world_id: worldId, character_id: characterId } },
    }),
  );

/** Deletes a player's line and everything written after it: the chronicle rolls back. */
export const deleteMessage = (worldId: string, messageId: string) =>
  unwrap<Campaign>(
    api.DELETE("/api/worlds/{world_id}/campaign/messages/{message_id}", {
      params: { path: { world_id: worldId, message_id: messageId } },
    }),
  );

/* ---------- The book of facts ---------- */

const factPath = (worldId: string, factId: string) => ({
  params: { path: { world_id: worldId, fact_id: factId } },
});

export const getFacts = (worldId: string) =>
  unwrap<FactBook>(api.GET("/api/worlds/{world_id}/campaign/facts", worldPath(worldId)));

/** Writes a new fact by hand (id = null) or corrects one. */
export const saveFact = (worldId: string, id: string | null, body: FactInput) =>
  unwrap<FactBook>(
    id === null
      ? api.POST("/api/worlds/{world_id}/campaign/facts", { ...worldPath(worldId), body })
      : api.PUT("/api/worlds/{world_id}/campaign/facts/{fact_id}", { ...factPath(worldId, id), body }),
  );

/** Strikes a fact out; what it had replaced becomes true again. */
export const deleteFact = (worldId: string, id: string) =>
  unwrap<FactBook>(api.DELETE("/api/worlds/{world_id}/campaign/facts/{fact_id}", factPath(worldId, id)));

/** Reads the next batch of old lines into the book. */
export const readChronicle = (worldId: string) =>
  unwrap<FactBook>(api.POST("/api/worlds/{world_id}/campaign/facts/read", worldPath(worldId)));

/** A line of an answer as it is written: the narrator's description or a character's speech. */
export type LiveLine = { role: "npc" | "narrator"; name: string; text: string };

export type TurnEvent =
  | { kind: "status"; text: string }
  | { kind: "npc"; character: Character }
  | { kind: "lineStart"; role: "npc" | "narrator"; name: string }
  | { kind: "delta"; text: string }
  /** A finished line of the answer; the whole answer is saved once it is complete. */
  | { kind: "line"; line: LiveLine }
  /** A character fell silent (its model failed or said nothing); the answer goes on. */
  | { kind: "lineSkip" };

/** Reads server-sent events from a POST and resolves with the campaign of the "done" event. */
async function streamEvents(
  url: string,
  body: unknown,
  onEvent: (event: string, payload: Record<string, unknown>) => void,
  signal?: AbortSignal,
): Promise<Campaign> {
  const res = await globalThis.fetch(url, {
    method: "POST",
    credentials: "same-origin",
    headers: { "Content-Type": "application/json", Accept: "text/event-stream" },
    body: body === undefined ? undefined : JSON.stringify(body),
    signal,
  });
  if (!res.ok || !res.body) {
    const err: unknown = await res.json().catch(() => null);
    throw new Error(errorMessage(err, `Сервер ответил ${res.status}`));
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
      if (!data) continue; // keep-alive comments
      const payload = JSON.parse(data);
      if (event === "done") return payload as Campaign;
      if (event === "error") throw new Error(payload.message ?? "Рассказчик молчит");
      onEvent(event, payload);
    }
  }
  throw new Error("Соединение оборвалось до конца ответа");
}

const campaignUrl = (worldId: string, action: string) =>
  `/api/worlds/${encodeURIComponent(worldId)}/campaign/${action}`;

/**
 * Plays one turn (action) or rewrites the last answer (action = null).
 * Reports progress through onEvent and resolves with the saved campaign.
 */
export function streamTurn(
  worldId: string,
  action: string | null,
  onEvent: (e: TurnEvent) => void,
  signal?: AbortSignal,
): Promise<Campaign> {
  return streamEvents(
    campaignUrl(worldId, action === null ? "regenerate" : "turn"),
    action === null ? undefined : { action },
    (event, payload) => {
      if (event === "status" || event === "delta") onEvent({ kind: event, text: String(payload.text ?? "") });
      else if (event === "npc") onEvent({ kind: "npc", character: payload as unknown as Character });
      else if (event === "line_start")
        onEvent({ kind: "lineStart", role: payload.role as "npc" | "narrator", name: String(payload.name ?? "") });
      else if (event === "line")
        onEvent({
          kind: "line",
          line: {
            role: payload.role as "npc" | "narrator",
            name: String((payload.meta as { speaker?: string } | undefined)?.speaker ?? ""),
            text: String(payload.text ?? ""),
          },
        });
      else if (event === "line_skip") onEvent({ kind: "lineSkip" });
    },
    signal,
  );
}

export type AutoEvent =
  | { kind: "status"; text: string }
  | { kind: "npc"; character: Character }
  | { kind: "lineStart"; role: "npc" | "narrator"; name: string }
  | { kind: "delta"; text: string }
  /** A finished line, already saved on the server. */
  | { kind: "line"; message: Message };

/**
 * God mode: lets the characters talk for up to `limit` lines (the world's own limit when
 * empty), after an optional "will of the gods". Aborting the signal stops the scene;
 * every finished line is already saved.
 */
export function streamAuto(
  worldId: string,
  options: { limit?: number; direction?: string },
  onEvent: (e: AutoEvent) => void,
  signal?: AbortSignal,
): Promise<Campaign> {
  return streamEvents(
    campaignUrl(worldId, "auto"),
    options,
    (event, payload) => {
      if (event === "status" || event === "delta") onEvent({ kind: event, text: String(payload.text ?? "") });
      else if (event === "npc") onEvent({ kind: "npc", character: payload as unknown as Character });
      else if (event === "line_start")
        onEvent({ kind: "lineStart", role: payload.role as "npc" | "narrator", name: String(payload.name ?? "") });
      else if (event === "line") onEvent({ kind: "line", message: payload as unknown as Message });
    },
    signal,
  );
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
