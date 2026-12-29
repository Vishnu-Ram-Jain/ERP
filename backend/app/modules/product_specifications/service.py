"""The specifications a piece can be given (owner 2026-12-29)."""
from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.product_specifications.models import ProductSpecification as Spec


async def fitting(session: AsyncSession, product_type_id: int | None, category_id: int | None, subcategory_id: int | None) -> list[Spec]:
    """The active entries for a piece. The narrowest group an entry names decides: its subcategory, else its category, else its
    product type; an entry that names none fits every piece."""
    no_sub, no_cat = Spec.subcategory_id.is_(None), Spec.category_id.is_(None)
    fits = or_(Spec.subcategory_id == subcategory_id, and_(no_sub, Spec.category_id == category_id),
               and_(no_sub, no_cat, or_(Spec.product_type_id.is_(None), Spec.product_type_id == product_type_id)))
    return list((await session.execute(select(Spec).where(Spec.is_deleted.is_(False), Spec.is_active.is_(True), fits)
                                       .order_by(Spec.name, Spec.value, Spec.id))).unique().scalars())


async def not_on_the_list(session: AsyncSession, wanted: list[dict], saved: list[dict], piece: dict) -> str | None:
    """Why the specifications of a piece cannot be saved. What the piece already has stays, whatever became of the entry."""
    new = [s for s in wanted if s not in saved]
    if not new:
        return None
    known = {(s.name, s.value) for s in await fitting(session, piece["product_type_id"], piece["category_id"], piece["subcategory_id"])}
    wrong = [s for s in new if (s["name"], s["value"]) not in known]
    return (f"{wrong[0]['name'] or 'An empty specification'} is not in the list for this item. Add it under "
            "Products → Master Data → Specifications first.") if wrong else None
