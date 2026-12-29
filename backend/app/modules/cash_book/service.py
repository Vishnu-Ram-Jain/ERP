"""Cash Book: opening cash, bank and the owner's money, the evening count and its accepted difference (ERP-DEV-099).

* Only a Cash Transfer is refused for too little cash. Everywhere else a balance below zero is a warning.
* Nothing is edited: a mistake is taken back by a reversal of the same day, and entered again.
* **A counted difference is corrected once.** Only the newest count of a branch can be accepted, and one valid correction exists
  for each count (a unique index). What was written down on a later day for the counted day is taken into account first. When
  anything else changed since the count (a payment in the same evening, an entry cancelled or amended), nobody can say what was
  already in the drawer: the drawer is counted again.
"""
import datetime as dt
import hashlib
import json
from collections.abc import Awaitable, Callable
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.service import record_audit
from app.common.dates import business_today
from app.common.locking import lock_row
from app.common.money import money
from app.core.exceptions import AppError, ConflictError, NotFoundError, PermissionDeniedError, ValidationError
from app.modules.branches import service as branches
from app.modules.branches.models import Branch
from app.modules.cash_book import balance
from app.modules.cash_book.models import (
    COUNT_DIFFERENCE,
    DEPOSIT,
    OPENING,
    OWNER_OUT,
    CashBookEntry,
    CashCount,
)
from app.modules.cash_book.schemas import AcceptIn, CountIn, EntryIn, OpeningIn, ReasonIn
from app.modules.inventory.tagging import validate_idempotency_key
from app.modules.sales.service import IdempotencyConflictError

COUNT_AGAIN = ("Entries of that day were added, changed or cancelled after the count, so the difference is not certain any more. "
               "Count the drawer again and accept the new count. Nothing was saved.")


def hash_of(what: str, about: int | None, body) -> str:
    return hashlib.sha256(json.dumps({"what": what, "id": about, **body.model_dump(mode="json")}, sort_keys=True).encode()).hexdigest()


async def replay(session: AsyncSession, model, key: str, req_hash: str, actor: int) -> int | None:
    row = (await session.execute(select(model.id, model.created_by, model.request_hash).where(model.idempotency_key == key))).first()
    if row is None:
        return None
    if row[1] != actor or row[2] != req_hash:
        raise IdempotencyConflictError("This request key was already used for a different entry. Nothing was saved by this request.",
                                       details={"saved": False})
    return row[0]


async def _save(session: AsyncSession, model, what: str, about: int | None, body, user, key: str | None,
                work: Callable[[int, dict], Awaitable]) -> int:
    """One save under the lock of the branch. ``work(branch, once)`` returns the new row; ``once``: its key, hash and author."""
    key = validate_idempotency_key(key)
    once = {"idempotency_key": key, "request_hash": hash_of(what, about, body), "created_by": user.id}
    again = (model, key, once["request_hash"], user.id)
    try:
        if (done := await replay(session, *again)) is not None:
            return done
        here = await branches.current_id(session)
        await lock_row(session, Branch, here, "code")
        if (done := await replay(session, *again)) is not None:
            await session.rollback()
            return done
        row = await work(here, once)
        await session.flush()
        await record_audit(session, actor_user_id=user.id, action=what, entity_type=model.__tablename__, entity_id=row.id,
                           after={k: v for k, v in body.model_dump(mode="json").items() if v not in ("", None)})
        await session.commit()
        return row.id
    except IntegrityError:
        await session.rollback()
        if (done := await replay(session, *again)) is not None:
            return done
        raise ConflictError("The Cash Book was changed by another save in the same moment. Reload it and try again. Nothing was saved.") from None
    except AppError:
        await session.rollback()
        raise


def _add(session: AsyncSession, **values) -> CashBookEntry:
    row = CashBookEntry(**values)
    session.add(row)
    return row


async def _reverse(session: AsyncSession, e: CashBookEntry, reason: str, once: dict) -> CashBookEntry:
    """The same amount the other way, on the same day, at the same branch."""
    e.is_reversed = True
    await session.flush()
    return _add(session, branch_id=e.branch_id, entry_date=e.entry_date, kind=e.kind, amount=-e.amount, count_id=e.count_id,
                reason=reason, reverses_id=e.id, **once)


# ------------------------------------------------------------------ opening cash
async def set_opening(session: AsyncSession, body: OpeningIn, user, *, key: str | None) -> int:
    """The first opening of a branch, or its correction: the old one is reversed and the new one entered in one save."""
    async def work(here: int, once: dict) -> CashBookEntry:
        if body.day > business_today():
            raise ValidationError("The opening day cannot be after today.", details={"field": "day"})
        old = await balance.opening(session, here)
        if old is not None:
            if len(body.reason) < 5:
                raise ValidationError("This branch already has its opening cash. Enter the reason for the correction (at least 5 characters).",
                                      details={"field": "reason"})
            await _reverse(session, old, body.reason, {**once, "idempotency_key": f"{once['idempotency_key'][:120]}:back"})
            await session.flush()
        return _add(session, branch_id=here, entry_date=body.day, kind=OPENING, amount=body.amount, reason=body.reason, **once)
    return await _save(session, CashBookEntry, "opening", None, body, user, key, work)


async def _started(session: AsyncSession, here: int) -> CashBookEntry:
    start = await balance.opening(session, here)
    if start is None:
        raise ConflictError("Enter the opening cash of this branch first. Nothing was saved.")
    return start


# ------------------------------------------------------------------ bank and the owner's money
async def add_entry(session: AsyncSession, body: EntryIn, user, *, key: str | None) -> int:
    async def work(here: int, once: dict) -> CashBookEntry:
        start = await _started(session, here)
        if not start.entry_date <= body.day <= business_today():
            raise ValidationError(f"Choose a day from the opening day, {start.entry_date:%d-%m-%Y}, to today.", details={"field": "day"})
        out = body.kind in (DEPOSIT, OWNER_OUT)
        return _add(session, branch_id=here, entry_date=body.day, kind=body.kind, amount=-body.amount if out else body.amount,
                    reference=body.reference, reason=body.reason, **once)
    return await _save(session, CashBookEntry, "entry", None, body, user, key, work)


async def reverse_entry(session: AsyncSession, entry_id: int, body: ReasonIn, user, *, settle: bool, key: str | None) -> int:
    async def work(here: int, once: dict) -> CashBookEntry:
        e = (await session.execute(select(CashBookEntry).where(CashBookEntry.id == entry_id)
                                   .execution_options(populate_existing=True))).scalar_one_or_none()
        if e is None or e.branch_id != here:
            raise NotFoundError("Entry not found")
        if e.kind == OPENING:
            raise ConflictError("The opening cash is corrected with a new opening, not taken away. Nothing was saved.")
        if e.kind == COUNT_DIFFERENCE and not settle:
            raise PermissionDeniedError("Only a person who may accept a difference can take it back.")
        if e.reverses_id is not None or e.is_reversed:
            raise ConflictError("This entry was already taken back. Nothing was saved.")
        if e.kind == COUNT_DIFFERENCE and (await newest(session, here)).id != e.count_id:
            raise ConflictError("The drawer was counted again after this correction, and that count already includes it. Nothing was saved.")
        return await _reverse(session, e, body.reason, once)
    return await _save(session, CashBookEntry, "reverse", entry_id, body, user, key, work)


# ------------------------------------------------------------------ the evening count
async def newest(session: AsyncSession, branch_id: int) -> CashCount | None:
    return (await session.execute(select(CashCount).where(CashCount.branch_id == branch_id)
                                  .order_by(CashCount.count_date.desc(), CashCount.count_no.desc()).limit(1))).scalar_one_or_none()


async def add_count(session: AsyncSession, body: CountIn, user, *, key: str | None) -> int:
    async def work(here: int, once: dict) -> CashCount:
        today = business_today()
        await _started(session, here)
        expected = (await balance.drawer(session, here, today)).at_end_of(today)
        difference = money(body.counted - expected)
        if difference and len(body.reason) < 5:
            raise ValidationError(f"The ERP shows ₹{expected:,.2f}, the difference is ₹{difference:,.2f}. Enter the reason (at least 5 "
                                  "characters).", details={"field": "reason", "expected": str(expected), "difference": str(difference)})
        no = (await session.execute(select(func.coalesce(func.max(CashCount.count_no), 0)).where(
            CashCount.branch_id == here, CashCount.count_date == today))).scalar_one() + 1
        row = CashCount(branch_id=here, count_date=today, count_no=no, expected=expected, counted=body.counted, difference=difference,
                        reason=body.reason, **once)
        session.add(row)
        return row
    return await _save(session, CashCount, "count", None, body, user, key, work)


async def difference_now(session: AsyncSession, c: CashCount, expected_now: Decimal, start: dt.date) -> tuple[Decimal, bool]:
    """What accepting the count would correct today, and whether that is certain."""
    if expected_now == c.expected:
        return money(c.difference), True
    late = await balance.added_later(session, c.branch_id, start, c.count_date)
    return money(c.counted - expected_now), money(c.expected + late) == expected_now


async def adjusted(session: AsyncSession, count_id: int) -> bool:
    return (await session.execute(select(CashBookEntry.id).where(
        CashBookEntry.count_id == count_id, CashBookEntry.reverses_id.is_(None), CashBookEntry.is_reversed.is_(False)))).first() is not None


async def accept(session: AsyncSession, count_id: int, body: AcceptIn, user, *, key: str | None) -> int:
    async def work(here: int, once: dict) -> CashBookEntry:
        c = await session.get(CashCount, count_id)
        if c is None or c.branch_id != here:
            raise NotFoundError("Count not found")
        start = await _started(session, here)
        if (await newest(session, here)).id != c.id:
            raise ConflictError("The drawer was counted again after this count. Only the newest count can be accepted. Nothing was saved.")
        if await adjusted(session, c.id):
            raise ConflictError("The difference of this count is already accepted. Nothing was saved.")
        if start.entry_date > c.count_date:
            raise ConflictError("The opening cash was corrected to a later day than this count. Count the drawer again. Nothing was saved.")
        now = (await balance.drawer(session, here, c.count_date)).at_end_of(c.count_date)
        difference, certain = await difference_now(session, c, now, start.entry_date)
        if not certain:
            raise ConflictError(COUNT_AGAIN)
        if not difference:
            raise ConflictError("There is no difference left: later entries explain it. Nothing was saved.")
        if difference != body.difference:
            raise ConflictError(f"The difference is ₹{difference:,.2f} now. Reload the Cash Book and check it again. Nothing was saved.")
        return _add(session, branch_id=here, entry_date=c.count_date, kind=COUNT_DIFFERENCE, amount=difference, count_id=c.id,
                    reason=body.reason, **once)
    return await _save(session, CashBookEntry, "accept_difference", count_id, body, user, key, work)
