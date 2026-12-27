"""The GST of a silver piece given away can never be claimed (CGST Act s.17(5)(h)): its share of the purchase GST is
blocked, or given back for good when it was claimed already, and becomes a cost of the gift (``itc.cost``)."""
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.service import record_audit
from app.common.dates import business_today
from app.modules.gst import periods
from app.modules.inventory.models import Product
from app.modules.itc import cost, engine
from app.modules.itc.amounts import Tax
from app.modules.itc.models import AT_GIFT, BLOCKED, CLAIMED, ELIGIBLE, GIFT, PLANNED, WITHDRAWN, ItcEntry
from app.modules.itc.register import ENTITY


async def _open(session: AsyncSession, ids: list[int], also: set[str], actor: int) -> tuple[str, dict[int, engine.Register]]:
    """Lock the month the change is reported in and those of the plans it touches, then the documents."""
    month = await engine.open_month(session, periods.month_of(business_today()))
    for p in sorted(also | {month}):
        await engine.lock_unfiled(session, p)
    return month, await engine.opened(session, ids, actor)


async def _audit(session: AsyncSession, reg: engine.Register, action: str, month: str, gift, amount: Tax) -> None:
    await record_audit(session, actor_user_id=reg.actor, action=action, entity_type=ENTITY, entity_id=reg.doc.id,
                       after={"doc_no": reg.doc.doc_no, "source": reg.doc.source_ref, "period": month, "gift_id": gift.id,
                              "item": gift.item, **amount.text()})


async def given(session: AsyncSession, gift, piece: Product, actor: int) -> None:
    """After the piece left stock. The caller holds its purchase."""
    ids = await cost.documents_of(session, piece)
    if not ids:                                        # bought before the register started, or without GST
        return
    plans = {e.period for rows in (await engine.entries_of(session, ids)).values() for e in rows
             if e.status == PLANNED and e.from_state == ELIGIBLE and e.to_state == CLAIMED}
    month, regs = await _open(session, ids, plans, actor)
    for reg in regs.values():
        reg.gift = gift
        amount = await cost.share_of(reg, piece.id)
        if amount.total:
            await reg.never(amount, GIFT, month, f"Given as a gift: {gift.item}")
            await _audit(session, reg, "gift", month, gift, amount)


async def back(session: AsyncSession, gift, reason: str, actor: int) -> None:
    """Before the piece is in stock again: what no recorded return has reported yet is undone. A reversal in a recorded
    return stays, and its cost then lies on the piece (``cost.gift_back``)."""
    C = cost.C
    rows = list((await session.execute(select(ItcEntry).where(ItcEntry.cause == GIFT, ItcEntry.status != WITHDRAWN, ItcEntry.id.in_(
        select(C.itc_entry_id).where(C.gift_id == gift.id))).order_by(ItcEntry.id))).scalars())
    if not rows:
        return
    month, regs = await _open(session, [e.document_id for e in rows], {e.period for e in rows if e.status == PLANNED}, actor)
    for reg in regs.values():
        reg.gift = gift
        there = (await cost.standing(session, reg.doc.id)).get(cost.Key(cost.AT_PIECE, gift.product_id), {}).get((AT_GIFT, gift.id), 0)
        for e in [x for x in reg.entries if x.id in {r.id for r in rows}]:
            amount = Tax.of(e)
            if e.status == PLANNED:
                await reg.withdraw(e)
            elif e.to_state == BLOCKED and amount.total <= there and amount.within(reg.balance.now[BLOCKED]):
                await reg.unblock(amount, month, reason)
            else:
                continue
            there -= amount.total
            await _audit(session, reg, "gift_back", month, gift, amount)
