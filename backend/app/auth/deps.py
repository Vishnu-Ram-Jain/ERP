"""Authentication & authorization dependencies."""
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import rules, sessions
from app.auth.models import LoginSession
from app.core.config import settings
from app.core.database import get_session
from app.core.exceptions import PermissionDeniedError
from app.core.security import ACCESS, decode_token
from app.modules.branches import service as branches
from app.rbac.models import User

oauth2_scheme = OAuth2PasswordBearer(tokenUrl=f"{settings.api_prefix}/auth/login")

_credentials_exc = HTTPException(
    status_code=status.HTTP_401_UNAUTHORIZED,
    detail="Could not validate credentials",
    headers={"WWW-Authenticate": "Bearer"},
)


async def can_sign_in(session: AsyncSession, user: User | None) -> bool:
    """A login works only while the account is active AND, when it belongs to an
    employee, that employee is still active (deactivating a leaver blocks their login;
    re-activating the employee restores it)."""
    if user is None or not user.is_active or user.is_deleted:
        return False
    if user.employee_id is None:
        return True
    from app.modules.employees.models import Employee

    row = (
        await session.execute(
            select(Employee.is_active, Employee.is_deleted).where(Employee.id == user.employee_id)
        )
    ).one_or_none()
    return row is not None and row.is_active and not row.is_deleted


async def signed_in_user(
    token: str = Depends(oauth2_scheme),
    session: AsyncSession = Depends(get_session),
) -> User:
    try:
        payload = decode_token(token)
        user_id, login_id = int(payload["sub"]), int(payload["sid"])
    except Exception:
        raise _credentials_exc

    if payload.get("type") != ACCESS:
        raise _credentials_exc

    row = (
        await session.execute(
            select(User, LoginSession).join(LoginSession, LoginSession.user_id == User.id)
            .where(User.id == user_id, LoginSession.id == login_id, User.is_deleted.is_(False))
        )
    ).one_or_none()

    if row is None or not sessions.is_open(row[1]) or not await can_sign_in(session, row[0]):
        raise _credentials_exc
    session.info["login_session"] = row[1]
    return row[0]


async def get_current_user(
    request: Request,
    user: User = Depends(signed_in_user),
    session: AsyncSession = Depends(get_session),
) -> User:
    """The person, working in a branch that is theirs (compared at every request)."""
    await rules.ready(session, user)
    await branches.enter(session, user, request.headers.get(branches.HEADER))
    from app.modules.branches import guard           # it knows every module; they all import this file
    await guard.check(session, request, user.effective_permission_codes)
    return user


def require_permission(*required: str):
    """Dependency factory: allow only users holding at least one of ``required`` codes.

    A refusal is the application's own error envelope (403, code ``permission_denied``),
    like every other application refusal, so clients can tell it apart from a 403 of a
    proxy or gateway. It is raised before the endpoint runs: nothing was done."""

    async def checker(user: User = Depends(get_current_user)) -> User:
        codes = user.effective_permission_codes
        if "*" in codes or any(code in codes for code in required):
            return user
        raise PermissionDeniedError("You do not have permission to perform this action.")

    return checker
