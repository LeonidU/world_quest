from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings, read from environment variables (prefix WQ_) or .env."""

    model_config = SettingsConfigDict(env_prefix="WQ_", env_file=".env", extra="ignore")

    database_url: str = "postgresql+asyncpg://wq:wq@localhost:5432/worldquest"

    # Session cookie
    session_cookie_name: str = "wq_session"
    session_ttl_days: int = 30
    cookie_secure: bool = False  # set True behind HTTPS

    # Login throttling: max failed attempts per (ip, login) within the window
    login_max_failures: int = 10
    login_window_seconds: int = 900

    # Frontend dev server origin(s) allowed by CORS; empty in production (same origin via nginx)
    cors_origins: list[str] = []


@lru_cache
def get_settings() -> Settings:
    return Settings()
