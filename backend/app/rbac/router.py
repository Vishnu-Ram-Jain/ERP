"""RBAC admin endpoints: permissions catalog, roles, and user/login management."""
from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import require_permission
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
