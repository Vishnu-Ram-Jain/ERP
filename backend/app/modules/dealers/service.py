"""Dealer business logic."""
import datetime as dt
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.service import record_audit
from app.common.list_query import ListParams, apply_list_query, paginate
from app.core.exceptions import ConflictError, NotFoundError
from app.modules.dealers.code_gen import build_dealer_unique_id, next_dealer_sequence
from app.modules.dealers.models import Dealer
from app.modules.dealers.schemas import (
    DealerCreate,
    DealerPageTotals,
    DealerUpdate,
)

_SCALAR_FIELDS = [
    "name", "short_code", "type_id", "metal_type_id", "country_code",
    "contact_number", "email", "landline", "credit_value", "debit_value",
    "credit_metal", "debit_metal", "min_credit_value", "max_credit_value",
    "min_debit_value", "max_debit_value", "dealer_tax", "smith_tax",
    "address1", "address2", "landmark", "pincode", "country", "state",
    "district", "taluk", "latitude", "longitude", "digi_pincode",
    "description", "proof_type_id", "id_proof_number", "gstin_number",
    "bill_adjust_type_id", "is_active",
]


async def _check_short_code_unique(
    session: AsyncSession, short_code: str, exclude_id: int | None = None
) -> None:
    # Matches the DB unique constraint, which also covers soft-deleted dealers.
    stmt = select(Dealer.id, Dealer.is_deleted).where(func.lower(Dealer.short_code) == short_code.lower())
    if exclude_id is not None:
        stmt = stmt.where(Dealer.id != exclude_id)
    hit = (await session.execute(stmt)).first()
    if hit is not None:
        extra = " by a deleted dealer" if hit.is_deleted else ""
        raise ConflictError(f"Short code '{short_code}' is already in use{extra}")


async def list_dealers(
    session: AsyncSession,
    params: ListParams,
    *,
    filters: dict[str, str] | None = None,
    type_id: int | None = None,
    metal_type_id: int | None = None,
    date_from: dt.date | None = None,
    date_to: dt.date | None = None,
):
    stmt = select(Dealer).where(Dealer.is_deleted.is_(False))
    if type_id is not None:
        stmt = stmt.where(Dealer.type_id == type_id)
    if metal_type_id is not None:
        stmt = stmt.where(Dealer.metal_type_id == metal_type_id)
    if date_from is not None:
        stmt = stmt.where(Dealer.enroll_date >= date_from)
    if date_to is not None:
        stmt = stmt.where(Dealer.enroll_date <= date_to)

    columns = {
        "name": Dealer.name,
        "short_code": Dealer.short_code,
        "unique_id": Dealer.unique_id,
        "contact_number": Dealer.contact_number,
        "address": Dealer.address1,
        "state": Dealer.state,
        "district": Dealer.district,
        "taluk": Dealer.taluk,
        "enroll_date": Dealer.enroll_date,
    }
    stmt = apply_list_query(
        stmt,
        columns,
        params,
        search_fields=["name", "short_code", "unique_id", "contact_number"],
        filters=filters,
        default_sort=Dealer.enroll_date.desc(),
    )
    result = await paginate(session, stmt, params.page, params.page_size)

    totals = DealerPageTotals(
        count=len(result.items),
        credit_value=sum((d.credit_value for d in result.items), Decimal("0")),
        debit_value=sum((d.debit_value for d in result.items), Decimal("0")),
        credit_metal=sum((d.credit_metal for d in result.items), Decimal("0")),
        debit_metal=sum((d.debit_metal for d in result.items), Decimal("0")),
    )
    return result.items, result.total, totals


async def get_dealer(session: AsyncSession, dealer_id: int) -> Dealer:
    dealer = (
        await session.execute(
            select(Dealer).where(Dealer.id == dealer_id, Dealer.is_deleted.is_(False))
        )
    ).scalar_one_or_none()
    if dealer is None:
        raise NotFoundError("Dealer not found")
    return dealer


async def create_dealer(
    session: AsyncSession, data: DealerCreate, actor_user_id: int
) -> Dealer:
    await _check_short_code_unique(session, data.short_code)
    seq = await next_dealer_sequence(session)
    dealer = Dealer(
        unique_id=build_dealer_unique_id(seq),
        dealer_seq=seq,
        created_by=actor_user_id,
        updated_by=actor_user_id,
        enroll_date=data.enroll_date or dt.date.today(),
        **{f: getattr(data, f) for f in _SCALAR_FIELDS},
    )
    session.add(dealer)
    await session.flush()
    await record_audit(
        session, actor_user_id=actor_user_id, action="create",
        entity_type="dealer", entity_id=dealer.id,
        after={"unique_id": dealer.unique_id, "name": dealer.name},
    )
    await session.commit()
    return await get_dealer(session, dealer.id)


async def update_dealer(
    session: AsyncSession, dealer_id: int, data: DealerUpdate, actor_user_id: int
) -> Dealer:
    dealer = await get_dealer(session, dealer_id)
    await _check_short_code_unique(session, data.short_code, exclude_id=dealer.id)
    for f in _SCALAR_FIELDS:
        setattr(dealer, f, getattr(data, f))
    if data.enroll_date is not None:
        dealer.enroll_date = data.enroll_date
    dealer.updated_by = actor_user_id
    await record_audit(
        session, actor_user_id=actor_user_id, action="update",
        entity_type="dealer", entity_id=dealer.id,
    )
    await session.commit()
    return await get_dealer(session, dealer.id)


async def set_active(
    session: AsyncSession, dealer_id: int, is_active: bool, actor_user_id: int
) -> Dealer:
    dealer = await get_dealer(session, dealer_id)
    dealer.is_active = is_active
    dealer.updated_by = actor_user_id
    await session.commit()
    return await get_dealer(session, dealer.id)


async def delete_dealer(
    session: AsyncSession, dealer_id: int, actor_user_id: int
) -> None:
    dealer = await get_dealer(session, dealer_id)
    dealer.is_deleted = True
    dealer.deleted_at = dt.datetime.now(dt.timezone.utc)
    dealer.updated_by = actor_user_id
    await record_audit(
        session, actor_user_id=actor_user_id, action="delete",
        entity_type="dealer", entity_id=dealer.id,
        before={"unique_id": dealer.unique_id, "name": dealer.name},
    )
    await session.commit()
