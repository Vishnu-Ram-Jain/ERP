"""The dealer's own GST credit notes for goods sent back (GST Phase 1B, section 3.10).

Our Purchase Return Note is an internal paper; the dealer's credit note is the GST document. Its details are only
recorded: no ledger entry, no balance and no stock follows from them. The credit reversal and the dealer's GST adjustment
belong to Phase 2.
"""
import datetime as dt
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.service import record_audit
from app.common.dates import business_today
from app.common.locking import lock_row
from app.common.money import Money, money
from app.core.exceptions import ConflictError, NotFoundError, ValidationError
from app.modules.gst.dealer_models import NOTE_ACTIVE, NOTE_CANCELLED, PurchaseReturnCreditNote
from app.modules.purchase_returns.models import ACTIVE, PurchaseReturn, PurchaseReturnItem
from app.modules.purchases import pricing
from app.modules.purchases.models import Purchase

N = PurchaseReturnCreditNote
_ZERO = Decimal("0")
TAXES = ("cgst", "sgst", "igst")


class CreditNoteIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    note_no: str = Field(max_length=60)
    note_date: dt.date
    received_on: dt.date | None = None                 # default: today
    taxable: Money = Field(ge=0)
    cgst: Money = Field(default=_ZERO, ge=0)
    sgst: Money = Field(default=_ZERO, ge=0)
    igst: Money = Field(default=_ZERO, ge=0)
    reason: str = Field(default="", max_length=500)

    @field_validator("note_no")
    @classmethod
    def _no(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("Enter the number of the dealer's credit note.")
        return v.strip()


class CreditNoteCancel(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str = Field(max_length=500)

    @field_validator("reason")
    @classmethod
    def _r(cls, v: str) -> str:
        if len(v.strip()) < 5:
            raise ValueError("Enter the reason (at least 5 characters).")
        return v.strip()


class CreditNoteOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    note_no: str
    note_date: dt.date
    received_on: dt.date
    taxable: Decimal
    cgst: Decimal
    sgst: Decimal
    igst: Decimal
    status: str
    reason: str
    cancel_reason: str
    cancelled_at: dt.datetime | None


class CreditNotesOut(BaseModel):
    notes: list[CreditNoteOut]
    # The value and GST of the returned goods on their purchases; None = not known for some of them.
    expected_taxable: Decimal | None
    expected_tax: Decimal | None
    has_gst: bool                                      # the goods were bought with GST
    waiting: bool
    waiting_days: int


async def expected(session: AsyncSession, ret: PurchaseReturn) -> tuple[Decimal | None, Decimal | None, bool]:
    """(value, GST, bought with GST) of the goods on the return, from their purchases' saved figures and rates."""
    items = list((await session.execute(select(PurchaseReturnItem).where(
        PurchaseReturnItem.return_id == ret.id, PurchaseReturnItem.version == ret.version))).scalars())
    purchases = {p.id: p for p in (await session.execute(select(Purchase).where(
        Purchase.id.in_({i.purchase_id for i in items})))).unique().scalars()}
    value, tax, known_tax, has_gst = _ZERO, _ZERO, True, False
    for i in items:
        p = purchases[i.purchase_id]
        has_gst = has_gst or money(p.tax_amount) != 0
        if value is not None:
            value = None if i.purchase_value is None else value + i.purchase_value
        if money(p.tax_amount) == 0:
            continue
        rates = [getattr(p, f"{t}_rate") for t in TAXES]
        base = i.mc_amount if p.tax_basis == pricing.TAX_BASIS_CHARGES else i.purchase_value
        if base is None or None in rates or not p.tax_basis:
            known_tax = False                          # an old purchase whose rate was not kept: never guessed
            continue
        tax += sum((money(base * r / 100) for r in rates), _ZERO)
    return None if value is None else money(value), money(tax) if known_tax else None, has_gst


async def _active(session: AsyncSession, return_id: int) -> list[N]:
    return list((await session.execute(select(N).where(N.purchase_return_id == return_id, N.status == NOTE_ACTIVE)
                                       .execution_options(populate_existing=True))).scalars())


async def of_return(session: AsyncSession, return_id: int) -> CreditNotesOut:
    ret = await session.get(PurchaseReturn, return_id)
    if ret is None or ret.is_deleted:
        raise NotFoundError("Purchase Return not found")
    rows = list((await session.execute(select(N).where(N.purchase_return_id == ret.id).order_by(N.id))).scalars())
    value, tax, has_gst = await expected(session, ret)
    waiting = has_gst and ret.status == ACTIVE and not any(r.status == NOTE_ACTIVE for r in rows)
    return CreditNotesOut(notes=[CreditNoteOut.model_validate(r) for r in rows], expected_taxable=value, expected_tax=tax,
                          has_gst=has_gst, waiting=waiting,
                          waiting_days=max((business_today() - ret.return_date).days, 0) if waiting else 0)


async def _locked(session: AsyncSession, return_id: int) -> PurchaseReturn:
    ret = await session.get(PurchaseReturn, return_id)
    if ret is None or ret.is_deleted:
        raise NotFoundError("Purchase Return not found")
    await lock_row(session, PurchaseReturn, return_id)
    await session.refresh(ret)
    return ret


def _refuse(field: str, message: str) -> None:
    raise ValidationError(message, details={"field_errors": {field: message}})


async def add(session: AsyncSession, return_id: int, body: CreditNoteIn, actor: int) -> None:
    ret = await _locked(session, return_id)
    if ret.status != ACTIVE:
        raise ConflictError(f"{ret.return_no} is cancelled; it takes no credit note.")
    today = business_today()
    received = body.received_on or today
    if body.note_date > today:
        _refuse("note_date", "The date of the credit note cannot be in the future.")
    if received > today:
        _refuse("received_on", "The day it was received cannot be in the future.")
    if body.igst and (body.cgst or body.sgst):
        _refuse("igst", "A credit note has either CGST and SGST, or IGST, not both.")
    if not (body.taxable or body.cgst or body.sgst or body.igst):
        _refuse("taxable", "Enter the taxable value of the credit note.")
    rows = await _active(session, ret.id)
    if any(r.note_no.lower() == body.note_no.lower() for r in rows):
        raise ConflictError(f"The credit note {body.note_no} is already entered on {ret.return_no}.")
    value, tax, _ = await expected(session, ret)
    given = body.taxable + sum((r.taxable for r in rows), _ZERO)
    given_tax = body.cgst + body.sgst + body.igst + sum((r.cgst + r.sgst + r.igst for r in rows), _ZERO)
    reason = body.reason.strip()
    if len(reason) < 5:
        if value is None or tax is None:
            _refuse("reason", "The value or GST of some returned goods is not known, so it cannot be compared. "
                              "Enter a reason to save this credit note.")
        if given > value or given_tax > tax:
            _refuse("reason", f"The credit notes come to {given:,.2f} and GST {given_tax:,.2f}, more than the returned goods "
                              f"cost ({value:,.2f} and GST {tax:,.2f}). Enter a reason to save it.")
    row = N(purchase_return_id=ret.id, note_no=body.note_no, note_date=body.note_date, received_on=received,
            taxable=body.taxable, cgst=body.cgst, sgst=body.sgst, igst=body.igst, reason=reason, created_by=actor,
            updated_by=actor)
    session.add(row)
    await session.flush()
    await record_audit(session, actor_user_id=actor, action="dealer_credit_note", entity_type="purchase_return",
                       entity_id=ret.id, after={"return_no": ret.return_no, "note_no": row.note_no,
                                                "note_date": row.note_date.isoformat(), "taxable": str(row.taxable),
                                                "cgst": str(row.cgst), "sgst": str(row.sgst), "igst": str(row.igst),
                                                "reason": reason})
    await session.commit()


async def cancel(session: AsyncSession, return_id: int, note_id: int, reason: str, actor: int) -> None:
    """A wrong entry stays in the list as cancelled; the right one is entered again."""
    ret = await _locked(session, return_id)
    row = next((r for r in await _active(session, ret.id) if r.id == note_id), None)
    if row is None:
        raise NotFoundError("No active credit note with this number on the return")
    row.status, row.cancel_reason, row.cancelled_by, row.updated_by = NOTE_CANCELLED, reason, actor, actor
    row.cancelled_at = dt.datetime.now(dt.timezone.utc)
    await session.flush()
    await record_audit(session, actor_user_id=actor, action="dealer_credit_note_cancel", entity_type="purchase_return",
                       entity_id=ret.id, after={"return_no": ret.return_no, "note_no": row.note_no, "reason": reason})
    await session.commit()


async def guard_cancel(session: AsyncSession, ret: PurchaseReturn) -> None:
    """The dealer's note and the goods cannot disagree: the note is cancelled before the return."""
    n = (await session.execute(select(func.count()).select_from(N).where(
        N.purchase_return_id == ret.id, N.status == NOTE_ACTIVE))).scalar_one()
    if n:
        raise ConflictError(f"{ret.return_no} has a credit note of the dealer. Cancel that credit note first.")
