import os
from collections.abc import AsyncIterator

# Point the app at the test database before anything imports app settings.
os.environ.setdefault("WQ_SECRET_KEY", "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=")
os.environ.setdefault(
    "WQ_DATABASE_URL", "postgresql+asyncpg://wq:wq@localhost:5432/worldquest_test"
)

import pytest  # noqa: E402
from alembic.config import Config  # noqa: E402
from httpx import ASGITransport, AsyncClient  # noqa: E402
from sqlalchemy import text  # noqa: E402

from alembic import command  # noqa: E402
from app.api.auth import throttle  # noqa: E402
from app.db import engine  # noqa: E402
from app.main import app  # noqa: E402

BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _alembic(cmd: str) -> None:
    cfg = Config(os.path.join(BACKEND_DIR, "alembic.ini"))
    cfg.set_main_option("script_location", os.path.join(BACKEND_DIR, "alembic"))
    if cmd == "downgrade":
        command.downgrade(cfg, "base")
    else:
        command.upgrade(cfg, "head")


@pytest.fixture(scope="session", autouse=True)
def migrated_db() -> None:
    # Runs the real migrations, so tests also check that they apply cleanly.
    _alembic("downgrade")
    _alembic("upgrade")


@pytest.fixture(autouse=True)
async def clean_tables() -> AsyncIterator[None]:
    yield
    async with engine.begin() as conn:
        await conn.execute(text("TRUNCATE users, auth_sessions CASCADE"))
    throttle._failures.clear()


@pytest.fixture
async def client() -> AsyncIterator[AsyncClient]:
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        yield c
