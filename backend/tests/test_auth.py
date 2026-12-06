from httpx import AsyncClient
from sqlalchemy import select

from app.db import SessionLocal
from app.models import AuthSession, User

USER = {"username": "Leonid", "email": "Leo@Example.com", "password": "correct horse"}


async def register(client: AsyncClient, **overrides: str) -> dict[str, str]:
    body = {**USER, **overrides}
    r = await client.post("/api/auth/register", json=body)
    assert r.status_code == 201, r.text
    return r.json()  # type: ignore[no-any-return]


async def test_health(client: AsyncClient) -> None:
    r = await client.get("/api/health")
    assert r.status_code == 200
    assert r.json() == {"status": "ok", "database": "ok"}


async def test_register_logs_in_and_normalises(client: AsyncClient) -> None:
    data = await register(client)
    assert data["username"] == "leonid"
    assert data["email"] == "leo@example.com"
    assert "password" not in data and "password_hash" not in data

    r = await client.get("/api/auth/me")
    assert r.status_code == 200
    assert r.json()["username"] == "leonid"


async def test_password_is_hashed_and_token_not_stored(client: AsyncClient) -> None:
    await register(client)
    token = client.cookies.get("wq_session")
    assert token
    async with SessionLocal() as db:
        user = (await db.execute(select(User))).scalar_one()
        assert user.password_hash.startswith("$argon2id$")
        session = (await db.execute(select(AuthSession))).scalar_one()
        assert token.encode() != session.token_hash


async def test_session_cookie_flags(client: AsyncClient) -> None:
    r = await client.post("/api/auth/register", json=USER)
    cookie = r.headers["set-cookie"].lower()
    assert "httponly" in cookie
    assert "samesite=lax" in cookie


async def test_duplicate_username_or_email(client: AsyncClient) -> None:
    await register(client)
    r = await client.post(
        "/api/auth/register", json={**USER, "email": "other@example.com", "username": "LEONID"}
    )
    assert r.status_code == 409
    r = await client.post("/api/auth/register", json={**USER, "username": "someone"})
    assert r.status_code == 409


async def test_register_validation(client: AsyncClient) -> None:
    r = await client.post("/api/auth/register", json={**USER, "password": "short"})
    assert r.status_code == 422
    r = await client.post("/api/auth/register", json={**USER, "username": "bad name!"})
    assert r.status_code == 422
    r = await client.post("/api/auth/register", json={**USER, "email": "not-an-email"})
    assert r.status_code == 422


async def test_login_with_username_or_email(client: AsyncClient) -> None:
    await register(client)
    client.cookies.clear()
    assert (await client.get("/api/auth/me")).status_code == 401

    for login in ("leonid", "LEO@example.com"):
        client.cookies.clear()
        body = {"login": login, "password": USER["password"]}
        r = await client.post("/api/auth/login", json=body)
        assert r.status_code == 200, r.text
        assert (await client.get("/api/auth/me")).status_code == 200


async def test_login_wrong_password_and_unknown_user(client: AsyncClient) -> None:
    await register(client)
    client.cookies.clear()
    r = await client.post("/api/auth/login", json={"login": "leonid", "password": "nope"})
    assert r.status_code == 401
    r = await client.post("/api/auth/login", json={"login": "ghost", "password": "nope"})
    assert r.status_code == 401
    assert r.json()["detail"] == "Invalid login or password"


async def test_login_throttled_after_repeated_failures(client: AsyncClient) -> None:
    await register(client)
    client.cookies.clear()
    for _ in range(10):
        r = await client.post("/api/auth/login", json={"login": "leonid", "password": "nope"})
        assert r.status_code == 401
    r = await client.post("/api/auth/login", json={"login": "leonid", "password": USER["password"]})
    assert r.status_code == 429


async def test_logout_revokes_session(client: AsyncClient) -> None:
    await register(client)
    token = client.cookies.get("wq_session")
    r = await client.post("/api/auth/logout")
    assert r.status_code == 204
    # Replaying the old cookie must not work: the session row is gone.
    client.cookies.set("wq_session", token or "")
    assert (await client.get("/api/auth/me")).status_code == 401


async def test_garbage_cookie_rejected(client: AsyncClient) -> None:
    client.cookies.set("wq_session", "garbage")
    assert (await client.get("/api/auth/me")).status_code == 401
