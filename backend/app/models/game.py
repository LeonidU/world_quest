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
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
