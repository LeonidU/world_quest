"""API schemas for worlds, campaigns and LLM settings. JSON uses camelCase."""

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel


class CamelModel(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


class Persona(CamelModel):
    name: str = Field(max_length=120)
    summary: str = Field(default="", max_length=2000)
    appearance: str = Field(default="", max_length=4000)
    backstory: str = Field(default="", max_length=8000)


class LoreEntry(CamelModel):
    id: str = Field(max_length=64)
    keys: list[str] = Field(default_factory=list, max_length=50)
    content: str = Field(max_length=8000)


class Character(CamelModel):
    id: str = Field(max_length=64)
    name: str = Field(max_length=120)
    role: str = Field(default="", max_length=200)
    description: str = Field(default="", max_length=4000)
    personality: str = Field(default="", max_length=4000)
    origin: Literal["initial", "generated"] = "initial"


class WorldDraft(CamelModel):
    title: str = Field(min_length=1, max_length=200)
    tone: str = Field(default="", max_length=500)
    description: str = Field(default="", max_length=20000)
    opening: str = Field(default="", max_length=20000)
    lorebook: list[LoreEntry] = Field(default_factory=list, max_length=500)
    persona: Persona
    companions: list[Character] = Field(default_factory=list, max_length=50)
    # God mode: the persona is played by the LLM too and the characters talk on their own.
    god_mode: bool = False
    god_reply_limit: int = Field(default=12, ge=1, le=200)


class WorldOut(WorldDraft):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    created_at: datetime


class MessageOut(CamelModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    role: Literal["narrator", "player", "system", "npc"]
    text: str
    created_at: datetime
    meta: dict[str, Any] | None = None


class CampaignOut(CamelModel):
    world_id: uuid.UUID
    messages: list[MessageOut]
    companions: list[Character]
    encountered: list[Character]
    # Why the facts of the last lines are not in the book yet; null when all is well.
    memory_error: str | None = None


class TurnRequest(CamelModel):
    action: str = Field(min_length=1, max_length=4000)


class AutoRequest(CamelModel):
    """Starts or continues a god-mode scene."""

    # Lines to write in this run; empty means the world's god_reply_limit.
    limit: int | None = Field(default=None, ge=1, le=200)
    # Optional "will of the gods": a turn of events the characters must react to.
    direction: str = Field(default="", max_length=4000)


class MessageEdit(CamelModel):
    text: str = Field(min_length=1, max_length=4000)


class CompanionRequest(CamelModel):
    character_id: str
    join: bool


class GenerateCharacterRequest(CamelModel):
    hint: str = Field(default="", max_length=2000)
    world_title: str = Field(default="", max_length=200)
    world_tone: str = Field(default="", max_length=500)
    world_description: str = Field(default="", max_length=20000)
    existing_names: list[str] = Field(default_factory=list, max_length=100)


# ---------- The book of facts ----------

FactKind = Literal["status", "location", "possession", "relation", "promise", "event"]


class FactOut(CamelModel):
    id: uuid.UUID
    kind: FactKind
    subject: str
    object: str = ""
    # status only: whether the subject is alive.
    state: Literal["alive", "dead"] | None = None
    text: str
    pinned: bool
    manual: bool  # written by the player, not read from a line
    known_by: list[uuid.UUID]  # ids of characters from FactBook.characters
    source: str | None = None  # the beginning of the line it was read from
    superseded_by: uuid.UUID | None = None


class FactCharacter(CamelModel):
    id: uuid.UUID
    name: str


class FactBook(CamelModel):
    facts: list[FactOut]  # in the order they became true, replaced ones included
    characters: list[FactCharacter]
    names: list[str]  # every known character, place and item
    pending: int  # lines of the chronicle not read yet
    error: str | None = None
    enabled: bool = True


class FactIn(CamelModel):
    kind: FactKind = "event"
    subject: str = Field(min_length=1, max_length=200)
    object: str = Field(default="", max_length=200)
    state: Literal["alive", "dead"] | None = None
    text: str = Field(min_length=1, max_length=500)
    pinned: bool = False
    known_by: list[uuid.UUID] = Field(default_factory=list, max_length=200)


# ---------- Settings ----------

ProviderKind = Literal["openai-compatible", "anthropic", "ollama", "llamacpp"]
RoleKey = Literal["director", "narrator", "npc_voice", "npc_cards", "fact_keeper"]
ROLE_KEYS: tuple[RoleKey, ...] = (
    "director",
    "narrator",
    "npc_voice",
    "npc_cards",
    "fact_keeper",
)


class ProviderOut(CamelModel):
    id: str
    name: str
    kind: ProviderKind
    base_url: str
    api_key_hint: str | None = None
    # Ollama only: the context window sent with every request (options.num_ctx).
    context_length: int | None = None


class ProviderIn(CamelModel):
    id: str = Field(min_length=1, max_length=64)
    name: str = Field(default="", max_length=120)
    kind: ProviderKind
    base_url: str = Field(default="", max_length=500)
    context_length: int | None = Field(default=None, ge=2048, le=262144)
    # Write-only. Empty or missing keeps the stored key.
    api_key: str | None = Field(default=None, max_length=500)


class RoleBinding(CamelModel):
    provider_id: str | None = None
    model: str = Field(default="", max_length=200)
    temperature: float = Field(default=0.8, ge=0, le=2)


class SettingsOut(CamelModel):
    providers: list[ProviderOut]
    roles: dict[RoleKey, RoleBinding]


class SettingsIn(CamelModel):
    providers: list[ProviderIn] = Field(max_length=20)
    roles: dict[RoleKey, RoleBinding]


class ProviderTestRequest(CamelModel):
    provider: ProviderIn


class ConnectionCheck(CamelModel):
    ok: bool
    message: str
    models: list[str]
    # The address after normalisation, so the form can show what will actually be used.
    base_url: str = ""
