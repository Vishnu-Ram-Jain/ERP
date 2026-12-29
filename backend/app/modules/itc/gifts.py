"""The GST of a silver piece given away can never be claimed (CGST Act s.17(5)(h)): its share of the purchase GST is
blocked, or given back for good when it was claimed already, and becomes a cost of the gift (``itc.cost``). The same law and the
same steps apply to goods lost on the way to another branch (``transfers.loss``)."""
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.service import record_audit
from app.common.dates import business_today
from app.modules.gst import periods
from app.modules.inventory.models import Product
from app.modules.itc import cost, engine
from app.modules.itc.amounts import Tax
from app.modules.itc.models import (
    AT_GIFT,
    AT_LOST,
    AT_PIECE,
    BLOCKED,
    CLAIMED,
    ELIGIBLE,
    GIFT,
    LOST_GOODS,
    PLANNED,
    WITHDRAWN,
    ItcEntry,
)
from app.modules.itc.register import ENTITY


@dataclass(frozen=True)
class About:
    """The goods whose GST is gone, and the gift or the loss they went with."""
    key: cost.Key
    where: cost.Where
    item: str

    @property
    def cause(self) -> str:
        return GIFT if self.where[0] == AT_GIFT else LOST_GOODS

    @property
    def reference(self) -> dict:
        return {"gift_id" if self.cause == GIFT else "transfer_event_id": self.where[1], "item": self.item}


def _gift(gift) -> About:
    return About(cost.Key(AT_PIECE, gift.product_id), (AT_GIFT, gift.id), gift.item)


def lost(event_id: int, product_id: int | None, item: str) -> About:
    """``product_id``: None for untagged goods."""
    return About(cost.Key(AT_PIECE, product_id) if product_id else cost.Key(AT_LOST, event_id), (AT_LOST, event_id), item)


async def _open(session: AsyncSession, ids: list[int], also: set[str], actor: int) -> tuple[str, dict[int, engine.Register]]:
    """Lock the month the change is reported in and those of the plans it touches, then the documents."""
    month = await engine.open_month(session, periods.month_of(business_today()))
    for p in sorted(also | {month}):
        await engine.lock_unfiled(session, p)
    return month, await engine.opened(session, ids, actor)


async def _audit(session: AsyncSession, reg: engine.Register, action: str, month: str, about: About, amount: Tax) -> None:
    await record_audit(session, actor_user_id=reg.actor, action=action, entity_type=ENTITY, entity_id=reg.doc.id,
                       after={"doc_no": reg.doc.doc_no, "source": reg.doc.source_ref, "period": month, **about.reference,
                              **amount.text()})


async def given(session: AsyncSession, gift, piece: Product, actor: int) -> None:
    await gone(session, _gift(gift), await cost.documents_of(session, piece), f"Given as a gift: {gift.item}", actor)


async def gone(session: AsyncSession, about: About, ids: list[int], reason: str, actor: int) -> None:
    """After the goods left stock. ``ids``: the credit records of their GST. The caller holds their purchase."""
    if not ids:                                        # bought before the register started, or without GST
        return
    plans = {e.period for rows in (await engine.entries_of(session, ids)).values() for e in rows
             if e.status == PLANNED and e.from_state == ELIGIBLE and e.to_state == CLAIMED}
    month, regs = await _open(session, ids, plans, actor)
    for reg in regs.values():
        reg.about = about
        amount = await cost.share_of(reg, about.key)
        if amount.total:
            await reg.never(amount, about.cause, month, reason)
            await _audit(session, reg, about.cause, month, about, amount)


async def back(session: AsyncSession, gift, reason: str, actor: int) -> None:
    await back_again(session, _gift(gift), reason, actor)


async def back_again(session: AsyncSession, about: About, reason: str, actor: int) -> None:
    """Before the goods are in stock or on the way again: what no recorded return has reported yet is undone. A reversal in a
    recorded return stays, and its cost then lies on the goods (``cost.gift_back``, ``cost.found_piece``)."""
    C = cost.C
    mine = C.gift_id if about.cause == GIFT else C.transfer_event_id
    rows = list((await session.execute(select(ItcEntry).where(ItcEntry.cause == about.cause, ItcEntry.status != WITHDRAWN, ItcEntry.id.in_(
        select(C.itc_entry_id).where(mine == about.where[1]))).order_by(ItcEntry.id))).scalars())
    if not rows:
        return
    month, regs = await _open(session, [e.document_id for e in rows], {e.period for e in rows if e.status == PLANNED}, actor)
    for reg in regs.values():
        reg.about = about
        there = (await cost.standing(session, reg.doc.id)).get(about.key, {}).get(about.where, 0)
        for e in [x for x in reg.entries if x.id in {r.id for r in rows}]:
            amount = Tax.of(e)
            if e.status == PLANNED:
                await reg.withdraw(e)
            elif e.to_state == BLOCKED and amount.total <= there and amount.within(reg.balance.now[BLOCKED]):
                await reg.unblock(amount, month, reason)
            else:
                continue
            there -= amount.total
            await _audit(session, reg, f"{about.cause}_back", month, about, amount)
