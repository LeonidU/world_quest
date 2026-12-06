from fastapi import APIRouter
from sqlalchemy import text

from app.api.deps import DbSession
from app.schemas import HealthOut

router = APIRouter(tags=["health"])


@router.get("/health", response_model=HealthOut)
async def health(db: DbSession) -> HealthOut:
    try:
        await db.execute(text("SELECT 1"))
        database = "ok"
    except Exception:  # noqa: BLE001 - report, don't crash the health check
        database = "unavailable"
    return HealthOut(status="ok", database=database)
