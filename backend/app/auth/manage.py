"""Logins of other people: see them, end them, end a wait, reset a lost phone (docs/LOGIN_SAFETY.md)."""
from collections import defaultdict

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.service import record_audit
from app.auth import attempts, rules, service, sessions
from app.auth.attempts import ALERT, DAY, now
from app.auth.models import BY_ADMIN, CLEARED, OK, WRONG, LoginAttempt, LoginSession, UserSecondStep
from app.auth.schemas import LoginOverview, PersonLogin, UnknownNames
from app.auth.sessions import Visitor
from app.core.exceptions import PermissionDeniedError, ValidationError
from app.rbac.models import User
from app.rbac.service import get_user, list_users


async def person(session: AsyncSession, user_id: int, actor: User) -> User:
    user = await get_user(session, user_id)
    if user.is_superuser and not actor.is_superuser:
        raise PermissionDeniedError("Only an Admin can change an Admin's account.")
    return user


async def overview(session: AsyncSession) -> LoginOverview:
    A, since = LoginAttempt, now() - DAY
    people = await list_users(session)
    second = set((await session.execute(select(UserSecondStep.user_id).where(UserSecondStep.confirmed_at.is_not(None)))).scalars())
    logins: dict[int, list[LoginSession]] = defaultdict(list)
    for s in (await session.execute(select(LoginSession).where(LoginSession.ended_at.is_(None)))).scalars():
        if sessions.is_open(s):
            logins[s.user_id].append(s)
    good: dict[int, int] = dict((await session.execute(select(A.user_id, func.max(A.id)).where(
        A.user_id.is_not(None), A.result.in_((OK, CLEARED))).group_by(A.user_id))).all())
    wrong: dict[int, int] = defaultdict(int)
    # A run of wrong tries that ended with a right one was the person; the wait after the others is shown from the fifth on.
    after: dict[int, list] = defaultdict(list)
    for user_id, attempt_id, at in (await session.execute(select(A.user_id, A.id, A.created_at).where(
            A.user_id.is_not(None), A.result == WRONG, A.created_at > since).order_by(A.id))).all():
        wrong[user_id] += 1
        if attempt_id > good.get(user_id, 0):
            after[user_id].append(at)
    rows = []
    for u in people:
        tries = after[u.id]
        waits = bool(tries) and (now() - tries[-1]).total_seconds() < attempts.wait_after(len(tries))
        mine = logins[u.id]
        rows.append(PersonLogin(
            user_id=u.id, username=u.username, full_name=u.full_name, second_step=u.id in second, compulsory=rules.compulsory(u),
            open_logins=len(mine), last_used=max((s.last_used_at for s in mine), default=None), wrong_today=wrong[u.id], waiting=waits,
            alert=len(tries) >= ALERT))
    unknown = [UnknownNames(address=ip, tries=n, last=last) for ip, n, last in (await session.execute(
        select(A.ip_address, func.count(), func.max(A.created_at)).where(A.user_id.is_(None), A.result == WRONG, A.created_at > since)
        .group_by(A.ip_address).order_by(func.count().desc()).limit(20))).all()]
    alerts = [f"{r.username}: {len(after[r.user_id])} wrong tries in 24 hours" for r in rows if r.alert]
    alerts += [f"Unknown names: {x.tries} wrong tries from {x.address} in 24 hours" for x in unknown if x.tries >= ALERT]
    return LoginOverview(people=rows, unknown=unknown, alerts=alerts)


async def end_logins(session: AsyncSession, user_id: int, actor: User, login_id: int | None = None) -> None:
    user = await person(session, user_id, actor)
    n = await sessions.end(session, BY_ADMIN, LoginSession.user_id == user.id, *([LoginSession.id == login_id] if login_id else []))
    await record_audit(session, actor_user_id=actor.id, action="logins_ended", entity_type="user", entity_id=user.id, after={"logins_ended": n})
    await session.commit()


async def end_wait(session: AsyncSession, user_id: int, actor: User) -> None:
    user = await person(session, user_id, actor)
    await attempts.clear(session, user.id, user.username)
    await record_audit(session, actor_user_id=actor.id, action="login_wait_ended", entity_type="user", entity_id=user.id)
    await session.commit()


async def reset_second_step(session: AsyncSession, user_id: int, actor: User, who: Visitor, password: str, code: str) -> None:
    """The phone is lost and no recovery code is left. The Admin proves who they are with their own password and code."""
    if not actor.is_superuser:
        raise PermissionDeniedError("Only an Admin can reset a second step.")
    user = await person(session, user_id, actor)
    if user.id == actor.id:
        raise ValidationError("Another Admin must reset yours, or use one of your recovery codes.")
    await service.prove(session, actor, who, password, code)
    await service.remove(session, user, actor.id, "second_step_reset")
