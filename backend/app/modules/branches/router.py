"""Branch endpoints (read-only for now; used by the branch dropdown)."""
from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import get_current_user
from app.core.database import get_session
from app.modules.branches.models import Branch
from app.modules.branches.schemas import BranchOut

router = APIRouter(prefix="/branches", tags=["branches"])


@router.get("", response_model=list[BranchOut])
async def list_branches(
    session: AsyncSession = Depends(get_session),
    _=Depends(get_current_user),
):
    rows = (
        await session.execute(
            select(Branch)
            .where(Branch.is_deleted.is_(False), Branch.is_active.is_(True))
            .order_by(Branch.sort_order, Branch.name)
        )
    ).scalars().all()
    return rows
