"""Авторизация с ролями: owner / manager / master."""
import hashlib
import os
import secrets
import logging
from typing import Optional

from fastapi import Request
from fastapi.responses import RedirectResponse
from itsdangerous import URLSafeTimedSerializer

from webapp import db_users

logger = logging.getLogger(__name__)

# sid -> {"id", "username", "role", "linked_user_id"}
_ACTIVE_SESSIONS: dict[str, dict] = {}

_SECRET_KEY = os.getenv("WEB_SECRET_KEY")
if not _SECRET_KEY:
    raise RuntimeError("WEB_SECRET_KEY не задан в .env")
_serializer = URLSafeTimedSerializer(_SECRET_KEY, salt="webapp-session")

COOKIE_NAME = "boroda_session"
SESSION_MAX_AGE = 7 * 24 * 3600  # 7 дней


# ---------- Хеш пароля ----------
def hash_password(password: str, salt: str | None = None) -> str:
    if salt is None:
        salt = secrets.token_hex(16)
    h = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 100_000)
    return f"{salt}${h.hex()}"


def verify_password(password: str, stored: str) -> bool:
    if not stored or "$" not in stored:
        return False
    try:
        salt, _ = stored.split("$", 1)
    except ValueError:
        return False
    return secrets.compare_digest(hash_password(password, salt), stored)


# ---------- Аутентификация ----------
def authenticate(username: str, password: str) -> Optional[dict]:
    username = (username or "").strip().lower()
    if not username or not password:
        return None
    u = db_users.get_by_username(username)
    if not u or not u.get("is_active"):
        return None
    if not verify_password(password, u["password_hash"]):
        return None
    return u


# ---------- Сессии ----------
def create_session(user: dict) -> str:
    sid = secrets.token_urlsafe(32)
    _ACTIVE_SESSIONS[sid] = {
        "sid": sid,
        "id": user["id"],
        "username": user["username"],
        "role": user["role"],
        "linked_user_id": user.get("linked_user_id"),
    }
    return _serializer.dumps({"sid": sid})


def get_current_user(request: Request) -> Optional[dict]:
    token = request.cookies.get(COOKIE_NAME)
    if not token:
        return None
    try:
        data = _serializer.loads(token, max_age=SESSION_MAX_AGE)
    except Exception:
        return None
    sid = data.get("sid")
    return _ACTIVE_SESSIONS.get(sid)


def is_authenticated(request: Request) -> bool:
    return get_current_user(request) is not None


def destroy_session(request: Request) -> None:
    token = request.cookies.get(COOKIE_NAME)
    if not token:
        return
    try:
        data = _serializer.loads(token, max_age=SESSION_MAX_AGE)
        _ACTIVE_SESSIONS.pop(data.get("sid"), None)
    except Exception:
        pass


def check_access(request: Request, roles: list[str]):
    """Проверка доступа. Возвращает (user, redirect_response).

    Если user — не None, значит доступ разрешён, redirect = None.
    Если redirect — не None, нужно сделать return redirect.
    """
    user = get_current_user(request)
    if not user:
        return None, RedirectResponse(url="/login", status_code=302)
    if user["role"] not in roles:
        return None, RedirectResponse(url="/dashboard?error=access", status_code=302)
    return user, None
