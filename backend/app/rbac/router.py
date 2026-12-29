"""RBAC admin endpoints: permissions catalog, roles, and user/login management."""
from fastapi import APIRouter, Depends, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import manage, sessions
from app.auth.deps import require_permission
from app.auth.router import login_rows
from app.auth.schemas import LoginOverview, LoginRow, ResetIn
from app.core.database import get_session
from app.rbac import service
from app.rbac.models import Permission, Role, User
from app.rbac.schemas import (
    PermissionOut,
    RoleOut,
    UserCreate,
    UserOut,
    UserUpdate,
)

router = APIRouter(prefix="/rbac", tags=["rbac"])

MANAGE = require_permission("user:manage")


@router.get("/permissions", response_model=list[PermissionOut])
async def list_permissions(
    session: AsyncSession = Depends(get_session), _=Depends(MANAGE)
):
    rows = (
        await session.execute(select(Permission).order_by(Permission.module, Permission.code))
    ).scalars().all()
    return rows


@router.get("/roles", response_model=list[RoleOut])
async def list_roles(session: AsyncSession = Depends(get_session), _=Depends(MANAGE)):
    rows = (
        await session.execute(select(Role).order_by(Role.name))
    ).scalars().all()
    return rows


@router.get("/users", response_model=list[UserOut])
async def list_users(session: AsyncSession = Depends(get_session), _=Depends(MANAGE)):
    users = await service.list_users(session)
    return [service.to_user_out(u) for u in users]


@router.post("/users", response_model=UserOut, status_code=201)
async def create_user(
    body: UserCreate,
    session: AsyncSession = Depends(get_session),
    actor: User = Depends(MANAGE),
):
    user = await service.create_user(session, body, actor)
    return service.to_user_out(user)


@router.put("/users/{user_id}", response_model=UserOut)
async def update_user(
    user_id: int,
    body: UserUpdate,
    session: AsyncSession = Depends(get_session),
    actor: User = Depends(MANAGE),
):
    user = await service.update_user(session, user_id, body, actor)
    return service.to_user_out(user)


# ------------------------------------------------------------------ logins of other people (docs/LOGIN_SAFETY.md)
@router.get("/logins", response_model=LoginOverview)
async def logins(session: AsyncSession = Depends(get_session), _=Depends(MANAGE)):
    """Who is logged in, the wrong tries of the last 24 hours, and the alerts."""
    return await manage.overview(session)


@router.get("/users/{user_id}/logins", response_model=list[LoginRow])
async def user_logins(user_id: int, session: AsyncSession = Depends(get_session), actor: User = Depends(MANAGE)):
    user = await manage.person(session, user_id, actor)
    return login_rows(await sessions.open_ones(session, user.id), session.info["login_session"].id)


@router.post("/users/{user_id}/end-logins", status_code=204)
async def end_logins(user_id: int, login_id: int | None = None, session: AsyncSession = Depends(get_session), actor: User = Depends(MANAGE)):
    await manage.end_logins(session, user_id, actor, login_id)


@router.post("/users/{user_id}/end-wait", status_code=204)
async def end_wait(user_id: int, session: AsyncSession = Depends(get_session), actor: User = Depends(MANAGE)):
    await manage.end_wait(session, user_id, actor)


@router.post("/users/{user_id}/reset-second-step", status_code=204)
async def reset_second_step(user_id: int, body: ResetIn, request: Request, session: AsyncSession = Depends(get_session),
                            actor: User = Depends(MANAGE)):
    await manage.reset_second_step(session, user_id, actor, sessions.visitor(request), body.password, body.code)
