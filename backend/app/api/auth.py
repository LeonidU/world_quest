from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, HTTPException, Request, Response, status
from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError

from app.api.deps import CurrentSession, CurrentUser, DbSession, SettingsDep
from app.config import Settings, get_settings
from app.models import AuthSession, User
from app.schemas import LoginRequest, RegisterRequest, UserOut
from app.security import (
    LoginThrottle,
    hash_password,
    hash_session_token,
    new_session_token,
    verify_password,
)

router = APIRouter(prefix="/auth", tags=["auth"])

_settings = get_settings()
throttle = LoginThrottle(_settings.login_max_failures, _settings.login_window_seconds)


async def _start_session(
    db: DbSession, response: Response, request: Request, user: User, settings: Settings
) -> None:
    token = new_session_token()
    ttl = timedelta(days=settings.session_ttl_days)
    db.add(
        AuthSession(
            user_id=user.id,
            token_hash=hash_session_token(token),
            expires_at=datetime.now(UTC) + ttl,
            user_agent=(request.headers.get("user-agent") or "")[:512] or None,
        )
    )
    await db.commit()
    response.set_cookie(
        settings.session_cookie_name,
        token,
        max_age=int(ttl.total_seconds()),
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
        path="/",
    )


@router.post("/register", response_model=UserOut, status_code=status.HTTP_201_CREATED)
async def register(
    body: RegisterRequest,
    request: Request,
    response: Response,
    db: DbSession,
    settings: SettingsDep,
) -> User:
    user = User(
        username=body.username.lower(),
        email=body.email.lower(),
        password_hash=hash_password(body.password),
    )
    db.add(user)
    try:
        await db.flush()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(
            status.HTTP_409_CONFLICT, "Username or email is already taken"
        ) from None
    await _start_session(db, response, request, user, settings)
    return user


@router.post("/login", response_model=UserOut)
async def login(
    body: LoginRequest,
    request: Request,
    response: Response,
    db: DbSession,
    settings: SettingsDep,
) -> User:
    login_value = body.login.strip().lower()
    client_ip = request.client.host if request.client else "unknown"
    key = f"{client_ip}:{login_value}"
    if throttle.is_blocked(key):
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS, "Too many failed attempts, try again later"
        )

    result = await db.execute(
        select(User).where(or_(User.username == login_value, User.email == login_value))
    )
    user = result.scalar_one_or_none()
    password_ok = verify_password(body.password, user.password_hash if user else None)
    if user is None or not password_ok:
        throttle.record_failure(key)
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid login or password")

    throttle.reset(key)
    await _start_session(db, response, request, user, settings)
    return user


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(
    session: CurrentSession, response: Response, db: DbSession, settings: SettingsDep
) -> None:
    await db.delete(session)
    await db.commit()
    response.delete_cookie(settings.session_cookie_name, path="/")


@router.get("/me", response_model=UserOut)
async def me(user: CurrentUser) -> User:
    return user
