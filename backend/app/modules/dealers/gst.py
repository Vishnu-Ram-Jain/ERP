"""Which dealers miss GST details (GST Phase 1A). A dealer is complete with a registration type, a State and, unless it is a
confirmed unregistered dealer, a GSTIN. Nothing is ever blocked by it: a purchase saves with a warning."""
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.dealers.models import UNREGISTERED, Dealer
from app.modules.gst.schemas import MissingRow


def incomplete_clause():
    """The same rule as ``Dealer.gst_missing``, in SQL (the dealer list's filter)."""
    blank = or_(Dealer.gstin_number.is_(None), Dealer.gstin_number == "")
    return or_(Dealer.gst_reg_type.is_(None), Dealer.state_code.is_(None), (Dealer.gst_reg_type != UNREGISTERED) & blank)


async def incomplete(session: AsyncSession) -> list[MissingRow]:
    rows = (await session.execute(select(Dealer).where(Dealer.is_deleted.is_(False), Dealer.is_active.is_(True), incomplete_clause())
                                  .order_by(Dealer.name))).unique().scalars()
    return [MissingRow(id=d.id, name=f"{d.name} ({d.short_code})", missing=d.gst_missing) for d in rows]
