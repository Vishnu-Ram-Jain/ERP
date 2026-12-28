"""The branch a request works in."""
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.exceptions import ValidationError
from app.modules.branches.models import Branch


async def current_id(session: AsyncSession) -> int:
    bid = (await session.execute(select(Branch.id).order_by(Branch.code != settings.default_branch_code, Branch.id).limit(1))
           ).scalar_one_or_none()
    if bid is None:
        raise ValidationError("No branch configured")
    return bid
