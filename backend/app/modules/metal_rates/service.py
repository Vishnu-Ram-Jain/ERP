"""Business logic for product/silver rates (grouped by Product Type).

Daily rates: the administrator enters ONE rate per day — silver of 99.9 purity, per
gram (the base rate). Every other active purity's rate is calculated from it here,
centrally, and stored in the same per-purity ``daily_rates`` rows every consumer
already reads. Those rows are that day's rate record: changing the base rate of one
date recalculates only that date, never an earlier day, and nothing here touches
purchases or other transactions (they keep their own rate snapshots).
"""
import datetime as dt
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.service import record_audit
from app.common.dates import business_today
from app.common.locking import lock_row
from app.core.exceptions import NotFoundError, ValidationError
from app.modules.metal_rates.models import DailyRate, Purity
from app.modules.metal_rates.schemas import DailyRateRow
from app.modules.product_types.models import ProductType

_EXTRA = ["online_rate", "exchange_rate", "self_exchange_rate", "cash_rate", "self_cash_rate"]

# The purity whose rate is entered by hand; all other rates derive from it.
BASE_PURITY = Decimal("99.9")
# Stored per-gram rates have two decimals (NUMERIC(14, 2)). A calculated rate is rounded
# to that precision, half up (e.g. 250.10 x 65% = 162.565 -> 162.57).
_RATE_Q = Decimal("0.01")
_RATE_ROUNDING = ROUND_HALF_UP
# Column rewritten with its own value to take the database write lock (see set_base_rate).
_LOCK_COLUMN = "updated_at"


def is_base_purity(value) -> bool:
    return Decimal(value) == BASE_PURITY


def derive_rate(base_rate: Decimal, purity_value) -> Decimal:
    """Per-gram rate of a purity from the 99.9 base rate.

    99.9 purity is exactly the entered base rate (NOT base x 0.999); any other purity
    is base x purity / 100, rounded to the stored two decimals.
    """
    base = Decimal(base_rate).quantize(_RATE_Q, rounding=_RATE_ROUNDING)
    if is_base_purity(purity_value):
        return base
    return (base * Decimal(purity_value) / Decimal(100)).quantize(_RATE_Q, rounding=_RATE_ROUNDING)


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
                .execution_options(populate_existing=True)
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


def _row(p: Purity, on_date: dt.date, rate: DailyRate | None = None, value: Decimal | None = None) -> DailyRateRow:
    per_gram = rate.rate_per_gram if rate is not None else value
    return DailyRateRow(
        rate_group_id=p.product_type_id,
        group_name=p.product_type.name,
        purity_id=p.id,
        purity_value=p.value,
        purity_label=p.label,
        rate_date=on_date,
        rate_per_gram=per_gram,
        unit=rate.unit if rate is not None else "1/gm",
        **{f: (getattr(rate, f) if rate is not None else value) for f in _EXTRA},
        is_base=is_base_purity(p.value),
    )


async def _rows_for_date(session: AsyncSession, on_date: dt.date) -> dict[int, DailyRate]:
    """The stored rate rows of one date, by purity id."""
    rows = (
        await session.execute(
            select(DailyRate)
            .where(DailyRate.rate_date == on_date)
            .execution_options(populate_existing=True)
        )
    ).scalars()
    return {r.purity_id: r for r in rows}


async def get_daily_rates(session: AsyncSession, on_date: dt.date) -> list[DailyRateRow]:
    purities = await _active_purities(session)
    by_purity = await _rows_for_date(session, on_date)
    return [_row(p, on_date, by_purity.get(p.id)) for p in purities]


async def preview_rates(session: AsyncSession, base_rate: Decimal, on_date: dt.date) -> list[DailyRateRow]:
    """The rates a base rate WOULD produce for every active purity (nothing is saved)."""
    return [_row(p, on_date, value=derive_rate(base_rate, p.value)) for p in await _active_purities(session)]


async def _base_purities(session: AsyncSession) -> list[Purity]:
    anchors = [p for p in await _active_purities(session) if is_base_purity(p.value)]
    if not anchors:
        raise ValidationError(
            "No active 99.9 purity is configured. Add or activate the 99.9 purity "
            "(Products → Meta Data → Purity) before setting the silver rate."
        )
    return anchors


async def _apply_base_rate(
    session: AsyncSession, on_date: dt.date, base_rate: Decimal, actor_user_id: int | None
) -> dict[str, str]:
    """Write every active purity's rate for ``on_date`` from ``base_rate``.

    The caller holds the base-purity lock. Rows are updated in place (one per purity
    and date, enforced by uq_daily_rate_purity_date), never deleted and recreated.
    """
    purities = await _active_purities(session)
    existing = await _rows_for_date(session, on_date)
    written: dict[str, str] = {}
    for p in purities:
        rate = derive_rate(base_rate, p.value)
        values = {"rate_per_gram": rate, "unit": "1/gm", **{f: rate for f in _EXTRA}}
        row = existing.get(p.id)
        if row is None:
            session.add(DailyRate(
                purity_id=p.id, rate_date=on_date,
                created_by=actor_user_id, updated_by=actor_user_id, **values,
            ))
        else:
            for k, v in values.items():
                setattr(row, k, v)
            row.updated_by = actor_user_id
        written[f"{p.product_type.name} {p.label}"] = str(rate)
    return written


async def set_base_rate(
    session: AsyncSession, on_date: dt.date, base_rate: Decimal, actor_user_id: int
) -> list[DailyRateRow]:
    """Save the day's 99.9 base rate and calculate every other purity from it."""
    anchors = await _base_purities(session)
    # Serialise concurrent saves (double clicks, two admins, separate workers): the
    # second one waits, then reads the first one's rows and updates them instead of
    # inserting again. The lock is a true no-op write on the 99.9 purity master row:
    #   UPDATE purities SET updated_at=purities.updated_at WHERE purities.id = ?
    # Setting updated_at explicitly suppresses its ORM ``onupdate``, so the purity
    # configuration is not marked as modified by a rate save.
    for a in anchors:
        await lock_row(session, Purity, a.id, _LOCK_COLUMN)
    anchors = await _base_purities(session)  # re-read after the lock
    before = (
        await session.execute(
            select(DailyRate.rate_per_gram).where(
                DailyRate.purity_id == anchors[0].id, DailyRate.rate_date == on_date
            )
        )
    ).scalar_one_or_none()
    written = await _apply_base_rate(session, on_date, base_rate, actor_user_id)
    await record_audit(
        session, actor_user_id=actor_user_id, action="set_base_rate",
        entity_type="daily_rate", entity_id=None,
        before={"date": on_date.isoformat(), "base_rate": str(before)} if before is not None else None,
        after={"date": on_date.isoformat(), "base_rate": str(derive_rate(base_rate, BASE_PURITY)),
               "rates": written},
    )
    await session.commit()
    return await get_daily_rates(session, on_date)


async def _rederive_today(session: AsyncSession, actor_user_id: int | None, reason: str) -> None:
    """After a purity is added or changed: if today's base rate is already set, bring
    today's calculated rates in line with the new purity configuration. Earlier days
    are never touched (they are that day's rate record). Caller commits."""
    today = business_today()
    anchors = [p for p in await _active_purities(session) if is_base_purity(p.value)]
    if not anchors:
        return
    for a in anchors:
        await lock_row(session, Purity, a.id, _LOCK_COLUMN)
    base = (
        await session.execute(
            select(DailyRate.rate_per_gram).where(
                DailyRate.purity_id == anchors[0].id, DailyRate.rate_date == today
            )
        )
    ).scalar_one_or_none()
    if base is None:
        return
    written = await _apply_base_rate(session, today, Decimal(base), actor_user_id)
    await record_audit(
        session, actor_user_id=actor_user_id, action="rederive_rates",
        entity_type="daily_rate", entity_id=None,
        after={"date": today.isoformat(), "base_rate": str(base), "rates": written, "reason": reason},
    )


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


async def create_purity(
    session: AsyncSession, product_type_id: int, value, label: str, actor_user_id: int | None = None
):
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
    await session.flush()
    await _rederive_today(session, actor_user_id, f"purity {purity.label} added")
    await session.commit()
    await session.refresh(purity)
    return purity


async def update_purity(
    session: AsyncSession, purity_id: int, product_type_id, value, label, is_active,
    actor_user_id: int | None = None,
):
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
    await session.flush()
    await _rederive_today(session, actor_user_id, f"purity {purity.label} changed")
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
