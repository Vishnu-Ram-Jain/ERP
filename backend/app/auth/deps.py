"""Authentication & authorization dependencies."""
from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import get_session
from app.core.security import ACCESS, decode_token
from app.rbac.models import User

oauth2_scheme = OAuth2PasswordBearer(tokenUrl=f"{settings.api_prefix}/auth/login")

_credentials_exc = HTTPException(
    status_code=status.HTTP_401_UNAUTHORIZED,
    detail="Could not validate credentials",
    headers={"WWW-Authenticate": "Bearer"},
)


async def get_current_user(
    token: str = Depends(oauth2_scheme),
    session: AsyncSession = Depends(get_session),
) -> User:
    try:
        payload = decode_token(token)
        user_id = int(payload["sub"])
    except Exception:
        raise _credentials_exc

    if payload.get("type") != ACCESS:
        raise _credentials_exc

    user = (
        await session.execute(
            select(User).where(User.id == user_id, User.is_deleted.is_(False))
        )
    ).scalar_one_or_none()

    if user is None or not user.is_active:
        raise _credentials_exc
    return user


def require_permission(*required: str):
    """Dependency factory: allow only users holding at least one of ``required`` codes."""

    async def checker(user: User = Depends(get_current_user)) -> User:
        codes = user.effective_permission_codes
        if "*" in codes or any(code in codes for code in required):
            return user
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have permission to perform this action",
        )

    return checker
