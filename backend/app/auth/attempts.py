"""Wrong passwords and codes: a growing wait, never a lock (docs/LOGIN_SAFETY.md).

* The first five wrong tries cost nothing, then 30 seconds, 1, 2, 5 and at most 15 minutes after each further one.
* A computer where the person has logged in before has its own count: guesses from elsewhere do not slow down the counter.
* Many wrong tries from one address slow down that address for every name.
* A name that does not exist gets the same answers, so nothing shows which names exist."""
import datetime as dt
import hashlib
import hmac

from sqlalchemy import and_, delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.models import CLEARED, CODE, OK, PASSWORD, RECOVERY, WAITING, WRONG, LoginAttempt, LoginSession
from app.core.config import settings
from app.core.exceptions import AppError

WAITS = (30, 60, 120, 300, 900)
FREE, FREE_FROM_ADDRESS, ALERT = 5, 20, 20
DAY, HOUR, KEPT = dt.timedelta(days=1), dt.timedelta(hours=1), dt.timedelta(days=90)
A = LoginAttempt


class WaitError(AppError):
    status_code = 429
    code = "login_wait"


def now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def fingerprint(kind: str, text: str) -> str:
    """Cannot be guessed back without the server's key."""
    return hmac.new(settings.secret_key.encode(), f"{kind}:{text}".encode(), hashlib.sha256).hexdigest()


def name_hash(username: str) -> str:
    return fingerprint("name", username.strip().lower())


def wait_after(wrong: int, free: int = FREE) -> int:
    """Seconds to wait after the last wrong try."""
    return 0 if wrong <= free else WAITS[min(wrong - free, len(WAITS)) - 1]


def _known(user_id: int):
    return select(LoginSession.device_hash).where(LoginSession.user_id == user_id)


async def _wait(session: AsyncSession, where, since: dt.datetime, free: int) -> int:
    n, last = (await session.execute(select(func.count(), func.max(A.created_at)).where(where, A.result == WRONG, A.created_at > since))).one()
    left = (last + dt.timedelta(seconds=wait_after(n, free)) - now()).total_seconds() if n else 0
    return max(0, int(left + 0.999))


async def waiting(session: AsyncSession, name: str, user_id: int | None, steps: tuple[str, ...], device: str, ip: str, before: int | None = None) -> int:
    """Seconds before the next try counts; 0: now. ``before``: the tries earlier than this one."""
    earlier = [A.step.in_(steps)] + ([A.id < before] if before else [])
    known = user_id is not None and bool((await session.execute(_known(user_id).where(LoginSession.device_hash == device).limit(1))).first())
    if known:
        here = A.device_hash == device
    elif user_id is not None:
        here = A.device_hash.not_in(_known(user_id))
    else:
        here = A.id.is_not(None)
    good = (await session.execute(select(func.max(A.id)).where(
        A.name_hash == name, *earlier[1:], or_(A.result == CLEARED, and_(A.result == OK, here, earlier[0]))))).scalar_one() or 0
    left = await _wait(session, and_(A.name_hash == name, here, A.id > good, *earlier), now() - DAY, FREE)
    if not known:
        left = max(left, await _wait(session, and_(A.ip_address == ip, *earlier[1:]), now() - HOUR, FREE_FROM_ADDRESS))
    return left


def said(seconds: int) -> str:
    return f"{seconds} seconds" if seconds < 60 else f"{-(-seconds // 60)} minute{'s' if seconds > 60 else ''}"


async def begin(session: AsyncSession, step: str, username: str, user_id: int | None, device: str, ip: str) -> LoginAttempt:
    """Written before the password is compared, so that many tries at the same moment are all counted. It stays "wrong" until
    ``passed`` says otherwise."""
    a = LoginAttempt(user_id=user_id, name_hash=name_hash(username), ip_address=ip, device_hash=device, step=step, result=WRONG, created_at=now())
    session.add(a)
    await session.commit()
    if left := await waiting(session, a.name_hash, user_id, (PASSWORD,) if step == PASSWORD else (CODE, RECOVERY), device, ip, before=a.id):
        a.result = WAITING
        await session.commit()
        raise WaitError(f"Too many tries. Wait {said(left)} and try again.", details={"seconds": left})
    return a


async def passed(session: AsyncSession, a: LoginAttempt) -> None:
    a.result = OK
    await session.execute(delete(A).where(A.created_at < now() - KEPT))


async def clear(session: AsyncSession, user_id: int, username: str) -> None:
    session.add(LoginAttempt(user_id=user_id, name_hash=name_hash(username), ip_address="", device_hash="", step=PASSWORD, result=CLEARED,
                             created_at=now()))
    await session.flush()
