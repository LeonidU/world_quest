/**
 * Domain types of the game screens. They mirror the backend schemas
 * (see src/api/schema.d.ts, generated from openapi.json) in a friendlier shape.
 */

export type Persona = {
  name: string;
  /** Who the wanderer is, in a sentence or two. */
  summary: string;
  appearance: string;
  /** Background, goals, secrets: what the narrator should know. */
  backstory: string;
};

export type LoreEntry = {
  id: string;
  /** Words that pull this entry into the prompt when they appear in the story. */
  keys: string[];
  content: string;
};

export type Character = {
  id: string;
  name: string;
  role: string;
  description: string;
  personality: string;
  /** Where the character came from: set up with the world, or met during the story. */
  origin: "initial" | "generated";
};

export type World = {
  id: string;
  title: string;
  tone: string;
  description: string;
  /** First message of the story, shown before the player's first turn. */
  opening: string;
  lorebook: LoreEntry[];
  persona: Persona;
  companions: Character[];
  /** God mode: the persona is played by the LLM too and the characters talk on their own. */
  godMode: boolean;
  /** Lines one god-mode run writes unless the user asks for another number. */
  godReplyLimit: number;
  createdAt: string;
};

export type WorldDraft = Omit<World, "id" | "createdAt">;

/** What happened behind the scenes of one narrator answer; shown for debugging. */
export type Backstage = {
  director?: {
    scene?: string;
    present?: string[];
    speakers?: { name?: string; intent?: string }[];
    /** The order of the answer: NARRATOR or a character, and what each line is for. */
    lines?: { speaker?: string; intent?: string }[];
    new_npc?: { concept?: string; role?: string } | null;
    hook?: string;
    error?: string;
    new_npc_error?: string;
  };
  voices?: { name: string; text: string }[];
  encounterRolled?: boolean;
  newcomerId?: string | null; // answers written before several newcomers per turn
  newcomerIds?: string[];
  /** On a player's line: it was corrected after it was sent. */
  edited?: boolean;
  /** A character's own line (a player's turn or god mode): who said it, and what the
   * director wanted from this line. */
  speaker?: string;
  characterId?: string;
  intent?: string;
  scene?: string;
  /** What the book of facts told the model that wrote this line. */
  facts?: string[];
  /** God mode: a "will of the gods" note. */
  god?: boolean;
};

export type Message = {
  id: string;
  /** npc: a character's own line, spoken by that character's own model call. */
  role: "narrator" | "player" | "system" | "npc";
  text: string;
  createdAt: string;
  meta?: Backstage | null;
};

/** One playthrough of a world. */
export type Campaign = {
  worldId: string;
  messages: Message[];
  /** Characters travelling with the persona right now. */
  companions: Character[];
  /** Everyone else the persona has met along the way. */
  encountered: Character[];
  /** Why the facts of the last lines are not in the book yet; they will be read again. */
  memoryError?: string | null;
};

export const FACT_KINDS = ["status", "location", "possession", "relation", "promise", "event"] as const;
export type FactKind = (typeof FACT_KINDS)[number];

/** What the player writes about a fact. */
export type FactInput = {
  kind: FactKind;
  /** Who or what the fact is about, by name; an unknown name is added to the book. */
  subject: string;
  object: string;
  /** Status only: whether the subject is alive. */
  state: "alive" | "dead" | null;
  text: string;
  /** A pinned fact is never replaced by what the model reads. */
  pinned: boolean;
  /** Ids of the characters who know it (FactBook.characters). */
  knownBy: string[];
};

export type Fact = FactInput & {
  id: string;
  /** Written by the player, not read from the chronicle. */
  manual: boolean;
  /** The beginning of the line it was read from. */
  source: string | null;
  /** The later fact that replaced this one; null while it is true. */
  supersededBy: string | null;
};

/** What is true in a playthrough, and who knows it. */
export type FactBook = {
  facts: Fact[];
  characters: { id: string; name: string }[];
  /** Every known character, place and item. */
  names: string[];
  /** Lines of the chronicle not read into the book yet. */
  pending: number;
  error: string | null;
  enabled: boolean;
};

export type ProviderKind = "openai-compatible" | "anthropic" | "ollama" | "llamacpp";

export type Provider = {
  id: string;
  name: string;
  kind: ProviderKind;
  baseUrl: string;
  /** The key itself is write-only; the server only ever returns its last characters. */
  apiKeyHint: string | null;
  /** Ollama only: context window in tokens sent with every request; empty means 16384. */
  contextLength?: number | null;
};

export type ProviderInput = Omit<Provider, "apiKeyHint"> & { apiKey?: string };

/** baseUrl is the address as the server will use it (a pasted /chat/completions is cut off). */
export type ConnectionCheck = { ok: boolean; message: string; models: string[]; baseUrl?: string };

export const ROLE_KEYS = ["director", "narrator", "npc_voice", "npc_cards", "fact_keeper"] as const;
export type RoleKey = (typeof ROLE_KEYS)[number];

export type RoleBinding = {
  providerId: string | null;
  model: string;
  temperature: number;
};

export type Settings = {
  providers: Provider[];
  roles: Record<RoleKey, RoleBinding>;
};

export type SettingsInput = {
  providers: ProviderInput[];
  roles: Record<RoleKey, RoleBinding>;
};
