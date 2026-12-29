"""Settings → Branches: add, change, open, pause and close a branch (docs/INSTANCES_AND_BRANCHES.md §3).

prepared → open → paused → open … → closed. A prepared branch exists only in Settings, so its employees can be assigned
before the first day. While one branch is in use, nobody is asked for a branch and every login works there; a second one can
therefore open only when each login says where it may work.
"""
from collections import defaultdict

from sqlalchemy import exists, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.service import record_audit
from app.common.dates import business_today
from app.common.gst_states import STATES
from app.common.references import raise_field_errors
from app.core.database import Base
from app.core.exceptions import ConflictError, NotFoundError, PermissionDeniedError
from app.modules.branches import service
from app.modules.branches.models import Branch, EmployeeBranch
from app.modules.branches.schemas import BranchDetail, BranchEmployee, BranchIn, BranchList, LoginWithoutBranch
from app.modules.cash_book import balance as cash
from app.modules.cash_book.models import COMPLETED as CASH_COMPLETED
from app.modules.cash_book.models import CashTransfer
from app.modules.employees.models import Employee
from app.modules.gst import service as gst
from app.modules.inventory.models import Product, TagNumberCounter
from app.modules.metal_stock import service as metal_stock
from app.modules.metal_stock.models import ShopMetalStock
from app.modules.orders.models import OPEN_STATUSES, ProductOrder
from app.modules.print_settings import service as print_settings
from app.modules.reports import stock as stock_report
from app.modules.transfers.models import DRAFT, ON_THE_WAY, REQUESTED, StockTransfer
from app.rbac.models import User

FIELDS = ("name", "address_line1", "address_line2", "city", "state_code", "pincode", "phone", "email", "transit_alert_days")
TAGS_WARNING = 90                                    # per cent of the instance's Tag Numbers used
WORDS = {service.OPEN: "open", service.PAUSED: "paused", service.CLOSED: "closed"}


async def _get(session: AsyncSession, branch_id: int) -> Branch:
    row = await session.get(Branch, branch_id, populate_existing=True)
    if row is None or row.is_deleted:
        raise NotFoundError("Branch not found")
    return row


async def _all(session: AsyncSession) -> list[Branch]:
    return list((await session.execute(select(Branch).where(Branch.is_deleted.is_(False)).order_by(
        Branch.sort_order, Branch.number_code).execution_options(populate_existing=True))).scalars())


async def logins_without_branch(session: AsyncSession) -> list[LoginWithoutBranch]:
    """The active logins that could work nowhere once there are two branches."""
    users = (await session.execute(select(User).where(User.is_active.is_(True), User.is_deleted.is_(False))
                                   .order_by(User.username))).unique().scalars().all()
    linked = set((await session.execute(select(EmployeeBranch.employee_id).where(EmployeeBranch.is_active.is_(True)))).scalars())
    return [LoginWithoutBranch(username=u.username, full_name=u.full_name or "",
                               reason="Not linked to an employee" if u.employee_id is None else "The employee has no branch")
            for u in users if u.employee_id not in linked and not {"*", service.WORK_EVERYWHERE} & u.effective_permission_codes]


async def overview(session: AsyncSession) -> BranchList:
    people = defaultdict(list)
    for branch_id, emp_id, name, default in (await session.execute(
            select(EmployeeBranch.branch_id, Employee.id, Employee.name, Employee.default_branch_id)
            .join(Employee, Employee.id == EmployeeBranch.employee_id)
            .where(EmployeeBranch.is_active.is_(True), Employee.is_deleted.is_(False), Employee.is_active.is_(True))
            .order_by(Employee.name))).all():
        people[branch_id].append(BranchEmployee(id=emp_id, name=name, is_default=default == branch_id))
    first, last, following = (await session.execute(select(
        TagNumberCounter.first_value, TagNumberCounter.last_value, TagNumberCounter.next_value))).one()
    used, all_tags = following - first, last - first + 1
    return BranchList(
        items=[BranchDetail(**{f: getattr(b, f) for f in FIELDS}, id=b.id, code=b.code, number_code=b.number_code, state=b.state,
                            opened_on=b.opened_on, closed_on=b.closed_on, status=service.status(b), employees=people[b.id],
                            invoice_paper=await print_settings.paper(session, b.id))
               for b in await _all(session)],
        logins_without_branch=await logins_without_branch(session), tags_left=all_tags - used,
        tags_warning=used * 100 >= all_tags * TAGS_WARNING)


async def _check(session: AsyncSession, body: BranchIn, own: int | None) -> None:
    errors = {}
    if (await session.execute(select(exists().where(func.lower(Branch.name) == body.name.lower(), Branch.id != (own or 0))))).scalar():
        errors["name"] = "Another branch already has this name."
    if body.state_code not in STATES:
        errors["state_code"] = "Choose the State."
    else:
        reg = await gst.registration_on(session, business_today())
        if reg is not None and reg.state_code != body.state_code:
            errors["state_code"] = (f"The GST registration is of {STATES[reg.state_code]}. A branch in another State needs a "
                                    "registration of its own.")
    raise_field_errors(errors)


async def _values(session: AsyncSession, b: Branch) -> dict:
    return {f: getattr(b, f) for f in FIELDS} | {"invoice_paper": await print_settings.paper(session, b.id)}


async def create(session: AsyncSession, body: BranchIn, actor: int) -> int:
    await service.lock_all(session)
    await _check(session, body, None)
    codes = (await session.execute(select(Branch.number_code))).scalars().all()           # a removed branch keeps its own
    number = max(int(c) for c in codes) + 1
    if number > 99:
        raise ConflictError("An instance can have 99 branches at most.")
    b = Branch(**body.model_dump(exclude={"invoice_paper"}), state=STATES[body.state_code], code=f"{number:02d}", number_code=f"{number:02d}",
               sort_order=number, is_active=False)
    session.add(b)
    await session.flush()
    await print_settings.set_paper(session, b.id, body.invoice_paper, actor)
    await metal_stock.stock(session, b.id)                                                # its metal is counted from now on
    await record_audit(session, actor_user_id=actor, action="create", entity_type="branch", entity_id=b.id,
                       after=await _values(session, b))
    await session.commit()
    return b.id


async def update(session: AsyncSession, branch_id: int, body: BranchIn, actor: int) -> None:
    """New papers print the new address; saved bills and invoices keep the one of their day."""
    await service.lock_all(session)
    b = await _get(session, branch_id)
    await _check(session, body, b.id)
    before = await _values(session, b)
    for f, v in body.model_dump(exclude={"invoice_paper"}).items():
        setattr(b, f, v)
    b.state = STATES[body.state_code]
    await print_settings.set_paper(session, b.id, body.invoice_paper, actor)
    await session.flush()
    after = await _values(session, b)
    if before != after:
        await record_audit(session, actor_user_id=actor, action="update", entity_type="branch", entity_id=b.id,
                           before=before, after=after)
    await session.commit()


async def blockers(session: AsyncSession, b: Branch) -> list[str]:
    """What is still in a branch, so that it cannot be closed."""
    out = []
    pieces = (await session.execute(select(func.count()).select_from(Product).where(
        Product.branch_id == b.id, Product.is_deleted.is_(False), Product.status == stock_report.STATUS_IN_STOCK))).scalar()
    if pieces:
        out.append(f"{pieces} piece(s) in stock")
    with service.showing(session, b.id):
        for c in await stock_report.components(session):
            if c.count or c.gross_wt or c.pure_wt:
                out.append(f"{c.label}: " + ", ".join(x for x in (f"{c.count}" if c.count else "", f"{c.gross_wt or c.pure_wt} g"
                                                                 if c.gross_wt or c.pure_wt else "") if x))
    orders = (await session.execute(select(func.count()).select_from(ProductOrder).where(
        ProductOrder.status.in_(OPEN_STATUSES), (ProductOrder.branch_id == b.id) | (ProductOrder.item_branch_id == b.id)))).scalar()
    if orders:
        out.append(f"{orders} open order(s) or repair(s)")
    transfers = (await session.execute(select(func.count()).select_from(StockTransfer).where(
        StockTransfer.status.in_((REQUESTED, DRAFT, *ON_THE_WAY)),
        (StockTransfer.from_branch_id == b.id) | (StockTransfer.to_branch_id == b.id)))).scalar()
    if transfers:
        out.append(f"{transfers} open stock transfer(s)")
    money_sent = (await session.execute(select(func.count()).select_from(CashTransfer).where(
        CashTransfer.status != CASH_COMPLETED, (CashTransfer.from_branch_id == b.id) | (CashTransfer.to_branch_id == b.id)))).scalar()
    if money_sent:
        out.append(f"{money_sent} cash transfer(s) on the way")
    drawer = await cash.drawer(session, b.id, business_today())
    if drawer is not None and (left := drawer.at_end_of(business_today())):
        out.append(f"₹{left:,.2f} in the Cash Book")
    return out


async def set_status(session: AsyncSession, branch_id: int, wanted: str, user: User) -> None:
    await service.lock_all(session)
    b, every = await _get(session, branch_id), await _all(session)
    now = service.status(b)
    if now == wanted:
        raise ConflictError(f"{b.name} is already {WORDS[wanted]}.")
    others = [x for x in every if x.id != b.id and service.status(x) == service.OPEN]
    if wanted == service.OPEN:
        in_use = [x for x in every if x.id != b.id and service.status(x) in (service.OPEN, service.PAUSED)]
        if in_use and (missing := await logins_without_branch(session)):
            raise ConflictError("Before a second branch opens, every login needs a branch: link it to an employee, or give it the "
                                "permission to work in every branch. Missing: " + ", ".join(x.username for x in missing) + ".")
        b.is_active, b.closed_on, b.opened_on = True, None, b.opened_on or business_today()
    elif not others:
        raise ConflictError(f"{b.name} is the only open branch, so it cannot be {WORDS[wanted]}.")
    elif now == service.PREPARED:
        raise ConflictError(f"{b.name} was never open. Remove it instead.")
    elif wanted == service.PAUSED:
        if now == service.CLOSED:
            raise ConflictError(f"{b.name} is closed. Open it first.")
        b.is_active, b.opened_on = False, b.opened_on or b.created_at.date()
    else:
        if not user.is_superuser:
            raise PermissionDeniedError("Only the Admin can close a branch.")
        if left := await blockers(session, b):
            raise ConflictError(f"{b.name} cannot be closed yet. Still there: " + "; ".join(left) + ".", details={"blockers": left})
        b.is_active, b.closed_on, b.opened_on = False, business_today(), b.opened_on or b.created_at.date()
    await record_audit(session, actor_user_id=user.id, action=wanted, entity_type="branch", entity_id=b.id,
                       before={"status": now}, after={"status": wanted})
    await session.commit()


async def _used(session: AsyncSession, branch_id: int) -> bool:
    """Whether any record names the branch, in whatever table; its list of employees and its empty metal stock do not count."""
    for table in Base.metadata.sorted_tables:
        if table.name in (EmployeeBranch.__tablename__, ShopMetalStock.__tablename__):
            continue
        for c in table.columns:
            if any(k.column.table.name == Branch.__tablename__ for k in c.foreign_keys):
                if (await session.execute(select(exists().where(c == branch_id)))).scalar():
                    return True
    return False


async def remove(session: AsyncSession, branch_id: int, actor: int) -> None:
    """Only a branch that was never open and that no record names. It stays in the database, hidden, with its number."""
    await service.lock_all(session)
    b = await _get(session, branch_id)
    if service.status(b) != service.PREPARED or await _used(session, b.id):
        raise ConflictError(f"{b.name} was already used, so it cannot be removed. Close it instead.")
    for row in (await session.execute(select(EmployeeBranch).where(EmployeeBranch.branch_id == b.id))).scalars():
        row.is_active, row.updated_by = False, actor
    before = await _values(session, b)
    b.is_deleted, b.name = True, f"{b.name[:80]} (removed {b.number_code})"
    await record_audit(session, actor_user_id=actor, action="delete", entity_type="branch", entity_id=b.id, before=before)
    await session.commit()
