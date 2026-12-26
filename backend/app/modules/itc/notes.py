"""What a dealer's credit or debit note does to input credit (GST Phase 2, section 6 of the design).

The credit of the original invoice is lowered in the month the note is received, without waiting for the GSTR-2B. This is
the shop's conservative policy, not a deadline of the law. The note is also a record of its own, so that it can be compared
with the GSTR-2B: a credit note there holds no credit and lowers nothing a second time.
"""
import datetime as dt
from collections.abc import Callable

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.dates import business_today
from app.common.gstin import normalise
from app.modules.dealers.models import Dealer
from app.modules.gst import options, periods
from app.modules.gst.dealer_models import CREDIT_NOTE, DEBIT_NOTE, NOTE_ACTIVE, PurchaseReturnCreditNote
from app.modules.itc import cost, engine, payments, register
from app.modules.itc.amounts import NONE, Tax
from app.modules.itc.models import ACTIVE, MOVE, REMOVED, WITHDRAWN, ItcDocument
from app.modules.purchases.models import Purchase

N = PurchaseReturnCreditNote


async def linked_tax(session: AsyncSession, purchase_id: int) -> tuple[Tax, Tax]:
    """(credit notes, debit notes) linked to a purchase for a changed price."""
    out = {CREDIT_NOTE: NONE, DEBIT_NOTE: NONE}
    for n in (await session.execute(select(N).where(N.purchase_id == purchase_id, N.status == NOTE_ACTIVE))).scalars():
        out[n.kind] = out[n.kind].plus(Tax.of(n))
    return out[CREDIT_NOTE], out[DEBIT_NOTE]


async def _document(session: AsyncSession, purchase_id: int) -> tuple[ItcDocument | None, list]:
    doc = await register.of(session, "purchase_id", purchase_id)
    return doc, (await engine.entries_of(session, [doc.id]))[doc.id] if doc is not None else []


async def uncovered(session: AsyncSession, p: Purchase) -> tuple[Tax, Tax] | None:
    """How much the GST of the purchase went down and up by amendments that no note covers yet. The first and the highest GST
    the register had of it are the measure. None: the purchase is not in the register."""
    doc, entries = await _document(session, p.id)
    if doc is None:
        return None
    now, first, peak = NONE, None, NONE
    for e in entries:
        if e.kind != MOVE or e.status == WITHDRAWN or e.credit_note_id is not None:
            continue
        if e.from_state is None:
            now = now.plus(Tax.of(e))
        elif e.to_state == REMOVED:
            now = now.minus(Tax.of(e))
        if first is None:
            first = now
        peak = peak.higher(now)
    tax = Tax(p.cgst or 0, p.sgst or 0, p.igst or 0)
    credit, debit = await linked_tax(session, p.id)
    before_notes = tax.plus(credit)
    return peak.minus(before_notes).above_zero(), before_notes.minus(debit).minus(first or NONE).above_zero()


async def hold_of(session: AsyncSession, doc: ItcDocument) -> Callable[[Tax], Tax]:
    """What the 180-day rule holds of an amount of this document's GST today."""
    today = business_today()
    if doc.last_day_180 is None or today <= doc.last_day_180:
        return lambda in_play: NONE
    return (await payments.accounts(session, [doc]))[doc.id].on(today).hold


async def _month(session: AsyncSession, day: dt.date) -> str:
    month = await engine.open_month(session, periods.month_of(day))
    await engine.lock_unfiled(session, month)
    return month


async def received(session: AsyncSession, note: N, parts: dict[int, Tax], actor: int) -> dict:
    """The dealer's credit note for returned goods: lower the credit of each purchase, in the month of receipt."""
    docs = {d.purchase_id: d for d in (await session.execute(select(ItcDocument).where(
        ItcDocument.purchase_id.in_(parts), ItcDocument.status == ACTIVE))).scalars()}
    if not docs:                                       # bought before the register started
        return {}
    month = await _month(session, note.received_on)
    regs = await engine.opened(session, [d.id for d in docs.values()], actor)
    out = {}
    for pid in sorted(docs):
        reg = regs[docs[pid].id]
        left = await reg.reduce(parts[pid], note.id, month, f"Credit note {note.note_no}", await hold_of(session, reg.doc))
        await cost.regroup(session, reg.doc, actor)
        out[reg.doc.source_ref] = {"period": month, **parts[pid].text(), **({"not_on_the_invoice": f"{left.total:.2f}"} if left.total else {})}
    first = regs[docs[min(docs)].id].doc
    await register.sync_note(session, note, gstin=first.supplier_gstin, name=first.supplier_name, supplier_type=first.supplier_type,
                             actor=actor)
    return out


async def cancelled(session: AsyncSession, note: N, purchase_ids: set[int], reason: str, actor: int) -> None:
    ids = list((await session.execute(select(ItcDocument.id).where(ItcDocument.purchase_id.in_(purchase_ids)))).scalars()) if purchase_ids else []
    rows = {i: e for i, e in (await engine.entries_of(session, ids)).items() if any(x.credit_note_id == note.id for x in e)}
    if rows:
        month = await engine.open_month(session, periods.month_of(max(business_today(), note.received_on)))
        plans = {x.period for e in rows.values() for x in e if x.credit_note_id == note.id and x.status == "planned"}
        for p in sorted(plans | {month}):
            await engine.lock_unfiled(session, p)
        for reg in (await engine.opened(session, rows, actor)).values():
            await reg.restore(note.id, month, reason, await hold_of(session, reg.doc))
    await register.drop(session, "credit_note_id", note.id, actor, reason)


# ------------------------------------------------------------------ a changed price
async def linked(session: AsyncSession, p: Purchase, note: N, actor: int) -> None:
    """The amended purchase and the dealer's note say the same. The invoice keeps its original GST in the register and the
    note takes its own part off, or stands beside it (debit note)."""
    if not Tax.of(note).total or not await options.register_active(session, p.transaction_date):
        return
    if note.kind == CREDIT_NOTE:
        month = await _month(session, note.received_on)
        await register.sync_purchase(session, p, actor, reason=f"Credit note {note.note_no}")
        doc = await register.of(session, "purchase_id", p.id)
        if doc is None:
            return
        reg = (await engine.opened(session, [doc.id], actor))[doc.id]
        await reg.reduce(Tax.of(note), note.id, month, f"Credit note {note.note_no}", await hold_of(session, reg.doc))
    else:
        await register.sync_purchase(session, p, actor, reason=f"Debit note {note.note_no}")
    dealer = await session.get(Dealer, p.dealer_id)
    await register.sync_note(session, note, gstin=normalise(p.supplier_gstin), name=dealer.name, supplier_type=p.supplier_reg_type or "",
                             actor=actor)


async def unlinked(session: AsyncSession, p: Purchase, note: N, reason: str, actor: int) -> None:
    await cancelled(session, note, {p.id} if note.kind == CREDIT_NOTE else set(), reason, actor)
    await register.sync_purchase(session, p, actor, reason=reason)
