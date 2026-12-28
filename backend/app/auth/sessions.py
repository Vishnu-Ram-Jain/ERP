"""The list of logins the server keeps (docs/LOGIN_SAFETY.md). Every request is compared with it, so a login ends at once.

The long-lived token is in a cookie that page scripts cannot read, and changes at each renewal. An old one used again later
means that somebody has a copy: the login ends. Two tabs renewing at the same moment get the same new token."""
import base64
import datetime as dt
import hashlib
import hmac
import re
import secrets
from dataclasses import dataclass

from fastapi import Request, Response
from sqlalchemy import or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.attempts import now
from app.auth.models import EXPIRED, LOGOUT, TOKEN_REUSED, LoginSession
from app.common.locking import lock_row
from app.core.config import settings
from app.core.exceptions import PermissionDeniedError

IDLE = dt.timedelta(hours=12)
SAME_MOMENT = dt.timedelta(seconds=60)
DEVICE_AGE = 400 * 24 * 3600
S = LoginSession


@dataclass
class Visitor:
    """The computer a request comes from."""
    ip: str
    device: str                 # the mark in its cookie; a new one when it has none
    token: str
    agent: str

    @property
    def device_hash(self) -> str:
        return hashlib.sha256(self.device.encode()).hexdigest()


def _names(request: Request) -> tuple[str, str]:
    """``__Host-``: only this exact address, only over HTTPS. On a development computer every port has its own."""
    if settings.is_production:
        return "__Host-session", "__Host-device"
    port = request.url.port or 80
    return f"session_{port}", f"device_{port}"


def visitor(request: Request) -> Visitor:
    """For every address that starts, renews or ends a login: only the ERP's own pages may call it."""
    if settings.is_production and request.headers.get("origin", "") != settings.public_url.rstrip("/"):
        raise PermissionDeniedError("This login did not come from the address of the ERP.")
    session_name, device_name = _names(request)
    return Visitor(ip=(request.client.host if request.client else "")[:45], device=request.cookies.get(device_name) or secrets.token_urlsafe(24),
                   token=request.cookies.get(session_name, ""), agent=request.headers.get("user-agent", ""))


def write_cookies(request: Request, response: Response, who: Visitor, token: str | None, expires_at: dt.datetime | None = None) -> None:
    session_name, device_name = _names(request)
    rules = {"path": "/", "httponly": True, "secure": settings.is_production, "samesite": "strict"}
    if token:
        response.set_cookie(session_name, token, max_age=max(0, int((expires_at - now()).total_seconds())), **rules)
    else:
        response.delete_cookie(session_name, **rules)
    response.set_cookie(device_name, who.device, max_age=DEVICE_AGE, **rules)


def named(agent: str) -> str:
    """Browser and system in words, for the list of logins."""
    def first(names):
        return next((label for pattern, label in names if re.search(pattern, agent)), "")
    browser = first((("Edg", "Edge"), ("OPR", "Opera"), ("Firefox|FxiOS", "Firefox"), ("Chrome|CriOS", "Chrome"), ("Safari", "Safari")))
    system = first((("iPhone", "iPhone"), ("iPad", "iPad"), ("Android", "Android"), ("Windows", "Windows"), ("Mac OS", "Mac"), ("Linux", "Linux")))
    return " on ".join(x for x in (browser, system) if x) or "Unknown program"


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _next(token: str) -> str:
    """The token after this one: the same for whoever asks twice, not to be found without the server's key."""
    return base64.urlsafe_b64encode(hmac.new(settings.secret_key.encode(), b"next:" + token.encode(), hashlib.sha256).digest()).decode().rstrip("=")


def is_open(s: LoginSession) -> bool:
    return s.ended_at is None and now() < s.expires_at and now() < s.last_used_at + IDLE


async def start(session: AsyncSession, user_id: int, who: Visitor) -> tuple[LoginSession, str]:
    """The caller commits. An earlier login of the same person in this browser ends."""
    if who.token:
        await session.execute(update(S).where(S.token_hash == _hash(who.token), S.user_id == user_id, S.ended_at.is_(None))
                              .values(ended_at=now(), ended_reason=LOGOUT))
    token = secrets.token_urlsafe(32)
    s = LoginSession(user_id=user_id, token_hash=_hash(token), device_hash=who.device_hash, device_name=named(who.agent), ip_address=who.ip,
                     created_at=now(), last_used_at=now(), expires_at=now() + dt.timedelta(days=settings.refresh_token_expire_days))
    session.add(s)
    await session.flush()
    return s, token


async def renew(session: AsyncSession, token: str) -> tuple[LoginSession, str] | None:
    """The login and its next token, or None. Commits."""
    if not token:
        return None
    h = _hash(token)
    found = select(S.id).where(or_(S.token_hash == h, S.previous_token_hash == h))
    if (sid := (await session.execute(found)).scalar_one_or_none()) is None:
        return None
    await lock_row(session, LoginSession, sid, "ip_address")
    s = (await session.execute(select(S).where(S.id == sid).execution_options(populate_existing=True))).scalar_one()
    if s.ended_at is None and not is_open(s):
        s.ended_at, s.ended_reason = now(), EXPIRED
    elif s.ended_at is None and s.token_hash == h:
        s.previous_token_hash, s.token_hash, s.last_used_at = h, _hash(_next(token)), now()
        await session.commit()
        return s, _next(token)
    elif s.ended_at is None and s.previous_token_hash == h:
        if now() - s.last_used_at <= SAME_MOMENT:
            await session.commit()
            return s, _next(token)
        s.ended_at, s.ended_reason = now(), TOKEN_REUSED
    await session.commit()
    return None


async def end(session: AsyncSession, reason: str, *where, keep: int | None = None) -> int:
    """Ends the logins that fit; the caller commits. ``keep``: the one in use."""
    r = await session.execute(update(S).where(S.ended_at.is_(None), *where, *([S.id != keep] if keep else []))
                              .values(ended_at=now(), ended_reason=reason).execution_options(synchronize_session=False))
    return r.rowcount


async def end_token(session: AsyncSession, token: str) -> int | None:
    """Log out. Returns the person."""
    if not token:
        return None
    h = _hash(token)
    s = (await session.execute(select(S).where(or_(S.token_hash == h, S.previous_token_hash == h), S.ended_at.is_(None)))).scalar_one_or_none()
    if s is None:
        return None
    s.ended_at, s.ended_reason = now(), LOGOUT
    return s.user_id


async def open_ones(session: AsyncSession, user_id: int) -> list[LoginSession]:
    rows = (await session.execute(select(S).where(S.user_id == user_id, S.ended_at.is_(None)).order_by(S.last_used_at.desc(), S.id.desc()))).scalars()
    return [s for s in rows if is_open(s)]


