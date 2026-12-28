"""Logging in: password, then the code of the phone, then a login the server knows (docs/LOGIN_SAFETY.md)."""
import hashlib

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.service import record_audit
from app.auth import attempts, rules, second_step, sessions
from app.auth.models import CODE, PASSWORD, PASSWORD_CHANGED, RECOVERY, SECOND_STEP_RESET, LoginSession
from app.auth.sessions import Visitor
from app.core.exceptions import ConflictError, PermissionDeniedError, ValidationError
from app.core.security import TICKET, create_ticket, decode_token, hash_password, verify_password
from app.rbac.models import User

LOGIN = "login_session"                    # session.info: the login of this request
_nobody = hash_password("nobody has this password")          # a name that does not exist takes as long as one that does


async def _user(session: AsyncSession, *where) -> User | None:
    return (await session.execute(select(User).where(User.is_deleted.is_(False), *where))).scalar_one_or_none()


def _pw_mark(user: User) -> str:
    return hashlib.sha256(user.password_hash.encode()).hexdigest()[:16]


async def password(session: AsyncSession, username: str, typed: str, who: Visitor) -> tuple[User, str]:
    """The first step. Returns the person and, when the second step is on, a ticket for it (5 minutes)."""
    from app.auth.deps import can_sign_in
    user = await _user(session, User.username == username)
    a = await attempts.begin(session, PASSWORD, username, user.id if user else None, who.device_hash, who.ip)
    if not verify_password(typed, user.password_hash if user else _nobody) or user is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Incorrect username or password")
    await attempts.passed(session, a)
    if not await can_sign_in(session, user):
        await session.commit()
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="This account is disabled")
    try:
        rules.check_address(user, who.ip)
    except PermissionDeniedError:
        await session.commit()
        raise
    second = await rules.second_step_of(session, user.id)
    if len(typed) < rules.shortest(second is not None or rules.compulsory(user)):
        user.must_change_password = True                       # from before the longer rule
    await session.commit()
    return user, create_ticket(user.id, _pw_mark(user), who.device_hash) if second else ""


async def enter(session: AsyncSession, user: User, who: Visitor, how: str = PASSWORD) -> tuple[LoginSession, str]:
    s, token = await sessions.start(session, user.id, who)
    await record_audit(session, actor_user_id=user.id, action="login", entity_type="user", entity_id=user.id,
                       after={"device": s.device_name, "address": s.ip_address, "step": how})
    await session.commit()
    return s, token


async def code(session: AsyncSession, ticket: str, typed: str, recovery: bool, who: Visitor) -> tuple[User, LoginSession, str]:
    """The second step."""
    again = HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Please enter your password again")
    from app.auth.deps import can_sign_in
    try:
        payload = decode_token(ticket)
        user = await _user(session, User.id == int(payload["sub"]))
    except Exception:
        raise again
    if (payload.get("type") != TICKET or user is None or payload.get("pw") != _pw_mark(user) or payload.get("dev") != who.device_hash
            or not await can_sign_in(session, user)):
        raise again
    rules.check_address(user, who.ip)
    how = RECOVERY if recovery else CODE
    if not await _second(session, user, typed, how, who):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED,
                            detail="This recovery code is wrong or was used before" if recovery else "This code is wrong or was used before. Wait for the next one")
    s, token = await enter(session, user, who, how)
    return user, s, token


async def _second(session: AsyncSession, user: User, typed: str, how: str, who: Visitor) -> bool:
    z = await rules.second_step_of(session, user.id)
    if z is None:
        return False
    a = await attempts.begin(session, how, user.username, user.id, who.device_hash, who.ip)
    good = await (second_step.use_recovery_code if how == RECOVERY else second_step.check_code)(session, z, typed)
    if good:
        await attempts.passed(session, a)
    await session.commit()
    return good


async def prove(session: AsyncSession, user: User, who: Visitor, typed_password: str, typed_code: str) -> None:
    """Before a change of the login itself: the present password and, when it is on, a code."""
    a = await attempts.begin(session, PASSWORD, user.username, user.id, who.device_hash, who.ip)
    if not verify_password(typed_password, user.password_hash):
        raise ValidationError("The password is not right.", details={"field_errors": {"password": "The password is not right."}})
    await attempts.passed(session, a)
    await session.commit()
    if await rules.second_step_of(session, user.id) is not None:
        await prove_code(session, user, who, typed_code)


async def prove_code(session: AsyncSession, user: User, who: Visitor, typed_code: str) -> None:
    how = CODE if len("".join(typed_code.split())) == second_step.DIGITS else RECOVERY
    if not await _second(session, user, typed_code, how, who):
        message = "This code is wrong or was used before."
        raise ValidationError(message, details={"field_errors": {"code": message}})


async def change_password(session: AsyncSession, user: User, who: Visitor, old: str, new: str, typed_code: str) -> tuple[LoginSession, str]:
    """All logins of the person end; the one in use starts again."""
    second = await rules.second_step_of(session, user.id) is not None or rules.compulsory(user)
    rules.check_password(new, second, "new_password")
    if new == old:
        message = "Choose a password that is different from the present one."
        raise ValidationError(message, details={"field_errors": {"new_password": message}})
    await prove(session, user, who, old, typed_code)
    user.password_hash, user.must_change_password = hash_password(new), False
    await sessions.end(session, PASSWORD_CHANGED, LoginSession.user_id == user.id)
    await record_audit(session, actor_user_id=user.id, action="password_changed", entity_type="user", entity_id=user.id)
    return await enter(session, user, who)


async def turn_off(session: AsyncSession, user: User, who: Visitor, typed_password: str, typed_code: str) -> None:
    if rules.compulsory(user):
        raise ConflictError("The second step is compulsory for your role.")
    z = await rules.second_step_of(session, user.id)
    if z is None:
        raise ConflictError("The second step is not on.")
    await prove(session, user, who, typed_password, typed_code)
    await remove(session, user, user.id, "second_step_off", keep=session.info[LOGIN].id)


async def remove(session: AsyncSession, user: User, actor_id: int | None, action: str, keep: int | None = None) -> None:
    """Takes the second step away and ends the person's logins. Commits."""
    z = await rules.second_step_of(session, user.id)
    if z is not None:
        await session.delete(z)
    n = await sessions.end(session, SECOND_STEP_RESET, LoginSession.user_id == user.id, keep=keep)
    await record_audit(session, actor_user_id=actor_id, action=action, entity_type="user", entity_id=user.id,
                       after={"username": user.username, "logins_ended": n})
    await session.commit()
