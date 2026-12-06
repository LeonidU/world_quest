"""Encryption of users' LLM API keys at rest (AES-256-GCM)."""

import base64
import os
import secrets
from functools import lru_cache
from pathlib import Path

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.config import get_settings

_NONCE = 12


@lru_cache
def _key() -> bytes:
    settings = get_settings()
    if settings.secret_key:
        key = base64.b64decode(settings.secret_key)
    else:
        path = Path(settings.secret_key_file)
        if path.exists():
            key = base64.b64decode(path.read_text().strip())
        else:
            key = secrets.token_bytes(32)
            path.parent.mkdir(parents=True, exist_ok=True)
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "w") as f:
                f.write(base64.b64encode(key).decode())
    if len(key) != 32:
        raise RuntimeError("WQ_SECRET_KEY must be base64 of exactly 32 bytes")
    return key


def encrypt(plaintext: str) -> str:
    nonce = secrets.token_bytes(_NONCE)
    data = AESGCM(_key()).encrypt(nonce, plaintext.encode(), None)
    return base64.b64encode(nonce + data).decode()


def decrypt(token: str) -> str:
    raw = base64.b64decode(token)
    return AESGCM(_key()).decrypt(raw[:_NONCE], raw[_NONCE:], None).decode()


def key_hint(api_key: str) -> str:
    return f"…{api_key[-4:]}" if len(api_key) >= 8 else "…"
