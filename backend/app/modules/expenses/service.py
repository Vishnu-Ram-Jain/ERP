"""Expenses (owner 2026-12-18). An expense is an operating cost of the shop (rent, salaries,
electricity, ...): positive and fully paid when it is entered, the payments of its current
version adding up exactly to its amount. Purchases, Dealer Transactions (dealer settlements) and
customer refunds have their own screens and are never entered here. An edit (``expense:edit``)
and a cancellation (``expense:cancel``) need a reason and the version being changed; the row is
never deleted, and every change is in the audit log (the expense's history)."""
import datetime as dt
from decimal import Decimal

from sqlalchemy import and_, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.models import AuditLog
from app.audit.service import record_audit
from app.common.dates import business_today
from app.common.list_query import SortParams, ilike, name_of, order_for, user_name_of
from app.common.locking import lock_row
from app.common.money import money
from app.core.exceptions import ConflictError, NotFoundError, ValidationError
from app.core.uploads import has_file
from app.modules.branches import service as branches
from app.modules.branches.models import Branch
from app.modules.expenses.models import (
    ACTIVE, CANCELLED, Expense, ExpenseCategory, ExpensePayment, ExpenseSubcategory,
)
from app.modules.expenses.schemas import (
    CategoryIn, ExpenseCancel, ExpenseDetail, ExpenseIn, ExpenseList, ExpenseOut, ExpenseTotals, ExpenseUpdate,
    HistoryEntry, ModeTotal, PaymentOut, Ref, SubcategoryIn,
)
from app.modules.instance import numbers
from app.modules.itc import bills
from app.modules.itc.models import EXPENSE as GST_BILL
from app.modules.sales.service import (
    MONEY_MODES, IdempotencyConflictError, check_key, request_hash, user_names,
)

ENTITY = "expense"
_ZERO = Decimal("0")


# ================================================================= configuration
async def _category(session: AsyncSession, cid: int) -> ExpenseCategory:
    row = (await session.execute(select(ExpenseCategory).where(
        ExpenseCategory.id == cid, ExpenseCategory.is_deleted.is_(False)))).scalar_one_or_none()
    if row is None:
        raise NotFoundError("Expense category not found")
    return row


async def _subcategory(session: AsyncSession, sid: int) -> ExpenseSubcategory:
    row = (await session.execute(select(ExpenseSubcategory).where(
        ExpenseSubcategory.id == sid, ExpenseSubcategory.is_deleted.is_(False)))).scalar_one_or_none()
    if row is None:
        raise NotFoundError("Expense subcategory not found")
    return row


async def list_categories(session: AsyncSession) -> list[ExpenseCategory]:
    return list((await session.execute(select(ExpenseCategory).where(ExpenseCategory.is_deleted.is_(False))
                                       .order_by(ExpenseCategory.name))).scalars())


async def list_subcategories(session: AsyncSession) -> list[ExpenseSubcategory]:
    return list((await session.execute(
        select(ExpenseSubcategory).join(ExpenseCategory, ExpenseSubcategory.category_id == ExpenseCategory.id)
        .where(ExpenseSubcategory.is_deleted.is_(False))
        .order_by(ExpenseCategory.name, ExpenseSubcategory.name))).unique().scalars())


async def _name_taken(session: AsyncSession, model, name: str, exclude_id: int | None, **scope) -> bool:
    stmt = select(model.id).where(func.lower(model.name) == name.lower(), model.is_deleted.is_(False))
    for col, val in scope.items():
        stmt = stmt.where(getattr(model, col) == val)
    if exclude_id is not None:
        stmt = stmt.where(model.id != exclude_id)
    return (await session.execute(stmt.limit(1))).first() is not None


async def save_category(session: AsyncSession, body: CategoryIn, actor: int, cid: int | None = None) -> ExpenseCategory:
    if await _name_taken(session, ExpenseCategory, body.name, cid):
        raise ValidationError(f"An expense category named {body.name!r} already exists.", details={"field": "name"})
    row = await _category(session, cid) if cid else ExpenseCategory(created_by=actor)
    before = None if cid is None else {"name": row.name, "description": row.description, "is_active": row.is_active}
    row.name, row.description, row.is_active, row.updated_by = body.name, body.description, body.is_active, actor
    session.add(row)
    await session.flush()
    await record_audit(session, actor_user_id=actor, action="expense_category.create" if cid is None else
                       "expense_category.update", entity_type="expense_category", entity_id=row.id,
                       before=before, after=body.model_dump())
    await session.commit()
    await session.refresh(row)
    return row


async def save_subcategory(session: AsyncSession, body: SubcategoryIn, actor: int,
                           sid: int | None = None) -> ExpenseSubcategory:
    await _category(session, body.category_id)
    if await _name_taken(session, ExpenseSubcategory, body.name, sid, category_id=body.category_id):
        raise ValidationError(f"This category already has a subcategory named {body.name!r}.",
                              details={"field": "name"})
    row = await _subcategory(session, sid) if sid else ExpenseSubcategory(created_by=actor)
    if sid is not None and row.category_id != body.category_id:
        used = (await session.execute(select(Expense.id).where(Expense.subcategory_id == sid).limit(1))).first()
        if used:
            raise ValidationError("This subcategory is used by expenses, so it cannot move to another category. "
                                  "Deactivate it and add a new one instead.", details={"field": "category_id"})
    before = None if sid is None else {"category_id": row.category_id, "name": row.name,
                                       "description": row.description, "is_active": row.is_active}
    row.category_id, row.name, row.description = body.category_id, body.name, body.description
    row.is_active, row.updated_by = body.is_active, actor
    session.add(row)
    await session.flush()
    await record_audit(session, actor_user_id=actor, action="expense_subcategory.create" if sid is None else
                       "expense_subcategory.update", entity_type="expense_subcategory", entity_id=row.id,
                       before=before, after=body.model_dump())
    await session.commit()
    return await _subcategory(session, row.id)


# ================================================================= rules
async def _check(session: AsyncSession, body: ExpenseIn, current: Expense | None) -> None:
    """Every refusal at once, by field; nothing is saved."""
    errors: dict[str, str] = {}
    if body.amount <= 0:
        errors["amount"] = "The amount must be greater than 0."
    if body.expense_date > business_today():
        errors["expense_date"] = "The expense date cannot be in the future."
    cat = (await session.execute(select(ExpenseCategory).where(
        ExpenseCategory.id == body.category_id, ExpenseCategory.is_deleted.is_(False)))).scalar_one_or_none()
    kept_cat = current is not None and current.category_id == body.category_id
    if cat is None:
        errors["category_id"] = "Choose an expense category."
    elif not cat.is_active and not kept_cat:
        errors["category_id"] = f"The category {cat.name!r} is inactive."
    if body.subcategory_id is None:
        errors["subcategory_id"] = "Choose a subcategory."         # mandatory (owner 2026-12-20)
    else:
        sub = (await session.execute(select(ExpenseSubcategory).where(
            ExpenseSubcategory.id == body.subcategory_id, ExpenseSubcategory.is_deleted.is_(False)))
        ).unique().scalar_one_or_none()
        kept_sub = current is not None and current.subcategory_id == body.subcategory_id
        if sub is None:
            errors["subcategory_id"] = "Subcategory not found."
        elif sub.category_id != body.category_id:
            errors["subcategory_id"] = f"The subcategory {sub.name!r} does not belong to the chosen category."
        elif not sub.is_active and not kept_sub:
            errors["subcategory_id"] = f"The subcategory {sub.name!r} is inactive."
    modes = [p.mode for p in body.payments]
    bad = [m for m in modes if m not in MONEY_MODES]
    if bad:
        errors["payments"] = f"Unknown payment mode {bad[0]!r}. Use one of: {', '.join(MONEY_MODES)}."
    elif len(set(modes)) != len(modes):
        errors["payments"] = "Enter each payment mode once."
    elif any(p.amount <= 0 for p in body.payments):
        errors["payments"] = "Each payment must be greater than 0."
    else:
        paid = money(sum((p.amount for p in body.payments), _ZERO))
        if paid != body.amount:
            errors["payments"] = (f"The payments add up to {paid:,.2f} but the amount is {body.amount:,.2f}. "
                                  "An expense is fully paid when it is entered.")
    if errors:
        raise ValidationError(next(iter(errors.values())), details={"fields": errors})


def _snapshot(e: Expense, payments: list[ExpensePayment]) -> dict:
    return {
        "expense_date": e.expense_date.isoformat(), "category_id": e.category_id,
        "subcategory_id": e.subcategory_id, "amount": str(money(e.amount)), "paid_to": e.paid_to,
        "description": e.description, "bill_no": e.bill_no,
        "payments": [{"mode": p.mode, "amount": str(money(p.amount)), "reference": p.reference} for p in payments],
    }


def _apply(e: Expense, body: ExpenseIn) -> None:
    e.expense_date, e.category_id, e.subcategory_id = body.expense_date, body.category_id, body.subcategory_id
    e.amount, e.paid_to, e.description, e.bill_no = body.amount, body.paid_to, body.description, body.bill_no


def _payments(e: Expense, body: ExpenseIn) -> list[ExpensePayment]:
    return [ExpensePayment(expense_id=e.id, version=e.version, mode=p.mode, amount=p.amount, reference=p.reference)
            for p in body.payments]


async def _current_payments(session: AsyncSession, e: Expense) -> list[ExpensePayment]:
    return list((await session.execute(select(ExpensePayment).where(
        ExpensePayment.expense_id == e.id, ExpensePayment.version == e.version).order_by(ExpensePayment.id))
    ).scalars())


# ================================================================= writes
async def _replay(session: AsyncSession, key: str, req_hash: str, actor: int) -> int | None:
    row = (await session.execute(select(Expense.id, Expense.created_by, Expense.request_hash)
                                 .where(Expense.idempotency_key == key))).first()
    if row is None:
        return None
    if row.created_by != actor or row.request_hash != req_hash:
        raise IdempotencyConflictError(
            "This request key was already used for a different expense. Nothing was saved by this request.",
            details={"saved": False})
    return row.id


async def create(session: AsyncSession, body: ExpenseIn, actor: int, key: str | None) -> tuple[int, bool]:
    key = check_key(key)
    req_hash = request_hash(body)
    done = await _replay(session, key, req_hash, actor)
    if done is not None:
        return done, True
    try:
        await _check(session, body, None)
        await lock_row(session, Branch, await branches.current_id(session), "code")        # one numbering writer at a time
        done = await _replay(session, key, req_hash, actor)  # re-checked under the lock
        if done is not None:
            await session.rollback()
            return done, True
        e = await _add(session, body, actor, key, req_hash)
        await session.commit()
        return e.id, False
    except IntegrityError:
        await session.rollback()      # a concurrent request with the same key committed first
        done = await _replay(session, key, req_hash, actor)
        if done is not None:
            return done, True
        raise


async def _add(session: AsyncSession, body: ExpenseIn, actor: int, key: str, req_hash: str) -> Expense:
    """The checked expense, in the save of the caller, who holds the branch's lock."""
    bid = await branches.current_id(session)
    e = Expense(expense_no=await numbers.issue(session, numbers.EXPENSE, body.expense_date, bid), branch_id=bid, status=ACTIVE, version=1,
                idempotency_key=key, request_hash=req_hash, created_by=actor, updated_by=actor)
    _apply(e, body)
    session.add(e)
    await session.flush()
    pays = _payments(e, body)
    session.add_all(pays)
    await record_audit(session, actor_user_id=actor, action="expense.create", entity_type=ENTITY,
                       entity_id=e.id, after={"expense_no": e.expense_no, **_snapshot(e, pays)})
    if body.gst_bill is not None:
        await bills.save(session, GST_BILL, e.id, e.expense_no, e.expense_date, body.gst_bill, actor, total=e.amount,
                         paid_on=e.expense_date)
    return e


async def add(session: AsyncSession, body: ExpenseIn, actor: int, *, key: str, req_hash: str) -> Expense:
    """An expense that is part of another save, which commits it: the compensation for a lost repair item (``transfers.loss``)."""
    await _check(session, body, None)
    await lock_row(session, Branch, await branches.current_id(session), "code")
    return await _add(session, body, actor, key, req_hash)


async def _locked(session: AsyncSession, expense_id: int, version: int) -> Expense:
    await lock_row(session, Expense, expense_id)
    e = (await session.execute(select(Expense).where(Expense.id == expense_id)
                               .execution_options(populate_existing=True))).unique().scalar_one_or_none()
    if e is None:
        raise NotFoundError("Expense not found")
    if e.status != ACTIVE:
        raise ConflictError(f"{e.expense_no} is cancelled and cannot be changed.")
    if e.version != version:
        raise ConflictError(f"{e.expense_no} was changed by someone else (now version {e.version}). "
                            "Reload it and try again. Nothing was saved.")
    return e


async def update(session: AsyncSession, expense_id: int, body: ExpenseUpdate, actor: int) -> None:
    e = await _locked(session, expense_id, body.version)
    await _check(session, body, e)
    old_pays = await _current_payments(session, e)
    before = _snapshot(e, old_pays)
    probe = Expense(expense_date=body.expense_date, category_id=body.category_id, subcategory_id=body.subcategory_id,
                    amount=body.amount, paid_to=body.paid_to, description=body.description, bill_no=body.bill_no)
    after = _snapshot(probe, [ExpensePayment(mode=p.mode, amount=p.amount, reference=p.reference)
                              for p in body.payments])
    bill = await bills.of(session, GST_BILL, e.id)
    given = "gst_bill" in body.model_fields_set
    bill_changed = given and await bills.changed(session, bill, body.gst_bill)
    if after == before and not bill_changed:
        raise ValidationError("Nothing was changed.")
    if bill is not None and not given and body.amount != e.amount:
        raise ValidationError("This expense has a GST bill. Change its amounts together with the amount paid.",
                              details={"fields": {"amount": "The GST bill must add up to the amount paid."}})
    moved = body.expense_date != e.expense_date
    _apply(e, body)
    e.version += 1
    e.updated_by = actor
    session.add_all(_payments(e, body))
    await record_audit(session, actor_user_id=actor, action="expense.update", entity_type=ENTITY, entity_id=e.id,
                       before={**before, "version": body.version},
                       after={**after, "version": e.version, "reason": body.reason})
    await session.flush()
    if bill_changed and body.gst_bill is None:
        await bills.cancel(session, bill, e.expense_no, e.expense_date, actor, body.reason)
    elif bill_changed:
        await bills.save(session, GST_BILL, e.id, e.expense_no, e.expense_date, body.gst_bill, actor, total=e.amount,
                         paid_on=e.expense_date, current=bill, reason=body.reason)
    elif bill is not None and moved:
        await bills.save(session, GST_BILL, e.id, e.expense_no, e.expense_date, bills.as_entered(bill), actor, total=e.amount,
                         paid_on=e.expense_date, current=bill, reason=body.reason)
    await session.commit()


async def cancel(session: AsyncSession, expense_id: int, body: ExpenseCancel, actor: int) -> None:
    e = await _locked(session, expense_id, body.version)
    e.status, e.cancel_reason, e.cancelled_by, e.updated_by = CANCELLED, body.reason, actor, actor
    e.cancelled_at = dt.datetime.now(dt.timezone.utc)
    await record_audit(session, actor_user_id=actor, action="expense.cancel", entity_type=ENTITY, entity_id=e.id,
                       before={"status": ACTIVE}, after={"status": CANCELLED, "reason": body.reason})
    await session.flush()
    if (bill := await bills.of(session, GST_BILL, e.id)) is not None:
        await bills.cancel(session, bill, e.expense_no, e.expense_date, actor, body.reason)
    from app.modules.transfers import loss                     # it pays for lost repair items with expenses
    await loss.expense_cancelled(session, e.id, body.reason, actor)
    await session.commit()


async def get(session: AsyncSession, expense_id: int) -> Expense:
    e = (await session.execute(select(Expense).where(Expense.id == expense_id))).unique().scalar_one_or_none()
    if e is None:
        raise NotFoundError("Expense not found")
    return e


async def set_attachment(session: AsyncSession, expense_id: int, key: str, actor: int, reason: str) -> None:
    """The receipt photo or PDF. Replacing one on an expense that already has one needs a reason
    (the earlier file is kept on disk; the audit log has both)."""
    await lock_row(session, Expense, expense_id)
    e = await get(session, expense_id)
    if e.status != ACTIVE:
        raise ConflictError(f"{e.expense_no} is cancelled and cannot be changed.")
    reason = (reason or "").strip()
    if e.attachment_path and len(reason) < 5:
        raise ValidationError("Enter the reason for replacing the receipt (at least 5 characters).",
                              details={"field": "reason"})
    before = {"attachment": bool(e.attachment_path)}
    e.attachment_path, e.updated_by = key, actor
    await record_audit(session, actor_user_id=actor, action="expense.attachment", entity_type=ENTITY,
                       entity_id=e.id, before=before, after={"attachment": True, "reason": reason})
    await session.commit()


# ================================================================= reads
def _filters(date_from: dt.date | None, date_to: dt.date | None, category_id: int | None,
             subcategory_id: int | None, status: str | None, search: str | None) -> list:
    where = []
    if date_from:
        where.append(Expense.expense_date >= date_from)
    if date_to:
        where.append(Expense.expense_date <= date_to)
    if category_id:
        where.append(Expense.category_id == category_id)
    if subcategory_id:
        where.append(Expense.subcategory_id == subcategory_id)
    if status in (ACTIVE, CANCELLED):
        where.append(Expense.status == status)
    if search and search.strip():
        where.append(or_(ilike(Expense.expense_no, search), ilike(Expense.paid_to, search),
                         ilike(Expense.description, search), ilike(Expense.bill_no, search)))
    return where


def _current_join():
    return and_(ExpensePayment.expense_id == Expense.id, ExpensePayment.version == Expense.version)


async def list_expenses(session: AsyncSession, *, date_from: dt.date | None = None, date_to: dt.date | None = None,
                        category_id: int | None = None, subcategory_id: int | None = None,
                        mode: str | None = None, status: str | None = None, search: str | None = None,
                        page: int = 1, page_size: int = 50, sort_dir: str = "desc",
                        sort_by: str | None = None) -> ExpenseList:
    if date_from and date_to and date_from > date_to:
        raise ValidationError("From date must be on or before To date.", details={"field": "date_from"})
    where = [await branches.shown(session, Expense.branch_id),
             *_filters(date_from, date_to, category_id, subcategory_id, status, search)]
    if mode:
        where.append(Expense.id.in_(select(ExpensePayment.expense_id).join(Expense, _current_join())
                                    .where(ExpensePayment.mode == mode)))
    total = (await session.execute(select(func.count(Expense.id)).where(*where))).scalar_one()
    if sort_by:
        first_mode = (select(func.min(ExpensePayment.mode)).join(Expense, _current_join()).correlate_except(ExpensePayment)
                      .where(ExpensePayment.expense_id == Expense.id).scalar_subquery())
        order = order_for(SortParams(sort_by=sort_by, sort_dir=sort_dir), {
            "created_at": Expense.created_at, "expense_date": Expense.expense_date, "expense_no": Expense.expense_no,
            "category": func.coalesce(name_of(ExpenseCategory, "name", Expense.category_id), "") + " / "
            + func.coalesce(name_of(ExpenseSubcategory, "name", Expense.subcategory_id), ""),
            "paid_to": Expense.paid_to, "description": Expense.description, "bill_no": Expense.bill_no,
            "modes": first_mode, "amount": Expense.amount, "status": Expense.status,
            "created_by_name": user_name_of(Expense.created_by)}, [Expense.expense_date.desc(), Expense.id.desc()], [Expense.id])
    else:
        order = (Expense.expense_date.desc(), Expense.id.desc()) if sort_dir == "desc" else \
            (Expense.expense_date.asc(), Expense.id.asc())
    rows = list((await session.execute(select(Expense).where(*where).order_by(*order)
                                       .limit(page_size).offset((page - 1) * page_size))).unique().scalars())
    ids = [r.id for r in rows]
    modes: dict[int, list[str]] = {}
    if ids:
        for eid, m in (await session.execute(select(ExpensePayment.expense_id, ExpensePayment.mode)
                                             .join(Expense, _current_join()).where(Expense.id.in_(ids))
                                             .order_by(ExpensePayment.id))).all():
            modes.setdefault(eid, []).append(m)
    names = await user_names(session, {r.created_by for r in rows})
    # Totals: active expenses only (a cancelled one is listed when asked for, never added up).
    active = [*where, Expense.status == ACTIVE]
    n, amount = (await session.execute(select(func.count(Expense.id), func.coalesce(func.sum(Expense.amount), 0))
                                       .where(*active))).one()
    by_mode = (await session.execute(select(ExpensePayment.mode, func.coalesce(func.sum(ExpensePayment.amount), 0))
                                     .join(Expense, _current_join()).where(*active)
                                     .group_by(ExpensePayment.mode))).all()
    got = dict(by_mode)
    order_modes = [*MONEY_MODES, *sorted(set(got) - set(MONEY_MODES))]
    return ExpenseList(
        items=[_out(r, modes.get(r.id, []), names) for r in rows], total=total, page=page, page_size=page_size,
        totals=ExpenseTotals(count=int(n), amount=money(amount),
                             by_mode=[ModeTotal(mode=m, amount=money(got[m])) for m in order_modes if m in got]))


def _out(e: Expense, modes: list[str], names: dict[int, str]) -> ExpenseOut:
    return ExpenseOut(
        id=e.id, expense_no=e.expense_no, expense_date=e.expense_date,
        category=Ref(id=e.category.id, name=e.category.name),
        subcategory=Ref(id=e.subcategory.id, name=e.subcategory.name) if e.subcategory else None,
        amount=money(e.amount), paid_to=e.paid_to, description=e.description, bill_no=e.bill_no,
        has_attachment=bool(e.attachment_path) and has_file(e.attachment_path), status=e.status, version=e.version,
        modes=", ".join(modes), created_by_name=names.get(e.created_by, ""), created_at=e.created_at)


async def detail(session: AsyncSession, expense_id: int) -> ExpenseDetail:
    e = await get(session, expense_id)
    pays = await _current_payments(session, e)
    logs = list((await session.execute(select(AuditLog).where(AuditLog.entity_type == ENTITY,
                                                              AuditLog.entity_id == e.id)
                                       .order_by(AuditLog.id))).scalars())
    names = await user_names(session, {e.created_by} | {log.actor_user_id for log in logs})
    base = _out(e, [p.mode for p in pays], names)
    return ExpenseDetail(
        **base.model_dump(), payments=[PaymentOut.model_validate(p) for p in pays],
        cancel_reason=e.cancel_reason, cancelled_at=e.cancelled_at,
        gst_bill=await bills.out(session, await bills.of(session, GST_BILL, e.id)),
        history=[HistoryEntry(action=log.action.split(".", 1)[-1], at=log.created_at,
                              by=names.get(log.actor_user_id, ""),
                              reason=str((log.after or {}).get("reason", "")), before=log.before, after=log.after)
                 for log in logs])
