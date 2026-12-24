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

    # Key for encrypting users' LLM API keys (AES-256-GCM), base64 of 32 bytes.
    # If empty, a key is generated once and kept in secret_key_file.
    secret_key: str = ""
    secret_key_file: str = "data/secret.key"  # noqa: S105 (a path, not a secret)

    # NPC encounters are decided by code, not by the LLM.
    encounter_chance: float = 0.3  # chance per player turn once the cooldown has passed
    encounter_cooldown_turns: int = 3  # turns between two random encounters
    # A player's turn: the director stages up to this many lines (narrator and characters).
    turn_lines: int = 6
    max_new_npcs: int = 3  # new character cards per turn (or god-mode round)
    # After each answer, ask the card model whether anyone without a card spoke or acted.
    npc_scan: bool = True
    # God mode: the director plans a short exchange of lines at a time.
    god_lines_per_round: int = 4
    # The book of facts: after each answer one more call reads new facts out of it.
    facts: bool = True
    facts_batch_lines: int = 16  # lines read in one call
    facts_every_lines: int = 6  # god mode: read after this many new lines
    facts_in_prompt: int = 40  # facts the director and the narrator see
    facts_in_voice_prompt: int = 20  # facts a character sees, out of those it knows
    facts_in_keeper_prompt: int = 60  # known facts the keeper compares the new lines with
    history_messages: int = 30  # recent messages the LLM roles see
    llm_timeout_seconds: float = 120.0
    # Local models load and read long prompts slowly; this is the wait for a single answer.
    ollama_timeout_seconds: float = 600.0
    llamacpp_timeout_seconds: float = 600.0


@lru_cache
def get_settings() -> Settings:
    return Settings()
