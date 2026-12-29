"""Password hashing (Argon2) and JWT token helpers."""
import datetime as dt

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import Argon2Error

from app.core.config import settings

_hasher = PasswordHasher()

ACCESS = "access"
TICKET = "ticket"                # the password was right; only for the second step


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return _hasher.verify(password_hash, password)
    except Argon2Error:
        return False


def _instance() -> str:
    """In every token: one of another instance is refused, even if both had the same key."""
    return f"{settings.instance_letter.strip() or '-'}:{settings.instance_uid.strip()}"


def _create_token(subject: int | str, token_type: str, expires: dt.timedelta, **more) -> str:
    now = dt.datetime.now(dt.timezone.utc)
    payload = {
        "sub": str(subject),
        "type": token_type,
        "iat": now,
        "exp": now + expires,
        "ins": _instance(),
        **more,
    }
    return jwt.encode(payload, settings.secret_key, algorithm=settings.jwt_algorithm)


def create_access_token(subject: int | str, login_id: int) -> str:
    """Names the login it belongs to: when that ends, the token stops at the next request."""
    return _create_token(
        subject, ACCESS, dt.timedelta(minutes=settings.access_token_expire_minutes), sid=login_id
    )


def create_ticket(subject: int | str, password_mark: str, device_hash: str) -> str:
    return _create_token(subject, TICKET, dt.timedelta(minutes=5), pw=password_mark, dev=device_hash)


def decode_token(token: str) -> dict:
    payload = jwt.decode(token, settings.secret_key, algorithms=[settings.jwt_algorithm])
    if payload.get("ins") != _instance():
        raise jwt.InvalidTokenError("A token of another instance")
    return payload
