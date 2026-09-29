"""Business logic for product/silver rates (grouped by Product Type)."""
import datetime as dt

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.service import record_audit
from app.core.exceptions import NotFoundError
from app.modules.metal_rates.models import DailyRate, Purity
from app.modules.metal_rates.schemas import DailyRateRow, SetRateItem
from app.modules.product_types.models import ProductType

_EXTRA = ["online_rate", "exchange_rate", "self_exchange_rate", "cash_rate", "self_cash_rate"]


async def list_groups(session: AsyncSession) -> list[ProductType]:
    """Product types that have at least one active purity (Silver, Silver Articles)."""
    type_ids = (
        await session.execute(
            select(Purity.product_type_id)
            .where(Purity.is_deleted.is_(False), Purity.is_active.is_(True))
            .distinct()
        )
    ).scalars().all()
    if not type_ids:
        return []
    rows = (
        await session.execute(
            select(ProductType)
            .where(ProductType.id.in_(type_ids), ProductType.is_deleted.is_(False))
            .order_by(ProductType.order_no, ProductType.name)
        )
    ).scalars().all()
    return list(rows)


async def _active_purities(session: AsyncSession) -> list[Purity]:
    return (
        (
            await session.execute(
                select(Purity)
                .join(ProductType, Purity.product_type_id == ProductType.id)
                .where(
                    Purity.is_deleted.is_(False),
                    Purity.is_active.is_(True),
                    ProductType.is_deleted.is_(False),
                    ProductType.is_active.is_(True),
                )
                .order_by(ProductType.order_no, Purity.sort_order, Purity.value.desc())
            )
        )
        .scalars()
        .all()
    )


async def get_purities_grouped(session: AsyncSession):
    """[{id,name,purities:[...]}] for the rate-entry screen, grouped by product type."""
    purities = await _active_purities(session)
    groups: dict[int, dict] = {}
    for p in purities:
        g = groups.setdefault(
            p.product_type_id,
            {"id": p.product_type_id, "name": p.product_type.name, "sort_order": p.product_type.order_no, "purities": []},
        )
        g["purities"].append(p)
    return list(groups.values())


async def get_daily_rates(session: AsyncSession, on_date: dt.date) -> list[DailyRateRow]:
    purities = await _active_purities(session)
    existing = (
        (await session.execute(select(DailyRate).where(DailyRate.rate_date == on_date)))
        .scalars()
        .all()
    )
    by_purity = {r.purity_id: r for r in existing}

    rows: list[DailyRateRow] = []
    for p in purities:
        rate = by_purity.get(p.id)
        rows.append(
            DailyRateRow(
                rate_group_id=p.product_type_id,
                group_name=p.product_type.name,
                purity_id=p.id,
                purity_value=p.value,
                purity_label=p.label,
                rate_date=on_date,
                rate_per_gram=rate.rate_per_gram if rate else None,
                unit=rate.unit if rate else "1/gm",
                online_rate=rate.online_rate if rate else None,
                exchange_rate=rate.exchange_rate if rate else None,
                self_exchange_rate=rate.self_exchange_rate if rate else None,
                cash_rate=rate.cash_rate if rate else None,
                self_cash_rate=rate.self_cash_rate if rate else None,
            )
        )
    return rows


async def set_daily_rates(
    session: AsyncSession,
    on_date: dt.date,
    items: list[SetRateItem],
    actor_user_id: int,
) -> list[DailyRateRow]:
    valid_purity_ids = {p.id for p in await _active_purities(session)}

    for item in items:
        if item.purity_id not in valid_purity_ids:
            raise NotFoundError(f"Purity {item.purity_id} not found or inactive")

        row = (
            await session.execute(
                select(DailyRate).where(
                    DailyRate.purity_id == item.purity_id,
                    DailyRate.rate_date == on_date,
                )
            )
        ).scalar_one_or_none()

        # Extra rate columns default to the base per-gram rate when unspecified.
        extras = {
            f: (getattr(item, f) if getattr(item, f) is not None else item.rate_per_gram)
            for f in _EXTRA
        }

        if row is None:
            row = DailyRate(
                purity_id=item.purity_id, rate_date=on_date,
                rate_per_gram=item.rate_per_gram, unit=item.unit,
                created_by=actor_user_id, updated_by=actor_user_id, **extras,
            )
            session.add(row)
            await record_audit(
                session, actor_user_id=actor_user_id, action="create",
                entity_type="daily_rate", entity_id=item.purity_id,
                after={"date": on_date.isoformat(), "rate_per_gram": str(item.rate_per_gram)},
            )
        else:
            before = {"rate_per_gram": str(row.rate_per_gram)}
            row.rate_per_gram = item.rate_per_gram
            row.unit = item.unit
            for f, v in extras.items():
                setattr(row, f, v)
            row.updated_by = actor_user_id
            await record_audit(
                session, actor_user_id=actor_user_id, action="update",
                entity_type="daily_rate", entity_id=item.purity_id, before=before,
                after={"date": on_date.isoformat(), "rate_per_gram": str(item.rate_per_gram)},
            )

    await session.commit()
    return await get_daily_rates(session, on_date)


async def list_purities(session: AsyncSession) -> list[Purity]:
    return list(
        (
            await session.execute(
                select(Purity)
                .join(ProductType, Purity.product_type_id == ProductType.id)
                .where(Purity.is_deleted.is_(False))
                .order_by(ProductType.order_no, Purity.sort_order, Purity.value.desc())
            )
        )
        .scalars()
        .all()
    )


async def create_purity(session: AsyncSession, product_type_id: int, value, label: str):
    exists = (
        await session.execute(
            select(Purity).where(
                Purity.product_type_id == product_type_id,
                Purity.value == value,
                Purity.is_deleted.is_(False),
            )
        )
    ).scalar_one_or_none()
    if exists is not None:
        from app.core.exceptions import ConflictError

        raise ConflictError("This purity already exists for the selected type")
    purity = Purity(
        product_type_id=product_type_id, value=value, label=label or str(value)
    )
    session.add(purity)
    await session.commit()
    await session.refresh(purity)
    return purity


async def update_purity(session: AsyncSession, purity_id: int, product_type_id, value, label, is_active):
    purity = (
        await session.execute(
            select(Purity).where(Purity.id == purity_id, Purity.is_deleted.is_(False))
        )
    ).scalar_one_or_none()
    if purity is None:
        raise NotFoundError("Purity not found")
    purity.product_type_id = product_type_id
    purity.value = value
    purity.label = label or str(value)
    purity.is_active = is_active
    await session.commit()
    await session.refresh(purity)
    return purity


async def get_history(
    session: AsyncSession,
    purity_id: int,
    date_from: dt.date | None,
    date_to: dt.date | None,
) -> list[DailyRate]:
    purity = (
        await session.execute(select(Purity).where(Purity.id == purity_id))
    ).scalar_one_or_none()
    if purity is None:
        raise NotFoundError("Purity not found")

    stmt = select(DailyRate).where(DailyRate.purity_id == purity_id)
    if date_from:
        stmt = stmt.where(DailyRate.rate_date >= date_from)
    if date_to:
        stmt = stmt.where(DailyRate.rate_date <= date_to)
    stmt = stmt.order_by(DailyRate.rate_date.desc())
    return list((await session.execute(stmt)).scalars().all())
