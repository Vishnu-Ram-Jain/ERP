"""A second branch for the tests that need one. It is the same row every time and is put away again after each test, so all
other tests see an instance with one branch."""
import datetime as dt
import uuid
from contextlib import asynccontextmanager
from types import SimpleNamespace

import pytest_asyncio
from sqlalchemy import select, update

from app.core.database import AsyncSessionLocal
from app.modules.branches.models import Branch, EmployeeBranch
from app.modules.employees.models import Employee
from app.modules.metal_stock import service as metal_stock
from tests import _employee

PASSWORD = "Passw0rd123"


async def db(work, branch: int | None = None):
    """``await work(session)`` in one saved step, working in ``branch``."""
    async with AsyncSessionLocal() as s:
        if branch is not None:
            s.info["branch_id"], s.info["branches"] = branch, (branch,)
        out = await work(s)
        await s.commit()
        return out


async def first_id() -> int:
    return await db(lambda s: s.scalar(select(Branch.id).where(Branch.number_code == "01")))


def at(headers: dict, branch: int | str) -> dict:
    return {**headers, "X-Branch": str(branch)}


async def login(client, h: dict, perms: list[str], *works_in: int, linked: bool = True) -> SimpleNamespace:
    """A login of the Employee role with exactly ``perms``, of a new employee who works in the given branches."""
    name = f"b{uuid.uuid4().hex[:8]}"
    emp = None
    if linked:
        async def add(s):
            e = Employee(code=f"T-{name}", name=name, contact_number="9000000001", branch_id=works_in[0],
                         default_branch_id=works_in[0], is_active=True, doj=dt.date(2026, 1, 1), address1="Test")
            s.add(e)
            await s.flush()
            s.add_all(EmployeeBranch(employee_id=e.id, branch_id=b, created_by=1, updated_by=1) for b in works_in)
            return e.id
        emp = await db(add)
    role = next(r for r in (await client.get("/api/rbac/roles", headers=h)).json() if r["name"] == "Employee")
    r = await client.post("/api/rbac/users", headers=h, json={
        "username": name, "password": PASSWORD, "full_name": name, "role_id": role["id"], "permission_codes": perms, "employee_id": emp})
    assert r.status_code == 201, r.text
    token = (await client.post("/api/auth/login", data={"username": name, "password": PASSWORD})).json()["access_token"]
    return SimpleNamespace(h={"Authorization": f"Bearer {token}"}, employee_id=emp, user_id=r.json()["id"], username=name)


async def _state(branch_id: int, **values) -> None:
    await db(lambda s: s.execute(update(Branch).where(Branch.id == branch_id).values(**values)))


@asynccontextmanager
async def _with_one_more(number: str, name: str):
    one = await first_id()

    async def make(s):
        b = await s.scalar(select(Branch).where(Branch.number_code == number))
        if b is None:
            b = Branch(code=number, name=name, number_code=number, sort_order=int(number))
            s.add(b)
            await s.flush()
            await metal_stock.stock(s, b.id)
            s.add(EmployeeBranch(employee_id=_employee.ID, branch_id=b.id, created_by=1, updated_by=1))      # sells in both
        return b.id
    second = await db(make, one)
    live = dict(is_deleted=False, is_active=True, closed_on=None, opened_on=dt.date(2026, 4, 1), name=name, address_line1="",
                address_line2="", city="", pincode="", phone="", state="", state_code="")
    await _state(second, **live)
    try:
        yield SimpleNamespace(one=one, two=second)
    finally:
        await _state(second, **{**live, "is_deleted": True, "is_active": False})
        await _state(one, is_active=True, closed_on=None)


@pytest_asyncio.fixture
async def two():
    """``two.one`` and ``two.two``: the ids of two open branches."""
    async with _with_one_more("02", "Second") as x:
        yield x


@pytest_asyncio.fixture
async def two_clean():
    """The same with a branch in which no other test left goods, orders or money: only such a one can be closed."""
    async with _with_one_more("90", "Clean") as x:
        yield x
