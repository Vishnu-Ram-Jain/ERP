"""The dealer's own GST credit notes for goods sent back: what is expected, received and still waiting.

Our Purchase Return Note is an internal paper and settles the goods; the dealer's credit note is the GST document and
settles their GST. ``dealer_notes`` enters and cancels notes.
"""
import datetime as dt
from dataclasses import dataclass
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.dates import business_today
from app.common.money import Money, money
from app.core.exceptions import ConflictError, NotFoundError
from app.modules.gst.dealer_models import NOTE_ACTIVE, PurchaseReturnCreditNote
from app.modules.itc.amounts import NONE, Tax
from app.modules.purchase_returns.models import ACTIVE, PurchaseReturn, PurchaseReturnApplication, PurchaseReturnItem
from app.modules.purchase_returns.settlement import share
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
    posted: bool = True                                # its GST is on the dealer's account and in the credit register


class CreditNotesOut(BaseModel):
    notes: list[CreditNoteOut]
    # The value and GST of the returned goods on their purchases; None = not known for some of them.
    expected_taxable: Decimal | None
    expected_tax: Decimal | None
    received_tax: Decimal = _ZERO
    still_waiting: Decimal | None = None               # GST of the goods no note covers yet
    has_gst: bool                                      # the goods were bought with GST
    waiting: bool
    waiting_days: int


@dataclass
class Share:
    """The goods of one purchase on one return: their value and GST; None = not known."""
    value: Decimal | None = _ZERO
    tax: Tax | None = NONE


async def _items(session: AsyncSession, *where) -> list[tuple[PurchaseReturn, PurchaseReturnItem]]:
    return [tuple(r) for r in (await session.execute(
        select(PurchaseReturn, PurchaseReturnItem).join(PurchaseReturnItem, and_(
            PurchaseReturnItem.return_id == PurchaseReturn.id, PurchaseReturnItem.version == PurchaseReturn.version)).where(*where)
        .order_by(PurchaseReturn.id, PurchaseReturnItem.line_no))).unique().all()]


async def _purchases(session: AsyncSession, ids) -> dict[int, Purchase]:
    return {p.id: p for p in (await session.execute(select(Purchase).where(Purchase.id.in_(set(ids))))).unique().scalars()}


def _shares(items: list[PurchaseReturnItem], purchases: dict[int, Purchase]) -> dict[int, Share]:
    """From the saved figures and rates of the purchases; an old purchase whose rate was not kept is never guessed."""
    out: dict[int, Share] = {}
    for i in items:
        p, s = purchases[i.purchase_id], out.setdefault(i.purchase_id, Share())
        if s.value is not None:
            s.value = None if i.purchase_value is None else money(s.value + i.purchase_value)
        if money(p.tax_amount) == 0 or s.tax is None:
            continue
        rates = [getattr(p, f"{t}_rate") for t in TAXES]
        base = i.mc_amount if p.tax_basis == pricing.TAX_BASIS_CHARGES else i.purchase_value
        s.tax = (None if base is None or None in rates or not p.tax_basis
                 else s.tax.plus(Tax(*(money(base * r / 100) for r in rates))))
    return out


async def expected(session: AsyncSession, ret: PurchaseReturn) -> tuple[Decimal | None, Decimal | None, bool]:
    """(value, GST, bought with GST) of the goods on the return."""
    items = [i for _, i in await _items(session, PurchaseReturn.id == ret.id)]
    purchases = await _purchases(session, {i.purchase_id for i in items})
    shares = list(_shares(items, purchases).values())
    return (None if any(s.value is None for s in shares) else sum((s.value for s in shares), _ZERO),
            None if any(s.tax is None for s in shares) else sum((s.tax.total for s in shares), _ZERO),
            any(money(p.tax_amount) != 0 for p in purchases.values()))


def split(tax: Tax, shares: dict[int, Share]) -> dict[int, Tax]:
    """The GST of a note over the purchases the goods came from, by the GST expected for each."""
    ids = sorted(shares)
    whole = [(shares[i].tax or NONE).total for i in ids]
    if not any(whole):
        whole = [shares[i].value or _ZERO for i in ids]
    out = dict.fromkeys(ids, NONE)
    for k, head in enumerate(TAXES):
        parts = [(shares[i].tax or NONE)[k] for i in ids]
        for i, v in zip(ids, share(tax[k], parts if any(parts) else whole)):
            out[i] = out[i]._replace(**{head: v})
    return out


@dataclass
class Returned:
    """What one return took off one purchase."""
    return_id: int
    ref: str
    day: dt.date
    value: Decimal
    tax: Tax                                           # the GST of these goods
    waiting: Tax                                       # the part no credit note covers yet


async def posted_ids(session: AsyncSession, return_ids) -> set[int]:
    """The notes whose GST is on the dealer's account."""
    P = PurchaseReturnApplication
    return set((await session.execute(select(P.credit_note_id).where(
        P.return_id.in_(return_ids), P.credit_note_id.is_not(None)))).scalars())


async def returned(session: AsyncSession, purchase_ids) -> dict[int, list[Returned]]:
    """{purchase id: its goods on active returns}. A note counts once its GST is posted."""
    from app.modules.itc.matching import tolerance                                       # no import cycle
    mine = PurchaseReturnItem
    ids = set((await session.execute(select(mine.return_id).where(
        mine.purchase_id.in_(set(purchase_ids)), mine.is_current.is_(True)))).scalars())
    if not ids:
        return {}
    rows = await _items(session, PurchaseReturn.id.in_(ids), PurchaseReturn.status == ACTIVE, PurchaseReturn.is_deleted.is_(False))
    purchases = await _purchases(session, {i.purchase_id for _, i in rows})
    posted, within = await posted_ids(session, ids), await tolerance(session)
    notes: dict[int, Tax] = {}
    for n in (await session.execute(select(N).where(N.purchase_return_id.in_(ids), N.status == NOTE_ACTIVE))).scalars():
        if n.id in posted:
            notes[n.purchase_return_id] = notes.get(n.purchase_return_id, NONE).plus(Tax.of(n))
    by_return: dict[int, tuple[PurchaseReturn, list]] = {}
    for r, i in rows:
        by_return.setdefault(r.id, (r, []))[1].append(i)
    out: dict[int, list[Returned]] = {}
    for r, items in by_return.values():
        shares, noted = _shares(items, purchases), notes.get(r.id, NONE)
        got = split(noted, shares)
        done = noted.total and sum(((s.tax or NONE).total for s in shares.values()), _ZERO) - noted.total <= within
        for pid, s in shares.items():
            tax = s.tax or NONE
            out.setdefault(pid, []).append(Returned(r.id, r.return_no, r.return_date, s.value or _ZERO, tax,
                                                    NONE if done else tax.minus(got[pid]).above_zero()))
    return out


async def of_return(session: AsyncSession, return_id: int) -> CreditNotesOut:
    ret = await session.get(PurchaseReturn, return_id)
    if ret is None or ret.is_deleted:
        raise NotFoundError("Purchase Return not found")
    rows = list((await session.execute(select(N).where(N.purchase_return_id == ret.id).order_by(N.id))).scalars())
    posted = await posted_ids(session, [ret.id])
    value, tax, has_gst = await expected(session, ret)
    waiting = has_gst and ret.status == ACTIVE and not any(r.status == NOTE_ACTIVE for r in rows)
    notes = []
    for r in rows:
        n = CreditNoteOut.model_validate(r)
        n.posted = r.id in posted or not Tax.of(r).total
        notes.append(n)
    got = sum((Tax.of(r).total for r in rows if r.status == NOTE_ACTIVE), _ZERO)
    return CreditNotesOut(notes=notes, expected_taxable=value, expected_tax=tax, received_tax=got,
                          still_waiting=None if tax is None else max(money(tax - got), _ZERO) if ret.status == ACTIVE else _ZERO,
                          has_gst=has_gst, waiting=waiting,
                          waiting_days=max((business_today() - ret.return_date).days, 0) if waiting else 0)


async def guard_change(session: AsyncSession, ret: PurchaseReturn) -> None:
    """The dealer's note and the goods cannot disagree: the note is cancelled before the return changes."""
    n = (await session.execute(select(func.count()).select_from(N).where(
        N.purchase_return_id == ret.id, N.status == NOTE_ACTIVE))).scalar_one()
    if n:
        raise ConflictError(f"{ret.return_no} has a credit note of the dealer. Cancel that credit note first.")


async def guard_purchase(session: AsyncSession, purchase: Purchase, what: str) -> None:
    """While a note for a changed price is linked, the purchase is not cancelled and keeps its dealer."""
    nos = list((await session.execute(select(N.note_no).where(N.purchase_id == purchase.id, N.status == NOTE_ACTIVE)
                                      .order_by(N.id))).scalars())
    if nos:
        raise ConflictError(f"{purchase.receipt_no} has the dealer's note {', '.join(nos)}, so {what}. Cancel that note first.")
