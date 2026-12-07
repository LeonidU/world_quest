from fastapi import APIRouter

from app.api.deps import CurrentUser, DbSession
from app.game import llm_settings
from app.llm import llamacpp
from app.llm.adapter import (
    LLMError,
    check_openrouter_key,
    is_openrouter,
    list_models,
    llamacpp_info,
    normalize_base_url,
    ollama_version,
)
from app.schemas_game import ConnectionCheck, ProviderTestRequest, SettingsIn, SettingsOut

router = APIRouter(prefix="/settings", tags=["settings"])


@router.get("", response_model=SettingsOut)
async def get_settings(user: CurrentUser, db: DbSession) -> SettingsOut:
    us = await llm_settings.load(db, user.id)
    await db.commit()
    return llm_settings.to_out(us)


@router.put("", response_model=SettingsOut)
async def save_settings(data: SettingsIn, user: CurrentUser, db: DbSession) -> SettingsOut:
    us = await llm_settings.load(db, user.id)
    llm_settings.apply(us, data)
    await db.commit()
    return llm_settings.to_out(us)


@router.post("/test-provider", response_model=ConnectionCheck)
async def test_provider(
    data: ProviderTestRequest, user: CurrentUser, db: DbSession
) -> ConnectionCheck:
    """Calls the provider's model list with the given or the stored key."""
    us = await llm_settings.load(db, user.id)
    p = data.provider
    key = llm_settings.provider_key(us, p)
    if not key and p.kind == "anthropic":
        return ConnectionCheck(ok=False, message="Не указан ключ API", models=[])
    base_url = normalize_base_url(p.kind, p.base_url)
    message = "Соединение есть"
    try:
        if p.kind == "llamacpp":
            info = await llamacpp_info(base_url, key)
            message = "llama-server на связи"
            if info.build:
                message += f" (сборка {info.build})"
            message += llamacpp.context_note(info.n_ctx)
        if p.kind == "ollama":
            version = await ollama_version(base_url, key)
            message = f"Ollama {version} на связи" if version else "Ollama на связи"
        models = await list_models(p.kind, base_url, key)
        if p.kind == "ollama" and not models:
            message += ", но моделей пока нет: скачай хотя бы одну командой ollama pull"
        if p.kind == "openai-compatible" and is_openrouter(base_url):
            message += ", " + await check_openrouter_key(base_url, key)
    except LLMError as exc:
        return ConnectionCheck(ok=False, message=f"Ошибка: {exc}", models=[], base_url=base_url)
    return ConnectionCheck(ok=True, message=message, models=models, base_url=base_url)
