"""The rules of the HSN Code master, and the code a piece is billed with (GST Phase 1A).

A new code must be in the GST rate reference (Settings → GST). A code used by a purchase line or a category keeps its
number and is never deleted: it is switched off. Changes are audited.
"""
from collections.abc import Iterable

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.service import record_audit
from app.common.crud import soft_delete_row
from app.core.exceptions import ConflictError, NotFoundError, ValidationError
from app.modules.gst.service import known_code, lock_branch, values
from app.modules.hsn_codes.models import HsnCode
from app.modules.product_categories.models import ProductCategory


async def get(session: AsyncSession, hsn_id: int) -> HsnCode:
    row = (await session.execute(select(HsnCode).where(HsnCode.id == hsn_id, HsnCode.is_deleted.is_(False))
                                 .execution_options(populate_existing=True))).unique().scalar_one_or_none()
    if row is None:
        raise NotFoundError("HSN code not found")
    return row


async def _category_using(session: AsyncSession, hsn_id: int) -> str | None:
    return (await session.execute(select(ProductCategory.name).where(
        ProductCategory.hsn_id == hsn_id, ProductCategory.is_deleted.is_(False)).limit(1))).scalar_one_or_none()


async def _on_purchase(session: AsyncSession, hsn_id: int) -> bool:
    from app.modules.purchases.models import PurchaseItem

    return (await session.execute(select(PurchaseItem.id).where(PurchaseItem.hsn_id == hsn_id).limit(1))).first() is not None


async def _check_code(session: AsyncSession, code: str) -> None:
    if not await known_code(session, code):
        raise ValidationError(f"{code} is not in the GST codes. Add it under Settings → GST → Codes and rates first.",
                              details={"field_errors": {"hsn_code": "not in the GST codes"}})


async def create(session: AsyncSession, data: dict, actor: int) -> HsnCode:
    await lock_branch(session)
    await _check_code(session, data["hsn_code"])
    row = HsnCode(**data, created_by=actor, updated_by=actor)
    session.add(row)
    await session.flush()
    await record_audit(session, actor_user_id=actor, action="create", entity_type="hsn_code", entity_id=row.id, after=values(row))
    await session.commit()
    return await get(session, row.id)


async def update(session: AsyncSession, hsn_id: int, data: dict, actor: int) -> HsnCode:
    await lock_branch(session)
    row = await get(session, hsn_id)
    category = await _category_using(session, hsn_id)
    if data.get("hsn_code", row.hsn_code) != row.hsn_code:
        if category or await _on_purchase(session, hsn_id):
            raise ConflictError(f"{row.hsn_code} is in use, so the code itself cannot change. Add a new code instead.",
                                details={"field_errors": {"hsn_code": "in use"}})
        await _check_code(session, data["hsn_code"])
    if row.is_active and data.get("is_active") is False and category:
        raise ConflictError(f"{row.hsn_code} is the code of the category {category}. Give that category another code first.")
    before = values(row)
    for k, v in data.items():
        setattr(row, k, v)
    row.updated_by = actor
    await session.flush()
    await record_audit(session, actor_user_id=actor, action="update", entity_type="hsn_code", entity_id=row.id,
                       before=before, after=values(row))
    await session.commit()
    return await get(session, hsn_id)


async def delete(session: AsyncSession, hsn_id: int, actor: int) -> None:
    await lock_branch(session)
    row = await get(session, hsn_id)
    if category := await _category_using(session, hsn_id):
        raise ConflictError(f"{row.hsn_code} is the code of the category {category} and cannot be deleted.")
    if await _on_purchase(session, hsn_id):
        raise ConflictError(f"{row.hsn_code} is used by a purchase and cannot be deleted. Switch it off instead.")
    await record_audit(session, actor_user_id=actor, action="delete", entity_type="hsn_code", entity_id=row.id, before=values(row))
    await soft_delete_row(session, HsnCode, hsn_id)


async def for_pieces(session: AsyncSession, pieces: Iterable) -> dict[int, str]:
    """Product id -> the HSN code it is billed with: its category's own code, otherwise the code of its product type
    (the active "Issue" row, otherwise "Receipt"; lowest id first). "" when there is none."""
    pieces = list(pieces)
    types = {p.product_type_id for p in pieces if p.product_type_id}
    cats = {p.category_id for p in pieces if p.category_id}
    linked = dict((await session.execute(select(ProductCategory.id, ProductCategory.hsn_id).where(
        ProductCategory.id.in_(cats), ProductCategory.hsn_id.is_not(None)))).all()) if cats else {}
    if not types and not linked:
        return {p.id: "" for p in pieces}
    rows = (await session.execute(select(HsnCode).where(
        HsnCode.product_type_id.in_(types) | HsnCode.id.in_(set(linked.values())), HsnCode.is_deleted.is_(False),
        HsnCode.is_active.is_(True)).order_by(HsnCode.id))).unique().scalars().all()
    by_id = {r.id: (r.hsn_code or "").strip() for r in rows}
    by_type: dict[int, str] = {}
    for kind in ("Issue", "Receipt"):
        for r in rows:
            if r.hsn_type == kind and r.product_type_id in types and by_id[r.id]:
                by_type.setdefault(r.product_type_id, by_id[r.id])
    return {p.id: by_id.get(linked[p.category_id], "") if p.category_id in linked else by_type.get(p.product_type_id, "")
            for p in pieces}
