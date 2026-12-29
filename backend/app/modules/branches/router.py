"""Branches: the person's own list for the selector, and Settings → Branches."""
from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import require_permission, signed_in_user
from app.core.database import get_session
from app.modules.branches import manage, service
from app.modules.branches.models import Branch
from app.modules.branches.schemas import BranchIn, BranchList, BranchName, BranchOut, StatusIn
from app.rbac.models import User

router = APIRouter(prefix="/branches", tags=["branches"])
CAN_MANAGE = require_permission(service.MANAGE)
CAN_NAME = require_permission("branch:read", "employee:read", "employee:create", "employee:update", service.MANAGE)


@router.get("", response_model=list[BranchOut])
async def my_branches(session: AsyncSession = Depends(get_session), user: User = Depends(signed_in_user)):
    """The branches this login may use. It answers whatever branch the browser still has in mind, so the page can recover."""
    rows, default = await service.branches_of(session, user)
    several = bool(await service.names(session))
    return [BranchOut(several=several, id=b.id, code=b.code, name=b.name, is_active=b.is_active, status=service.status(b), is_default=b.id == default)
            for b in rows]


@router.get("/names", response_model=list[BranchName])
async def branch_names(session: AsyncSession = Depends(get_session), _: User = Depends(CAN_NAME)):
    rows = (await session.execute(select(Branch).where(Branch.is_deleted.is_(False))
                                  .order_by(Branch.sort_order, Branch.number_code))).scalars()
    return [BranchName(id=b.id, name=b.name, status=service.status(b)) for b in rows]


@router.get("/manage", response_model=BranchList)
async def branch_overview(session: AsyncSession = Depends(get_session), _: User = Depends(CAN_MANAGE)):
    return await manage.overview(session)


@router.post("", response_model=BranchList, status_code=201)
async def add_branch(body: BranchIn, session: AsyncSession = Depends(get_session), user: User = Depends(CAN_MANAGE)):
    await manage.create(session, body, user.id)
    return await manage.overview(session)


@router.put("/{branch_id}", response_model=BranchList)
async def change_branch(branch_id: int, body: BranchIn, session: AsyncSession = Depends(get_session),
                        user: User = Depends(CAN_MANAGE)):
    await manage.update(session, branch_id, body, user.id)
    return await manage.overview(session)


@router.post("/{branch_id}/status", response_model=BranchList)
async def change_status(branch_id: int, body: StatusIn, session: AsyncSession = Depends(get_session),
                        user: User = Depends(CAN_MANAGE)):
    await manage.set_status(session, branch_id, body.status, user)
    return await manage.overview(session)


@router.delete("/{branch_id}", status_code=204)
async def remove_branch(branch_id: int, session: AsyncSession = Depends(get_session), user: User = Depends(CAN_MANAGE)):
    await manage.remove(session, branch_id, user.id)
