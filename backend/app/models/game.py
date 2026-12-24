import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import DateTime, ForeignKey, Integer, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, Timestamped, UUIDPk

JSON = dict[str, Any]


class UserSettings(Base):
    """LLM providers and role bindings of one user.

    providers: [{id, name, kind, baseUrl, apiKeyEnc, apiKeyHint}], the key AES-GCM encrypted.
    roles: {roleKey: {providerId, model, temperature}}.
    """

    __tablename__ = "user_settings"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    providers: Mapped[list[JSON]] = mapped_column(JSONB, default=list)
    roles: Mapped[JSON] = mapped_column(JSONB, default=dict)
    sample_seeded: Mapped[bool] = mapped_column(default=False)


class World(UUIDPk, Timestamped, Base):
    __tablename__ = "worlds"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    title: Mapped[str] = mapped_column(String(200))
    tone: Mapped[str] = mapped_column(Text, default="")
    description: Mapped[str] = mapped_column(Text, default="")
    opening: Mapped[str] = mapped_column(Text, default="")
    lorebook: Mapped[list[JSON]] = mapped_column(JSONB, default=list)
    persona: Mapped[JSON] = mapped_column(JSONB, default=dict)
    companions: Mapped[list[JSON]] = mapped_column(JSONB, default=list)
    # God mode: the persona is one more NPC and the characters talk among themselves.
    god_mode: Mapped[bool] = mapped_column(default=False, server_default="false")
    god_reply_limit: Mapped[int] = mapped_column(Integer, default=12, server_default="12")


class Campaign(UUIDPk, Timestamped, Base):
    """One playthrough of a world. For now a world has exactly one.

    state: {companions: [Character], encountered: [Character], lastSpawnTurn: int,
            godRounds: int (god mode: director rounds so far, the "turns" of encounters)}
    """

    __tablename__ = "campaigns"

    world_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("worlds.id", ondelete="CASCADE"), unique=True
    )
    state: Mapped[JSON] = mapped_column(JSONB, default=dict)
    # Why the last lines could not be read into the book of facts; they are read again later.
    memory_error: Mapped[str | None] = mapped_column(Text, nullable=True)


class Message(UUIDPk, Base):
    __tablename__ = "messages"

    campaign_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("campaigns.id", ondelete="CASCADE"), index=True
    )
    seq: Mapped[int] = mapped_column(Integer)
    role: Mapped[str] = mapped_column(String(16))  # narrator | player | system | npc
    text: Mapped[str] = mapped_column(Text)
    # Behind the scenes: director's plan, NPC lines, encounter roll. Shown in the UI for debugging.
    meta: Mapped[JSON | None] = mapped_column(JSONB, nullable=True)
    # Whether the facts of this line are already in the book of facts.
    remembered: Mapped[bool] = mapped_column(default=False, server_default="false")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


# ---------- The book of facts: what is true in this playthrough ----------


class Entity(UUIDPk, Base):
    """Someone or something that facts are about: a character, a place, an item."""

    __tablename__ = "entities"

    campaign_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("campaigns.id", ondelete="CASCADE"), index=True
    )
    kind: Mapped[str] = mapped_column(String(16))  # character | place | item | other
    name: Mapped[str] = mapped_column(String(200))
    # [{text, seq}]: other names, and the line that taught them (null: not from a line).
    aliases: Mapped[list[JSON]] = mapped_column(JSONB, default=list)
    # The character card this is about ("persona" for the hero).
    character_id: Mapped[str | None] = mapped_column(String(64), nullable=True)


class Fact(UUIDPk, Base):
    """One statement that is, or was, true in the story."""

    __tablename__ = "facts"

    campaign_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("campaigns.id", ondelete="CASCADE"), index=True
    )
    num: Mapped[int] = mapped_column(Integer)  # order of writing; how the models refer to it
    # status | location | possession | relation | promise | event
    kind: Mapped[str] = mapped_column(String(16))
    subject_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("entities.id", ondelete="CASCADE"), index=True
    )
    object_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("entities.id", ondelete="SET NULL"), nullable=True
    )
    value: Mapped[str | None] = mapped_column(String(16), nullable=True)  # alive | dead (status)
    text: Mapped[str] = mapped_column(Text)
    # The line it was read from; null for facts written by hand.
    source_message_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("messages.id", ondelete="CASCADE"), nullable=True, index=True
    )
    seq: Mapped[int] = mapped_column(Integer)  # seq of that line: when it became true
    # The fact that replaced this one. If that fact goes, this one is true again.
    superseded_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("facts.id", ondelete="SET NULL"), nullable=True, index=True
    )
    pinned: Mapped[bool] = mapped_column(default=False, server_default="false")


class FactKnower(Base):
    """A character who knows a fact."""

    __tablename__ = "fact_knowers"

    fact_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("facts.id", ondelete="CASCADE"), primary_key=True
    )
    entity_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("entities.id", ondelete="CASCADE"), primary_key=True
    )
    # When the character learned it; null if set by hand.
    seq: Mapped[int | None] = mapped_column(Integer, nullable=True)
