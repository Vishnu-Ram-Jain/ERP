"""The employee named on test sales bills (ERP-DEV-067: every new bill names the employee who
made the sale). Created once per test session by ``conftest._prepare_db``."""
import datetime as dt

from sqlalchemy import select

ID: int | None = None
NAME = "Test Sales Employee"


async def ensure() -> int:
    global ID
    from app.core.database import AsyncSessionLocal
    from app.modules.branches.models import Branch, EmployeeBranch
    from app.modules.employees.models import Employee
    async with AsyncSessionLocal() as s:
        branch = (await s.execute(select(Branch.id).order_by(Branch.id))).scalars().first()
        e = Employee(code="TSE-0001", name=NAME, contact_number="9000000999", branch_id=branch,
                     default_branch_id=branch, is_active=True, doj=dt.date(2026, 1, 1), address1="Test address")
        s.add(e)
        await s.flush()
        s.add(EmployeeBranch(employee_id=e.id, branch_id=branch, created_by=1, updated_by=1))
        await s.commit()
        ID = e.id
    return ID
