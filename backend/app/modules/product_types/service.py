"""Product Type business logic."""
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.service import record_audit
from app.core.exceptions import ConflictError, NotFoundError
from app.modules.product_types.models import ProductType
from app.modules.product_types.schemas import ProductTypeCreate, ProductTypeUpdate


async def list_product_types(
    session: AsyncSession, *, active_only: bool = False
) -> list[ProductType]:
    stmt = select(ProductType).where(ProductType.is_deleted.is_(False))
    if active_only:
        stmt = stmt.where(ProductType.is_active.is_(True))
    stmt = stmt.order_by(ProductType.order_no, ProductType.name, ProductType.id)
    return list((await session.execute(stmt)).scalars().all())


async def get_product_type(session: AsyncSession, pt_id: int) -> ProductType:
    pt = (
        await session.execute(
            select(ProductType).where(
                ProductType.id == pt_id, ProductType.is_deleted.is_(False)
            )
        )
    ).scalar_one_or_none()
    if pt is None:
        raise NotFoundError("Product type not found")
    return pt


async def _check_name_unique(
    session: AsyncSession, name: str, exclude_id: int | None = None
) -> None:
    # Matches the DB unique constraint, which also covers soft-deleted rows.
    stmt = select(ProductType.id).where(func.lower(ProductType.name) == name.lower())
    if exclude_id is not None:
        stmt = stmt.where(ProductType.id != exclude_id)
    if (await session.execute(stmt)).scalar_one_or_none() is not None:
        raise ConflictError(f"Product type '{name}' already exists")


async def create_product_type(
    session: AsyncSession, data: ProductTypeCreate, actor_user_id: int
) -> ProductType:
    await _check_name_unique(session, data.name)
    pt = ProductType(
        name=data.name.strip(),
        description=data.description,
        order_no=data.order_no,
        is_active=data.is_active,
        is_editable=data.is_editable,
        created_by=actor_user_id,
        updated_by=actor_user_id,
    )
    session.add(pt)
    await session.flush()
    await record_audit(
        session, actor_user_id=actor_user_id, action="create",
        entity_type="product_type", entity_id=pt.id, after={"name": pt.name},
    )
    await session.commit()
    return await get_product_type(session, pt.id)


async def update_product_type(
    session: AsyncSession, pt_id: int, data: ProductTypeUpdate, actor_user_id: int
) -> ProductType:
    pt = await get_product_type(session, pt_id)
    await _check_name_unique(session, data.name, exclude_id=pt.id)
    pt.name = data.name.strip()
    pt.description = data.description
    pt.order_no = data.order_no
    pt.is_active = data.is_active
    pt.is_editable = data.is_editable
    pt.updated_by = actor_user_id
    await record_audit(
        session, actor_user_id=actor_user_id, action="update",
        entity_type="product_type", entity_id=pt.id,
    )
    await session.commit()
    return await get_product_type(session, pt.id)


async def delete_product_type(
    session: AsyncSession, pt_id: int, actor_user_id: int
) -> None:
    import datetime as dt

    pt = await get_product_type(session, pt_id)
    pt.is_deleted = True
    pt.deleted_at = dt.datetime.now(dt.timezone.utc)
    pt.updated_by = actor_user_id
    await record_audit(
        session, actor_user_id=actor_user_id, action="delete",
        entity_type="product_type", entity_id=pt.id, before={"name": pt.name},
    )
    await session.commit()
