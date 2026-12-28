"""Which branches a person may use, and the branch a request works in (docs/INSTANCES_AND_BRANCHES.md §3).

The browser sends the chosen branch with each request (``X-Branch``: an id, or ``all``). ``enter`` compares it with the
person's branches at every request and keeps the answer on the session; everything else asks here:

* ``current_id``: the one branch in which something is saved; ``new_work_id``: the same, refused while it is paused.
* ``seen``: the branches whose lists and figures are shown (one, or all of the person's with "All branches").
* ``own``: every branch of the person, for opening one record by its address.
"""
from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import ColumnElement, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.locking import lock_row
from app.core.exceptions import ConflictError, PermissionDeniedError
from app.modules.branches.models import Branch, EmployeeBranch
from app.modules.branches.stamp import ALL, CLOSED_HERE, HERE, chosen, only_branch

HEADER = "X-Branch"
EVERY = "all"
MANAGE = "branch:manage"
WORK_EVERYWHERE = "branch:all"          # work and see in every branch
SEE_TOGETHER = "report:all_branches"    # the figures of all branches together
SEEN, OWN = "branches", "own_branches"  # session.info: ids, see above
PREPARED, OPEN, PAUSED, CLOSED = "prepared", "open", "paused", "closed"


def status(b: Branch) -> str:
    if b.is_active:
        return OPEN
    return CLOSED if b.closed_on else PAUSED if b.opened_on else PREPARED


async def branches_of(session: AsyncSession, user) -> tuple[list[Branch], int | None]:
    """The branches ``user`` may use, and the one to start with. While one is in use, everybody works there."""
    rows = [b for b in (await session.execute(select(Branch).where(Branch.is_deleted.is_(False))
                                              .order_by(Branch.sort_order, Branch.number_code))).scalars() if status(b) != PREPARED]
    default, in_use = None, {b.id for b in rows if status(b) != CLOSED}
    if len(rows) > 1:
        if user.employee_id is not None:
            from app.modules.employees.models import Employee       # employees import the branches

            default = await session.scalar(select(Employee.default_branch_id).where(Employee.id == user.employee_id))
        if not {"*", WORK_EVERYWHERE} & user.effective_permission_codes:
            mine = set((await session.execute(select(EmployeeBranch.branch_id).where(
                EmployeeBranch.employee_id == user.employee_id, EmployeeBranch.is_active.is_(True)))).scalars())
            rows = [b for b in rows if b.id in mine or in_use == {b.id}]
    ids = [b.id for b in rows]
    best = [*(i for i in ids if i == default), *(b.id for b in rows if status(b) == OPEN), *ids]
    return rows, next((i for i in best if i in in_use), best[0] if best else None)


def _refuse(message: str) -> PermissionDeniedError:
    return PermissionDeniedError(message, details={"branch": "not_allowed"})


async def enter(session: AsyncSession, user, wanted: str | None) -> None:
    """Check the branch of this request and keep it on the session."""
    rows, default = await branches_of(session, user)
    by_id = {b.id: b for b in rows}
    if not by_id:
        raise _refuse("No branch is assigned to your login. Ask the Admin to add one on your employee page.")
    session.info[OWN] = tuple(by_id)
    wanted = (wanted or "").strip().lower()
    if wanted == EVERY and len(by_id) > 1:
        if not {"*", SEE_TOGETHER} & user.effective_permission_codes:
            raise _refuse("You do not have permission to see all branches together. Choose one branch.")
        session.info[HERE], session.info[SEEN] = None, tuple(by_id)
        return
    here = int(wanted) if wanted.isascii() and wanted.isdigit() else default if wanted in ("", EVERY) else None
    if here not in by_id:
        raise _refuse("This branch is not assigned to you. Choose another branch.")
    session.info[HERE], session.info[SEEN] = here, (here,)
    session.info[CLOSED_HERE] = by_id[here].name if status(by_id[here]) == CLOSED else ""


async def current_id(session: AsyncSession) -> int:
    """The branch in which this request saves."""
    return chosen(session.info) if HERE in session.info else only_branch((await session.execute(ALL)).scalars().all())


async def new_work_id(session: AsyncSession) -> int:
    """The same, for a new bill, order, purchase or chit: a paused branch only finishes what has begun."""
    branch_id = await current_id(session)
    b = await session.get(Branch, branch_id)
    if status(b) != OPEN:
        raise ConflictError(f"{b.name} is paused: no new bills, orders, purchases or chits. Work that has begun can be finished. "
                            "Nothing was saved.")
    return branch_id


async def seen(session: AsyncSession) -> tuple[int, ...]:
    """The branches whose records this request shows. Without a person (a job, a test): every branch."""
    if SEEN not in session.info:
        return tuple((await session.execute(select(Branch.id).order_by(Branch.id))).scalars())
    return session.info[SEEN]


async def whole(session: AsyncSession) -> bool:
    """Whether the figures shown are of every branch of the shop, so also what belongs to no single branch."""
    return {*(await session.execute(select(Branch.id).where(
        Branch.opened_on.is_not(None), Branch.is_deleted.is_(False)))).scalars()} <= {*await seen(session)}


async def own(session: AsyncSession) -> tuple[int, ...]:
    """Every branch of the person."""
    return session.info[OWN] if OWN in session.info else await seen(session)


async def shown(session: AsyncSession, column) -> ColumnElement[bool]:
    """The condition every list, search, export and figure has: only the branches this request shows."""
    return column.in_(await seen(session))


async def known(session: AsyncSession, row):
    """``row``, or None when it is of a branch that is not the person's: then it is answered as if it did not exist."""
    return row if row is not None and row.branch_id in await own(session) else None


async def elsewhere(session: AsyncSession, branch_id: int) -> str | None:
    """The name of the branch when it is not the one this request works in."""
    return None if branch_id == await current_id(session) else (await session.get(Branch, branch_id)).name


@contextmanager
def showing(session: AsyncSession, branch_id: int) -> Iterator[None]:
    """The figures of one named branch, whatever the person has chosen."""
    before = session.info.get(SEEN)
    session.info[SEEN] = (branch_id,)
    try:
        yield
    finally:
        if before is None:
            del session.info[SEEN]
        else:
            session.info[SEEN] = before


async def names(session: AsyncSession) -> dict[int, str]:
    """{branch: name} for a ledger shared by all branches; empty while there is one branch, when it says nothing."""
    rows = (await session.execute(select(Branch.id, Branch.name).where(
        Branch.opened_on.is_not(None), Branch.is_deleted.is_(False)))).tuples().all()
    return dict(rows) if len(rows) > 1 else {}


async def scope(session: AsyncSession) -> str:
    """Whose figures a report shows, for its title; empty while there is one branch."""
    if not (places := await names(session)):
        return ""
    if await whole(session):
        return "All branches"
    return ", ".join(places[i] for i in await seen(session) if i in places)


async def number_code(session: AsyncSession, branch_id: int) -> str:
    return await session.scalar(select(Branch.number_code).where(Branch.id == branch_id))


async def lock_all(session: AsyncSession) -> None:
    """For what applies to the whole instance (settings, the branches themselves): the lock of every branch, lowest id first."""
    for branch_id in (await session.execute(select(Branch.id).order_by(Branch.id))).scalars().all():
        await lock_row(session, Branch, branch_id, "code")
