"""Dealer Unique ID generation: MDLR000001 (branch code + DLR + 6-digit seq).

Short Code is entered manually by the Admin (>3 chars); this is the system Unique ID.
"""
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.modules.dealers.models import Dealer


async def next_dealer_sequence(session: AsyncSession) -> int:
    current_max = (
        await session.execute(select(func.max(Dealer.dealer_seq)))
    ).scalar_one_or_none()
    return (current_max or 0) + 1


def build_dealer_unique_id(seq: int, branch_code: str | None = None) -> str:
    branch_code = branch_code or settings.default_branch_code
    return f"{branch_code}DLR{seq:06d}"
