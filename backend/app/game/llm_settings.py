"""Per-user LLM providers and role bindings."""

import uuid
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.crypto import decrypt, encrypt, key_hint
from app.llm.adapter import LLM, LLMError, normalize_base_url
from app.models import UserSettings
from app.schemas_game import (
    ROLE_KEYS,
    ProviderIn,
    ProviderOut,
    RoleBinding,
    RoleKey,
    SettingsIn,
    SettingsOut,
)

DEFAULT_TEMPERATURE: dict[RoleKey, float] = {
    "director": 0.6,
    "narrator": 0.9,
    "npc_voice": 0.9,
    "npc_cards": 1.0,
    "fact_keeper": 0.2,
}

ROLE_TITLES: dict[RoleKey, str] = {
    "director": "Режиссёр",
    "narrator": "Рассказчик",
    "npc_voice": "Голос NPC",
    "npc_cards": "Генератор карточек NPC",
    "fact_keeper": "Летописец фактов",
}


async def load(db: AsyncSession, user_id: uuid.UUID) -> UserSettings:
    us = await db.get(UserSettings, user_id)
    if us is None:
        us = UserSettings(user_id=user_id, providers=[], roles={}, sample_seeded=False)
        db.add(us)
        await db.flush()
    return us


def _roles(us: UserSettings) -> dict[RoleKey, RoleBinding]:
    out: dict[RoleKey, RoleBinding] = {}
    for key in ROLE_KEYS:
        raw = us.roles.get(key)
        out[key] = (
            RoleBinding.model_validate(raw)
            if raw
            else RoleBinding(temperature=DEFAULT_TEMPERATURE[key])
        )
    return out


def to_out(us: UserSettings) -> SettingsOut:
    return SettingsOut(
        providers=[
            ProviderOut(
                id=p["id"],
                name=p.get("name", ""),
                kind=p["kind"],
                base_url=p.get("baseUrl", ""),
                api_key_hint=p.get("apiKeyHint"),
                context_length=p.get("contextLength"),
            )
            for p in us.providers
        ],
        roles=_roles(us),
    )


def apply(us: UserSettings, data: SettingsIn) -> None:
    old = {p["id"]: p for p in us.providers}
    providers: list[dict[str, Any]] = []
    for p in data.providers:
        prev = old.get(p.id, {})
        entry: dict[str, Any] = {
            "id": p.id,
            "name": p.name.strip(),
            "kind": p.kind,
            "baseUrl": normalize_base_url(p.kind, p.base_url),
            "apiKeyEnc": prev.get("apiKeyEnc"),
            "apiKeyHint": prev.get("apiKeyHint"),
            "contextLength": p.context_length if p.kind == "ollama" else None,
        }
        if p.api_key and p.api_key.strip():
            key = p.api_key.strip()
            entry["apiKeyEnc"] = encrypt(key)
            entry["apiKeyHint"] = key_hint(key)
        providers.append(entry)
    ids = {p["id"] for p in providers}
    roles: dict[str, Any] = {}
    for key, binding in data.roles.items():
        if binding.provider_id not in ids:
            binding = binding.model_copy(update={"provider_id": None})
        roles[key] = binding.model_dump(by_alias=True)
    us.providers = providers
    us.roles = roles


def stored_key(us: UserSettings, provider_id: str) -> str:
    for p in us.providers:
        if p["id"] == provider_id and p.get("apiKeyEnc"):
            return decrypt(p["apiKeyEnc"])
    return ""


def provider_key(us: UserSettings, p: ProviderIn) -> str:
    if p.api_key and p.api_key.strip():
        return p.api_key.strip()
    return stored_key(us, p.id)


def llm_for(us: UserSettings, role: RoleKey) -> LLM:
    """The LLM bound to a role. Roles without a provider or model fall back to the narrator."""
    roles = _roles(us)
    binding = roles[role]
    narrator = roles["narrator"]
    provider_id = binding.provider_id or narrator.provider_id
    model = binding.model.strip() if binding.provider_id else ""
    if not model:
        model = narrator.model.strip() if provider_id == narrator.provider_id else ""
    provider = next((p for p in us.providers if p["id"] == provider_id), None)
    if provider is None:
        raise LLMError(
            f"для роли «{ROLE_TITLES[role]}» не выбран провайдер. Открой настройки и назначь "
            "провайдера хотя бы рассказчику"
        )
    if not model:
        raise LLMError(f"для роли «{ROLE_TITLES[role]}» не указана модель")
    return LLM(
        kind=provider["kind"],
        base_url=provider.get("baseUrl", ""),
        api_key=stored_key(us, provider["id"]),
        model=model,
        temperature=binding.temperature,
        context_length=provider.get("contextLength"),
    )
