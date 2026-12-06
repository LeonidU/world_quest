from fastapi import APIRouter

from app.api.deps import CurrentUser, DbSession
from app.game import llm_settings
from app.llm.adapter import LLMError, list_models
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
    try:
        models = await list_models(p.kind, p.base_url.strip(), key)
    except LLMError as exc:
        return ConnectionCheck(ok=False, message=f"Ошибка: {exc}", models=[])
    return ConnectionCheck(ok=True, message="Соединение есть", models=models)
