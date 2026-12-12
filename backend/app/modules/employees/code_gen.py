"""Employee code generation: M{MM}{YY}emp{NNN}.

The sequence is a global running number, unique across all employees. Example:
DOJ 13/09/2026, 1st ever employee -> ``M0926emp001``.
"""
import datetime as dt

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.modules.employees.models import Employee


async def next_employee_sequence(session: AsyncSession) -> int:
    current_max = (
        await session.execute(select(func.max(Employee.emp_seq)))
    ).scalar_one_or_none()
    return (current_max or 0) + 1


def build_employee_code(doj: dt.date, seq: int, branch_code: str | None = None) -> str:
    branch_code = branch_code or settings.default_branch_code
    return f"{branch_code}{doj.strftime('%m%y')}emp{seq:03d}"
