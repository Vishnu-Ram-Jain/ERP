"""Auth endpoints: login, refresh, me."""
from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.service import record_audit
from app.auth.deps import can_sign_in, get_current_user
from app.auth.schemas import (
    AccessTokenResponse,
    RefreshRequest,
    TokenResponse,
    UserPublic,
)
from app.core.database import get_session
from app.core.security import (
    REFRESH,
    create_access_token,
    create_refresh_token,
    decode_token,
    verify_password,
)
from app.rbac.models import User

router = APIRouter(prefix="/auth", tags=["auth"])


def _to_public(user: User) -> UserPublic:
    codes = sorted(user.effective_permission_codes)
    return UserPublic(
        id=user.id,
        username=user.username,
        full_name=user.full_name,
        role=user.role.name if user.role else "",
        is_superuser=user.is_superuser,
        permissions=codes,
    )


@router.post("/login", response_model=TokenResponse)
async def login(
    form: OAuth2PasswordRequestForm = Depends(),
    session: AsyncSession = Depends(get_session),
):
    user = (
        await session.execute(
            select(User).where(
                User.username == form.username, User.is_deleted.is_(False)
            )
        )
    ).scalar_one_or_none()

    if user is None or not verify_password(form.password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect username or password",
        )
    if not await can_sign_in(session, user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="This account is disabled"
        )

    await record_audit(
        session, actor_user_id=user.id, action="login", entity_type="user",
        entity_id=user.id,
    )
    await session.commit()

    return TokenResponse(
        access_token=create_access_token(user.id),
        refresh_token=create_refresh_token(user.id),
        user=_to_public(user),
    )


@router.post("/refresh", response_model=AccessTokenResponse)
async def refresh(
    body: RefreshRequest, session: AsyncSession = Depends(get_session)
):
    invalid = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid refresh token"
    )
    try:
        payload = decode_token(body.refresh_token)
        user_id = int(payload["sub"])
    except Exception:
        raise invalid
    if payload.get("type") != REFRESH:
        raise invalid

    user = (
        await session.execute(
            select(User).where(User.id == user_id, User.is_deleted.is_(False))
        )
    ).scalar_one_or_none()
    if not await can_sign_in(session, user):
        raise invalid

    return AccessTokenResponse(access_token=create_access_token(user.id))


@router.get("/me", response_model=UserPublic)
async def me(current: User = Depends(get_current_user)):
    return _to_public(current)
