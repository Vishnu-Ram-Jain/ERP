"""The codes a product category can point to, and the code a piece is billed with.

The list itself is Settings → GST → Codes and rates; a new goods code gets its row here at the same time (``link``). A code
is never renamed or deleted: a wrong one is replaced by the right one (``correct``), an unused one is switched off.
"""
from collections.abc import Iterable

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.service import record_audit
from app.common.dates import business_today
from app.core.exceptions import ConflictError, NotFoundError
from app.modules.gst.models import GstRate
from app.modules.gst.reference import SILVER_CODES
from app.modules.gst.service import lock_branch, values, within
from app.modules.hsn_codes.models import HsnCode
from app.modules.product_categories.models import ProductCategory


async def get(session: AsyncSession, hsn_id: int) -> HsnCode:
    row = (await session.execute(select(HsnCode).where(HsnCode.id == hsn_id, HsnCode.is_deleted.is_(False))
                                 .execution_options(populate_existing=True))).scalar_one_or_none()
    if row is None:
        raise NotFoundError("HSN code not found")
    return row


async def listing(session: AsyncSession) -> list[dict]:
    """Every code with its description, unit and GST rate of today, and the categories that use it."""
    today = business_today()
    rates = {r.code: r for r in (await session.execute(select(GstRate).where(
        GstRate.variant == "", *within(GstRate, today)))).scalars()}
    used: dict[int, list[str]] = {}
    for i, name in (await session.execute(select(ProductCategory.hsn_id, ProductCategory.name).where(
            ProductCategory.hsn_id.is_not(None), ProductCategory.is_deleted.is_(False)).order_by(ProductCategory.name))).all():
        used.setdefault(i, []).append(name)
    return [{"id": r.id, "hsn_code": r.hsn_code, "is_active": r.is_active, "note": r.note, "categories": used.get(r.id, []),
             "hsn_name": rates[r.hsn_code].description if r.hsn_code in rates else r.hsn_name,
             "unit_code": rates[r.hsn_code].unit_code if r.hsn_code in rates else "",
             "gst_rate": rates[r.hsn_code].rate if r.hsn_code in rates else None}
            for r in (await session.execute(select(HsnCode).where(HsnCode.is_deleted.is_(False))
                                            .order_by(HsnCode.is_active.desc(), HsnCode.hsn_code))).scalars()]


async def category_using(session: AsyncSession, hsn_id: int) -> str | None:
    return (await session.execute(select(ProductCategory.name).where(
        ProductCategory.hsn_id == hsn_id, ProductCategory.is_deleted.is_(False)).limit(1))).scalar_one_or_none()


async def set_active(session: AsyncSession, hsn_id: int, on: bool, reason: str, actor: int) -> None:
    """Switch an unused code off, or on again. Its records and its rates stay."""
    await lock_branch(session)
    row = await get(session, hsn_id)
    if row.is_active == on:
        raise ConflictError(f"{row.hsn_code} is already switched {'on' if on else 'off'}.")
    if not on and row.hsn_code in SILVER_CODES:
        raise ConflictError(f"{row.hsn_code} is the code of silver given to or received from dealers, so it stays on.")
    if not on and (category := await category_using(session, hsn_id)):
        raise ConflictError(f"{row.hsn_code} is the code of the category {category}. Use Change code first.")
    if on and (await session.execute(select(HsnCode.id).where(HsnCode.hsn_code == row.hsn_code, HsnCode.is_active.is_(True),
                                                              HsnCode.is_deleted.is_(False)))).first():
        raise ConflictError(f"{row.hsn_code} is already in the list.")
    before = values(row)
    row.is_active, row.note, row.updated_by = on, "" if on else reason[:200], actor
    await session.flush()
    await record_audit(session, actor_user_id=actor, action="update", entity_type="hsn_code", entity_id=row.id,
                       before=before, after={**values(row), "reason": reason})
    await session.commit()


async def for_pieces(session: AsyncSession, pieces: Iterable) -> dict[int, str]:
    """Product id -> the HSN code of its category, which it is billed with; "" when there is none."""
    pieces = list(pieces)
    cats = {p.category_id for p in pieces if p.category_id}
    codes = dict((await session.execute(select(ProductCategory.id, HsnCode.hsn_code).join(HsnCode, HsnCode.id == ProductCategory.hsn_id)
                                        .where(ProductCategory.id.in_(cats), HsnCode.is_active.is_(True),
                                               HsnCode.is_deleted.is_(False)))).all()) if cats else {}
    return {p.id: codes.get(p.category_id, "") for p in pieces}
