"""Cash Transfer: money goes from one branch to another (ERP-DEV-099).

Sent money is on the way until the other branch has counted it. It is never cancelled: the sender calls it back, and it is in the
drawer again only after the sender has counted it. An amount that is never found is closed by Admin with a reason and can be
taken back when the money turns up. A bank or UPI transfer goes the same way and never touches a drawer.

Cash needs the opening cash of both branches, and is refused when the drawer does not have it.
"""
from collections.abc import Awaitable, Callable, Iterable
from decimal import Decimal

from sqlalchemy import case, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.audit.service import record_audit
from app.common.dates import business_today
from app.common.list_query import SortParams, ilike, order_for
from app.common.locking import lock_row
from app.common.money import money
from app.core.exceptions import AppError, ConflictError, NotFoundError, ValidationError
from app.modules.branches import service as branches
from app.modules.branches.models import Branch
from app.modules.cash_book import balance
from app.modules.cash_book.models import (
    CALLED_BACK,
    COMING_BACK,
    COMPLETED,
    DIFFERENCE,
    DIFFERENCE_REVERSED,
    IN_TRANSIT,
    RECEIVED,
    RETURNED,
    SENT,
    CashTransfer,
    CashTransferEvent,
)
from app.modules.cash_book.schemas import CashEventOut, CashTransferOut, CashTransferPage, CashTransferRow, SendIn
from app.modules.cash_book.service import hash_of, replay
from app.modules.instance import numbers
from app.modules.inventory.tagging import validate_idempotency_key
from app.modules.sales.service import user_names
from app.modules.transfers.service import other_branch

T, E = CashTransfer, CashTransferEvent
ENTITY = "cash_transfer"
LEFT = T.amount - T.received_amount - T.returned_amount - T.difference_amount
STATUS_WORDS = {IN_TRANSIT: "on the way", COMING_BACK: "called back", COMPLETED: "completed"}


def left(t: T) -> Decimal:
    return money(t.amount - t.received_amount - t.returned_amount - t.difference_amount)


async def _event(session: AsyncSession, t: T, kind: str, amount, here: int, actor: int, **values) -> E:
    no = (await session.execute(select(func.coalesce(func.max(E.event_no), 0)).where(E.transfer_id == t.id))).scalar_one() + 1
    e = E(transfer_id=t.id, event_no=no, kind=kind, event_date=values.pop("day", None) or business_today(), branch_id=here, amount=amount,
          created_by=actor, **values)
    session.add(e)
    await session.flush()
    return e


# ------------------------------------------------------------------ sending
async def _enough(session: AsyncSession, body: SendIn, here: int, to: Branch) -> None:
    """Cash only: both drawers have an opening, and this one has the money, on that day and today."""
    today, name = business_today(), (await session.get(Branch, here)).name
    for branch_id, label in ((here, name), (to.id, to.name)):
        if await balance.opening(session, branch_id) is None:
            raise ConflictError(f"Enter the opening cash of {label} in the Cash Book first. Nothing was saved.")
    drawer = await balance.drawer(session, here, today)
    if drawer is None or body.day < drawer.opening.entry_date:
        raise ValidationError(f"The Cash Book of {name} does not go back to that day.", details={"field": "day"})
    has = min(drawer.at_end_of(body.day), *(cash for day, cash in drawer.closings().items() if day > body.day), drawer.at_end_of(today))
    if body.amount > has:
        raise ConflictError(f"{name} has ₹{max(has, balance.ZERO):,.2f} in cash, so ₹{body.amount:,.2f} cannot be sent. Nothing was saved.",
                            details={"available": str(has)})


async def send(session: AsyncSession, body: SendIn, user, *, key: str | None) -> int:
    key = validate_idempotency_key(key)
    req_hash = hash_of("send", None, body)
    again = (T, key, req_hash, user.id)
    try:
        if (done := await replay(session, *again)) is not None:
            return done
        here = await branches.current_id(session)
        to = await other_branch(session, body.to_branch_id, here, receives=True)
        if body.day > business_today():
            raise ValidationError("The day cannot be after today.", details={"field": "day"})
        if body.method != balance.CASH and not body.reference:
            raise ValidationError("Enter the reference of the payment.", details={"field": "reference"})
        for branch_id in sorted((here, to.id)):
            await lock_row(session, Branch, branch_id, "code")
        if (done := await replay(session, *again)) is not None:
            await session.rollback()
            return done
        if body.method == balance.CASH:
            await _enough(session, body, here, to)
        t = T(transfer_no=await numbers.issue(session, numbers.CASH_TRANSFER, body.day, here), from_branch_id=here, to_branch_id=to.id,
              transfer_date=body.day, amount=body.amount, method=body.method, reference=body.reference, status=IN_TRANSIT,
              remark=body.remark, idempotency_key=key, request_hash=req_hash, created_by=user.id, updated_by=user.id)
        session.add(t)
        await session.flush()
        await _event(session, t, SENT, body.amount, here, user.id, day=body.day)
        await record_audit(session, actor_user_id=user.id, action="send", entity_type=ENTITY, entity_id=t.id, after={
            "transfer": t.transfer_no, "to": to.name, "amount": str(t.amount), "method": t.method})
        await session.commit()
        return t.id
    except IntegrityError:
        await session.rollback()
        if (done := await replay(session, *again)) is not None:
            return done
        raise
    except AppError:
        await session.rollback()
        raise


# ------------------------------------------------------------------ every later step
async def _step(session: AsyncSession, transfer_id: int, body, user, *, what: str, key: str | None, states: Iterable[str],
                side: str | None, work: Callable[[T], Awaitable[dict]]) -> int:
    """``side``: the branch column that says where this is done; None: at either branch. ``work`` returns the event."""
    key = validate_idempotency_key(key)
    req_hash = hash_of(what, transfer_id, body)
    again = (E, key, req_hash, user.id)
    try:
        if await replay(session, *again) is not None:
            return transfer_id
        await lock_row(session, T, transfer_id)
        if await replay(session, *again) is not None:
            await session.rollback()
            return transfer_id
        t = (await session.execute(select(T).where(T.id == transfer_id).execution_options(populate_existing=True))).scalar_one_or_none()
        if t is None:
            raise NotFoundError("Transfer not found")
        here = await branches.current_id(session)
        if side is not None and getattr(t, side) != here:
            raise ConflictError(f"Only the {'sending' if side == 'from_branch_id' else 'receiving'} branch does this. Choose it at the top "
                                "of the page. Nothing was saved.")
        if t.version != body.version:
            raise ConflictError(f"{t.transfer_no} was changed by someone else meanwhile. Reload it and try again. Nothing was saved.")
        if t.status not in states:
            raise ConflictError(f"{t.transfer_no} is {STATUS_WORDS[t.status]}, so this cannot be done. Nothing was saved.")
        before, was_left = t.status, left(t)
        event = await work(t)
        if event["kind"] != CALLED_BACK:
            t.status = COMPLETED if not left(t) else await _on_the_way(session, t)
        t.version += 1
        t.updated_by = user.id
        await session.flush()
        event = {"reason": getattr(body, "reason", ""), **event}
        await _event(session, t, event.pop("kind"), event.pop("amount"), here, user.id, idempotency_key=key, request_hash=req_hash, **event)
        await record_audit(session, actor_user_id=user.id, action=what, entity_type=ENTITY, entity_id=t.id,
                           before={"status": before, "on_the_way": str(was_left)},
                           after={"transfer": t.transfer_no, "status": t.status, "on_the_way": str(left(t)), "reason": event["reason"]})
        await session.commit()
        return t.id
    except IntegrityError:
        await session.rollback()
        if await replay(session, *again) is not None:
            return transfer_id
        raise ConflictError("This transfer was changed by another save in the same moment. Reload it and try again. Nothing was saved.") from None
    except AppError:
        await session.rollback()
        raise


async def _on_the_way(session: AsyncSession, t: T) -> str:
    with session.no_autoflush:                       # the amounts are changed already, the status follows
        called = (await session.execute(select(E.id).where(E.transfer_id == t.id, E.kind == CALLED_BACK).limit(1))).first()
    return COMING_BACK if called else IN_TRANSIT


def _counted(column: str, kind: str):
    """An amount that a branch has counted."""
    def make(body):
        async def work(t: T) -> dict:
            if body.amount > left(t):
                raise ValidationError(f"Only ₹{left(t):,.2f} of {t.transfer_no} is on the way. Enter what was counted, at most that. "
                                      "Nothing was saved.", details={"field": "amount"})
            setattr(t, column, money(getattr(t, column) + body.amount))
            return {"kind": kind, "amount": body.amount}
        return work
    return make


async def receive(session: AsyncSession, transfer_id: int, body, user, *, key: str | None) -> int:
    return await _step(session, transfer_id, body, user, what="receive", key=key, states=(IN_TRANSIT,), side="to_branch_id",
                       work=_counted("received_amount", RECEIVED)(body))


async def take_back(session: AsyncSession, transfer_id: int, body, user, *, key: str | None) -> int:
    return await _step(session, transfer_id, body, user, what="return", key=key, states=(COMING_BACK,), side="from_branch_id",
                       work=_counted("returned_amount", RETURNED)(body))


async def call_back(session: AsyncSession, transfer_id: int, body, user, *, key: str | None) -> int:
    async def work(t: T) -> dict:
        t.status = COMING_BACK
        return {"kind": CALLED_BACK, "amount": left(t)}
    return await _step(session, transfer_id, body, user, what="call_back", key=key, states=(IN_TRANSIT,), side="from_branch_id", work=work)


async def never_found(session: AsyncSession, transfer_id: int, body, user, *, key: str | None) -> int:
    """What is still on the way is closed as a cash difference. No drawer changes: the money left the sender's when it was sent."""
    async def work(t: T) -> dict:
        gone = left(t)
        t.difference_amount = money(t.difference_amount + gone)
        return {"kind": DIFFERENCE, "amount": gone}
    return await _step(session, transfer_id, body, user, what="difference", key=key, states=(IN_TRANSIT, COMING_BACK), side=None, work=work)


async def found(session: AsyncSession, transfer_id: int, body, user, *, key: str | None) -> int:
    """The money turned up: it is on the way again until a branch has counted it."""
    async def work(t: T) -> dict:
        back = aliased(E)
        e = (await session.execute(select(E).where(E.transfer_id == t.id, E.kind == DIFFERENCE, ~select(back.id).where(
            back.reverses_id == E.id).exists()).order_by(E.event_no.desc()).limit(1))).scalar_one_or_none()
        if e is None:
            raise ConflictError(f"No amount of {t.transfer_no} is closed as not found. Nothing was saved.")
        t.difference_amount = money(t.difference_amount - e.amount)
        return {"kind": DIFFERENCE_REVERSED, "amount": e.amount, "reverses_id": e.id}
    return await _step(session, transfer_id, body, user, what="found", key=key, states=(IN_TRANSIT, COMING_BACK, COMPLETED), side=None, work=work)


# ------------------------------------------------------------------ reading
def of_branches(ids: Iterable[int]):
    ids = list(ids)
    return or_(T.from_branch_id.in_(ids), T.to_branch_id.in_(ids))


def _row(t: T, names: dict[int, str], people: dict[int, str], alert_days: int) -> dict:
    days = (business_today() - t.transfer_date).days if t.status != COMPLETED else None
    return dict(id=t.id, transfer_no=t.transfer_no, from_branch_id=t.from_branch_id, from_branch=names[t.from_branch_id],
                to_branch_id=t.to_branch_id, to_branch=names[t.to_branch_id], day=t.transfer_date, amount=money(t.amount), method=t.method,
                reference=t.reference, remark=t.remark, status=t.status, received=money(t.received_amount), returned=money(t.returned_amount),
                difference=money(t.difference_amount), left=left(t), days=days, late=days is not None and days >= alert_days,
                by=people.get(t.created_by, ""))


async def _branches(session: AsyncSession) -> dict[int, Branch]:
    return {b.id: b for b in (await session.execute(select(Branch))).scalars()}


async def page(session: AsyncSession, *, open_only: bool, search: str | None, sort: SortParams | None, number: int, size: int) -> CashTransferPage:
    where = [of_branches(await branches.seen(session))]
    if open_only:
        where.append(T.status != COMPLETED)
    if search and search.strip():
        where.append(or_(ilike(T.transfer_no, search), ilike(T.reference, search), ilike(T.remark, search)))
    frm, to = aliased(Branch), aliased(Branch)
    total = (await session.execute(select(func.count()).select_from(T).where(*where))).scalar_one()
    rows = (await session.execute(select(T).join(frm, frm.id == T.from_branch_id).join(to, to.id == T.to_branch_id).where(*where).order_by(
        *order_for(sort, {"no": T.transfer_no, "day": T.transfer_date, "from": frm.name, "to": to.name, "amount": T.amount, "method": T.method,
                          "ref": T.reference, "left": LEFT, "status": case({IN_TRANSIT: 1, COMING_BACK: 2, COMPLETED: 3}, value=T.status)},
                   [T.transfer_date.desc()], [T.id.desc()])).limit(size).offset((number - 1) * size))).scalars().all()
    every, people = await _branches(session), await user_names(session, {t.created_by for t in rows})
    names = {i: b.name for i, b in every.items()}
    return CashTransferPage(total=total, items=[CashTransferRow(**_row(t, names, people, every[t.from_branch_id].transit_alert_days)) for t in rows])


async def detail(session: AsyncSession, transfer_id: int) -> CashTransferOut:
    t = await session.get(T, transfer_id, populate_existing=True)
    if t is None:
        raise NotFoundError("Transfer not found")
    events = (await session.execute(select(E).where(E.transfer_id == t.id).order_by(E.event_no))).scalars().all()
    every, people = await _branches(session), await user_names(session, {t.created_by, *(e.created_by for e in events)})
    names, reversed_ids = {i: b.name for i, b in every.items()}, {e.reverses_id for e in events}
    return CashTransferOut(**_row(t, names, people, every[t.from_branch_id].transit_alert_days), version=t.version, events=[CashEventOut(
        id=e.id, kind=e.kind, day=e.event_date, branch=names[e.branch_id], amount=money(e.amount), reason=e.reason, reversed=e.id in reversed_ids,
        by=people.get(e.created_by, ""), created_at=e.created_at) for e in events])


async def to_receive(session: AsyncSession) -> int:
    return (await session.execute(select(func.count()).select_from(T).where(
        T.to_branch_id.in_(await branches.seen(session)), T.status == IN_TRANSIT))).scalar_one()
