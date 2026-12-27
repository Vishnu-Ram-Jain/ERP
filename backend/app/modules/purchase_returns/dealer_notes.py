"""Entering and cancelling a dealer's own GST credit or debit note (GST Phase 2, section 6 of the design).

* For goods sent back: the return already took the goods off the dealer's account. The note takes their GST off, once: first
  what is still open on the purchases the goods came from, the rest is owed by the dealer on the return.
* For a changed price: the purchase was amended first and already carries the new balance and cost. The note is only linked
  to it, as its GST document, and moves no money.

In both cases the credit register follows in the month the note was received (``itc.notes``). A note never changes; a wrong
one is cancelled with a reason and entered again. Lock order: purchases -> return -> dealer -> GST month -> credit records.
"""
import datetime as dt
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.service import record_audit
from app.common.dates import business_today
from app.common.locking import lock_row
from app.common.money import money
from app.core.exceptions import ConflictError, NotFoundError, ValidationError
from app.modules.dealer_transactions import guards as dt_guards
from app.modules.dealer_transactions import service as dt_service
from app.modules.dealer_transactions.models import PURCHASE
from app.modules.dealers import ledger
from app.modules.dealers.models import Dealer
from app.modules.gst.dealer_models import CREDIT_NOTE, DEBIT_NOTE, NOTE_ACTIVE, NOTE_CANCELLED, PurchaseReturnCreditNote
from app.modules.itc import notes as itc_notes
from app.modules.itc.amounts import NONE, Tax
from app.modules.purchase_returns import credit_notes
from app.modules.purchase_returns.credit_notes import CreditNoteIn, CreditNoteOut
from app.modules.purchase_returns.models import (
    ACTIVE,
    TARGET_PURCHASE,
    TARGET_RETURN,
    PurchaseReturn,
    PurchaseReturnApplication,
    PurchaseReturnItem,
)
from app.modules.purchases.models import STATUS_POSTED, Purchase
from app.modules.purchases.receipts import fy_code

N, P = PurchaseReturnCreditNote, PurchaseReturnApplication
SOURCE = "purchase_return"
OP_NOTE, OP_NOTE_REVERSAL = "pr_note", "pr_note_rev"
_ZERO = Decimal("0")
KIND_NAMES = {CREDIT_NOTE: "credit note", DEBIT_NOTE: "debit note"}


class PurchaseNoteIn(CreditNoteIn):
    kind: Literal["CN", "DN"] = CREDIT_NOTE


class PurchaseNoteOut(CreditNoteOut):
    kind: str


class PurchaseNotesOut(BaseModel):
    notes: list[PurchaseNoteOut]
    can_credit: Decimal                                # GST taken off by amendments that no credit note covers yet
    can_debit: Decimal                                 # GST added by amendments that no debit note covers yet


def _refuse(field: str, message: str) -> None:
    raise ValidationError(message, details={"field_errors": {field: message}})


def _check(body: CreditNoteIn) -> dt.date:
    today = business_today()
    received = body.received_on or today
    if body.note_date > today:
        _refuse("note_date", "The date of the note cannot be in the future.")
    if received > today:
        _refuse("received_on", "The day it was received cannot be in the future.")
    if received < body.note_date:
        _refuse("received_on", "The note cannot be received before its own date.")
    if body.igst and (body.cgst or body.sgst):
        _refuse("igst", "A note has either CGST and SGST, or IGST, not both.")
    if body.cgst != body.sgst:
        _refuse("sgst", "CGST and SGST must be the same.")
    if not (body.taxable or body.cgst or body.igst):
        _refuse("taxable", "Enter the taxable value of the note.")
    return received


async def _unused(session: AsyncSession, body: CreditNoteIn, dealer_id: int, kind: str) -> tuple[str, str]:
    """(number, financial year) of a note that is not entered yet."""
    no, fy = body.note_no, fy_code(body.note_date)
    same = (await session.execute(select(N).where(N.dealer_id == dealer_id, N.kind == kind, N.fy == fy, N.status == NOTE_ACTIVE)
                                  )).scalars()
    if any(r.note_no.lower() == no.lower() for r in same):
        raise ConflictError(f"The {KIND_NAMES[kind]} {no} of this dealer is already entered in this financial year.")
    return no, fy


async def _save(session: AsyncSession, body: CreditNoteIn, received: dt.date, dealer_id: int, kind: str, actor: int, **source) -> N:
    no, fy = await _unused(session, body, dealer_id, kind)
    row = N(kind=kind, dealer_id=dealer_id, fy=fy, note_no=no, note_date=body.note_date, received_on=received, taxable=body.taxable,
            cgst=body.cgst, sgst=body.sgst, igst=body.igst, reason=body.reason.strip(), created_by=actor, updated_by=actor, **source)
    session.add(row)
    try:
        await session.flush()
    except IntegrityError as exc:
        raise ConflictError(f"The {KIND_NAMES[kind]} {no} of this dealer was entered at the same time. Nothing was saved.") from exc
    return row


async def _cancelled(session: AsyncSession, row: N, reason: str, actor: int) -> None:
    row.status, row.cancel_reason, row.cancelled_by, row.updated_by = NOTE_CANCELLED, reason, actor, actor
    row.cancelled_at = dt.datetime.now(dt.timezone.utc)
    await session.flush()


def _about(row: N) -> dict:
    return {"kind": row.kind, "note_no": row.note_no, "note_date": row.note_date.isoformat(), "received_on": row.received_on.isoformat(),
            "taxable": str(row.taxable), **Tax.of(row).text(), "reason": row.reason}


# ------------------------------------------------------------------ goods sent back
async def _return(session: AsyncSession, return_id: int) -> PurchaseReturn:
    """Lock the purchases of the return, the return and its dealer, and read it again."""
    ret = await session.get(PurchaseReturn, return_id)
    if ret is None or ret.is_deleted:
        raise NotFoundError("Purchase Return not found")
    I = PurchaseReturnItem  # noqa: E741
    for pid in sorted(set((await session.execute(select(I.purchase_id).where(I.return_id == ret.id, I.version == ret.version))).scalars())):
        await lock_row(session, Purchase, pid, "updated_at")
    await lock_row(session, PurchaseReturn, ret.id)
    await lock_row(session, Dealer, ret.dealer_id, "updated_at")
    await session.refresh(ret)
    return ret


async def _shares(session: AsyncSession, ret: PurchaseReturn) -> dict[int, credit_notes.Share]:
    items = [i for _, i in await credit_notes._items(session, PurchaseReturn.id == ret.id)]
    return credit_notes._shares(items, await credit_notes._purchases(session, {i.purchase_id for i in items}))


async def add(session: AsyncSession, return_id: int, body: CreditNoteIn, actor: int) -> None:
    ret = await _return(session, return_id)
    if ret.status != ACTIVE:
        raise ConflictError(f"{ret.return_no} is cancelled; it takes no credit note.")
    received = _check(body)
    await _unused(session, body, ret.dealer_id, CREDIT_NOTE)
    if received < ret.return_date and len(body.reason.strip()) < 5:
        _refuse("reason", f"The goods went back only on {ret.return_date:%d-%m-%Y}. Enter a reason to save this note.")
    value, tax, _ = await credit_notes.expected(session, ret)
    rows = list((await session.execute(select(N).where(N.purchase_return_id == ret.id, N.status == NOTE_ACTIVE))).scalars())
    given = body.taxable + sum((r.taxable for r in rows), _ZERO)
    given_tax = body.cgst + body.sgst + body.igst + sum((Tax.of(r).total for r in rows), _ZERO)
    if len(body.reason.strip()) < 5:
        if value is None or tax is None:
            _refuse("reason", "The value or GST of some returned goods is not known, so it cannot be compared. "
                              "Enter a reason to save this credit note.")
        if given > value or given_tax > tax:
            _refuse("reason", f"The credit notes come to {given:,.2f} and GST {given_tax:,.2f}, more than the returned goods "
                              f"cost ({value:,.2f} and GST {tax:,.2f}). Enter a reason to save it.")
    row = await _save(session, body, received, ret.dealer_id, CREDIT_NOTE, actor, purchase_return_id=ret.id)
    posted = await _post(session, ret, row, actor)
    await record_audit(session, actor_user_id=actor, action="dealer_credit_note", entity_type="purchase_return",
                       entity_id=ret.id, after={"return_no": ret.return_no, **_about(row), **posted})
    await session.commit()


async def post(session: AsyncSession, return_id: int, note_id: int, actor: int) -> None:
    """A note recorded before GST Phase 2 is put on the dealer's account only when a person says so."""
    ret = await _return(session, return_id)
    row = await session.get(N, note_id, populate_existing=True)
    if row is None or row.purchase_return_id != ret.id or row.status != NOTE_ACTIVE or ret.status != ACTIVE:
        raise NotFoundError("No active credit note with this number on the return")
    if row.id in await credit_notes.posted_ids(session, [ret.id]) or not Tax.of(row).total:
        raise ConflictError(f"The GST of {row.note_no} is already on the dealer's account.")
    posted = await _post(session, ret, row, actor)
    await record_audit(session, actor_user_id=actor, action="dealer_credit_note_post", entity_type="purchase_return",
                       entity_id=ret.id, after={"return_no": ret.return_no, **_about(row), **posted})
    await session.commit()


async def _post(session: AsyncSession, ret: PurchaseReturn, row: N, actor: int) -> dict:
    """The GST of the note comes off the dealer's account, and off the credit of each purchase."""
    if not Tax.of(row).total:
        return {}
    parts = credit_notes.split(Tax.of(row), await _shares(session, ret))
    dealer = await session.get(Dealer, ret.dealer_id)
    open_rows = await dt_service.rows_of(session, dealer)
    refs = {i: no for i, no in (await session.execute(select(Purchase.id, Purchase.receipt_no).where(Purchase.id.in_(parts)))).all()}
    owed, out = _ZERO, {}
    for pid, tax in parts.items():
        there = open_rows.get((PURCHASE, pid))
        part = money(min(tax.total, max(there.remaining[0], _ZERO))) if there is not None else _ZERO
        if part:
            await _apply(session, ret, row, TARGET_PURCHASE, pid, part, f"taken off {refs[pid]}", actor)
            out[refs[pid]] = str(part)
        owed += tax.total - part
    if owed:
        await _apply(session, ret, row, TARGET_RETURN, None, owed, "owed by the dealer", actor)
        ret.due_value, ret.updated_by = money(ret.due_value + owed), actor
    await session.flush()
    credit = await itc_notes.received(session, row, {i: t for i, t in parts.items() if t.total}, actor)
    return {"taken_off": out, "owed_by_dealer": str(money(owed)), "credit": credit}


async def _apply(session: AsyncSession, ret: PurchaseReturn, row: N, target: str, purchase_id: int | None, value: Decimal, what: str,
                 actor: int) -> None:
    entry = ledger.DealerLedgerEntry(
        dealer_id=ret.dealer_id, entry_date=row.received_on, source_type=SOURCE, source_id=ret.id, source_ref=ret.return_no,
        operation=OP_NOTE, amendment_no=ret.version, value=-value, metal=_ZERO,
        narration=f"GST of credit note {row.note_no} for {ret.return_no}: {what}", created_by=actor)
    session.add(entry)
    await session.flush()
    session.add(P(return_id=ret.id, version=ret.version, target=target, purchase_id=purchase_id, value=value, metal=_ZERO,
                  ledger_entry_id=entry.id, credit_note_id=row.id))
    await session.flush()


async def cancel(session: AsyncSession, return_id: int, note_id: int, reason: str, actor: int) -> None:
    ret = await _return(session, return_id)
    row = await session.get(N, note_id, populate_existing=True)
    if row is None or row.purchase_return_id != ret.id or row.status != NOTE_ACTIVE:
        raise NotFoundError("No active credit note with this number on the return")
    applied = list((await session.execute(select(P).where(P.credit_note_id == row.id).order_by(P.id))).scalars())
    owed = sum((a.value for a in applied if a.target == TARGET_RETURN), _ZERO)
    if owed and money(ret.due_value - owed) < money(ret.dealer_settled_value):
        nos = ", ".join(await dt_guards.return_txn_nos(session, ret.id))
        raise ConflictError(f"The GST of {row.note_no} was already settled with the dealer by {nos}. Edit or cancel that "
                            "transaction first.")
    for a in applied:
        session.add(ledger.DealerLedgerEntry(
            dealer_id=ret.dealer_id, entry_date=business_today(), source_type=SOURCE, source_id=ret.id, source_ref=ret.return_no,
            operation=OP_NOTE_REVERSAL, amendment_no=ret.version, value=a.value, metal=_ZERO, reverses_id=a.ledger_entry_id,
            narration=f"Credit note {row.note_no} for {ret.return_no} cancelled", created_by=actor))
    ret.due_value, ret.updated_by = money(ret.due_value - owed), actor
    parts = credit_notes.split(Tax.of(row), await _shares(session, ret)) if applied else {}
    await _cancelled(session, row, reason, actor)
    await itc_notes.cancelled(session, row, set(parts), reason, actor)
    await record_audit(session, actor_user_id=actor, action="dealer_credit_note_cancel", entity_type="purchase_return",
                       entity_id=ret.id, after={"return_no": ret.return_no, **_about(row), "reason": reason})
    await session.commit()


# ------------------------------------------------------------------ a changed price
async def _purchase(session: AsyncSession, purchase_id: int, *, write: bool = False) -> Purchase:
    if write:
        await lock_row(session, Purchase, purchase_id, "updated_at")
    p = (await session.execute(select(Purchase).where(Purchase.id == purchase_id, Purchase.is_deleted.is_(False))
                               .execution_options(populate_existing=True))).unique().scalar_one_or_none()
    if p is None:
        raise NotFoundError("Purchase not found")
    return p


async def of_purchase(session: AsyncSession, purchase_id: int) -> PurchaseNotesOut:
    p = await _purchase(session, purchase_id)
    rows = list((await session.execute(select(N).where(N.purchase_id == p.id).order_by(N.id))).scalars())
    credit, debit = await itc_notes.uncovered(session, p) or (NONE, NONE)
    return PurchaseNotesOut(notes=[PurchaseNoteOut.model_validate(r) for r in rows], can_credit=credit.total, can_debit=debit.total)


async def add_to_purchase(session: AsyncSession, purchase_id: int, body: PurchaseNoteIn, actor: int) -> None:
    p = await _purchase(session, purchase_id, write=True)
    if p.status != STATUS_POSTED or not p.dealer_id:
        raise ConflictError("Only a posted purchase takes a note of the dealer.")
    received = _check(body)
    tax, name = Tax(body.cgst, body.sgst, body.igst), KIND_NAMES[body.kind]
    open_part = await itc_notes.uncovered(session, p)            # None: bought before the GST register, nothing to compare
    room = open_part[0 if body.kind == CREDIT_NOTE else 1] if open_part is not None else tax
    if not tax.within(room):
        what = "lowered" if body.kind == CREDIT_NOTE else "raised"
        raise ConflictError(f"The GST of {p.receipt_no} was {what} by {room.total:,.2f} without a note so far, and this {name} is for "
                            f"{tax.total:,.2f}. Amend the purchase to the new price first, then enter the {name}. For goods sent back, "
                            "enter it on the Purchase Return.")
    row = await _save(session, body, received, p.dealer_id, body.kind, actor, purchase_id=p.id)
    await itc_notes.linked(session, p, row, actor)
    await record_audit(session, actor_user_id=actor, action="dealer_note", entity_type="purchase", entity_id=p.id,
                       after={"receipt_no": p.receipt_no, **_about(row)})
    await session.commit()


async def cancel_on_purchase(session: AsyncSession, purchase_id: int, note_id: int, reason: str, actor: int) -> None:
    p = await _purchase(session, purchase_id, write=True)
    row = await session.get(N, note_id, populate_existing=True)
    if row is None or row.purchase_id != p.id or row.status != NOTE_ACTIVE:
        raise NotFoundError("No active note with this number on the purchase")
    await _cancelled(session, row, reason, actor)
    await itc_notes.unlinked(session, p, row, reason, actor)
    await record_audit(session, actor_user_id=actor, action="dealer_note_cancel", entity_type="purchase", entity_id=p.id,
                       after={"receipt_no": p.receipt_no, **_about(row), "reason": reason})
    await session.commit()
