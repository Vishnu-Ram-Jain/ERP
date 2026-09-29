"""Customer unique-ID generation: MCUST000001 (branch code + CUST + 6-digit seq)."""
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.modules.customers.models import Customer


async def next_customer_sequence(session: AsyncSession) -> int:
    current_max = (
        await session.execute(select(func.max(Customer.cust_seq)))
    ).scalar_one_or_none()
    return (current_max or 0) + 1


def build_customer_code(seq: int, branch_code: str | None = None) -> str:
    branch_code = branch_code or settings.default_branch_code
    return f"{branch_code}CUST{seq:06d}"
