"""Dealer business logic."""
import datetime as dt
from decimal import Decimal

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.service import record_audit
from app.common import party_gst
from app.common.locking import lock_row
from app.common.dates import business_today
from app.common.money import money
from app.common.list_query import ListParams, apply_list_query, ilike, name_of, paginate
from app.core.exceptions import ConflictError, NotFoundError, ValidationError
from app.modules.dealer_transactions import guards as dt_guards
from app.modules.dealers import gst as dealer_gst, ledger
from app.modules.dealers.code_gen import build_dealer_unique_id, next_dealer_sequence
from app.modules.dealers.models import Dealer
from app.modules.dealers.schemas import (
    DealerCreate,
    DealerPageTotals,
    DealerTotals,
    DealerUpdate,
)

_SCALAR_FIELDS = [
    "name", "short_code", "type_id", "metal_type_id", "country_code",
    "contact_number", "email", "landline", "credit_value", "debit_value",
    "credit_metal", "debit_metal", "min_credit_value", "max_credit_value",
    "min_debit_value", "max_debit_value", "dealer_tax", "smith_tax",
    "address1", "address2", "landmark", "pincode", "country", "state",
    "district", "taluk", "latitude", "longitude", "digi_pincode",
    "description", "proof_type_id", "id_proof_number",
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


def _list_sorts() -> dict:
    """Sort-only keys of the Dealer List (owner 2026-12-20): linked names, and the Current Balance as the
    list shows it (master opening Credit - Debit + every ledger entry)."""
    from app.modules.lookups.models import LookupItem
    from app.modules.product_types.models import ProductType

    E = ledger.DealerLedgerEntry

    def entries(col):
        return (select(func.coalesce(func.sum(col), 0)).where(E.dealer_id == Dealer.id)
                .correlate(Dealer).scalar_subquery())
    return {
        "type": name_of(LookupItem, "label", Dealer.type_id),
        "metal_type": name_of(ProductType, "name", Dealer.metal_type_id),
        "bill_adjust_type": name_of(LookupItem, "label", Dealer.bill_adjust_type_id),
        "id_proof": Dealer.id_proof_number,
        "balance_value": Dealer.credit_value - Dealer.debit_value + entries(E.value),
        "balance_metal": Dealer.credit_metal - Dealer.debit_metal + entries(E.metal),
    }


async def list_dealers(
    session: AsyncSession,
    params: ListParams,
    *,
    filters: dict[str, str] | None = None,
    type_id: int | None = None,
    metal_type_id: int | None = None,
    date_from: dt.date | None = None,
    date_to: dt.date | None = None,
    city: str | None = None,
    active: bool | None = None,
    dealer_id: int | None = None,
    gst_missing: bool = False,
):
    if date_from and date_to and date_from > date_to:
        raise ValidationError(f"From date ({date_from:%d-%m-%Y}) is after To date ({date_to:%d-%m-%Y})",
                              details={"date_from": "must be on or before To date"})
    stmt = select(Dealer).where(Dealer.is_deleted.is_(False))
    if city and city.strip():
        stmt = stmt.where(or_(ilike(Dealer.district, city), ilike(Dealer.taluk, city)))
    if active is not None:
        stmt = stmt.where(Dealer.is_active.is_(active))
    if dealer_id is not None:
        stmt = stmt.where(Dealer.id == dealer_id)
    if gst_missing:
        stmt = stmt.where(dealer_gst.incomplete_clause())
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
        sorts=_list_sorts(), model=Dealer,
        default_sort=Dealer.enroll_date.desc(),
        tiebreak=Dealer.id,
    )
    result = await paginate(session, stmt, params.page, params.page_size)

    totals = DealerPageTotals(
        count=len(result.items),
        credit_value=sum((d.credit_value for d in result.items), Decimal("0")),
        debit_value=sum((d.debit_value for d in result.items), Decimal("0")),
        credit_metal=sum((d.credit_metal for d in result.items), Decimal("0")),
        debit_metal=sum((d.debit_metal for d in result.items), Decimal("0")),
    )
    # Current Balance of the page's dealers: one grouped ledger query (ERP-DEV-011).
    balances = await ledger.balances_for(session, result.items)
    # Totals over every dealer matching the filters (ERP-DEV-011/012): aggregated in SQL.
    ids = stmt.with_only_columns(Dealer.id).order_by(None).subquery()
    count, cv, dv, cm, dm = (await session.execute(
        select(func.count(), func.coalesce(func.sum(Dealer.credit_value), 0),
               func.coalesce(func.sum(Dealer.debit_value), 0),
               func.coalesce(func.sum(Dealer.credit_metal), 0),
               func.coalesce(func.sum(Dealer.debit_metal), 0))
        .where(Dealer.id.in_(select(ids.c.id))))).one()
    lv, lm = await ledger.ledger_total(session, select(ids.c.id))
    cv, dv, cm, dm = (Decimal(str(x)) for x in (cv, dv, cm, dm))
    all_totals = DealerTotals(
        count=count, credit_value=cv, debit_value=dv, credit_metal=cm, debit_metal=dm,
        balance_value=cv - dv + lv, balance_metal=cm - dm + lm,
    )
    return result.items, result.total, totals, balances, all_totals


async def dealer_balance(session: AsyncSession, dealer: Dealer) -> ledger.Balance:
    return await ledger.balance(session, dealer)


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
        enroll_date=data.enroll_date or business_today(),
        **{f: getattr(data, f) for f in _SCALAR_FIELDS},
    )
    gst = party_gst.apply(dealer, data, gstin_field="gstin_number", is_new=True, type_needs_gstin=False)
    session.add(dealer)
    await session.flush()
    await record_audit(
        session, actor_user_id=actor_user_id, action="create",
        entity_type="dealer", entity_id=dealer.id,
        after={"unique_id": dealer.unique_id, "name": dealer.name, **gst.get("after", {})},
    )
    await session.commit()
    return await get_dealer(session, dealer.id)


async def update_dealer(
    session: AsyncSession, dealer_id: int, data: DealerUpdate, actor_user_id: int
) -> Dealer:
    dealer = await get_dealer(session, dealer_id)
    await _check_short_code_unique(session, data.short_code, exclude_id=dealer.id)
    # ERP-DEV-034 (D-D): the opening balance may not drop below, or change side from,
    # what active Dealer Transactions have settled. Dealer lock first, as settlements take it.
    await lock_row(session, Dealer, dealer.id, "updated_at")
    await dt_guards.guard_opening_change(
        session, dealer, money(data.credit_value) - money(data.debit_value),
        Decimal(data.credit_metal or 0) - Decimal(data.debit_metal or 0))
    gst = party_gst.apply(dealer, data, gstin_field="gstin_number", is_new=False, type_needs_gstin=False)
    for f in _SCALAR_FIELDS:
        setattr(dealer, f, getattr(data, f))
    if data.enroll_date is not None:
        dealer.enroll_date = data.enroll_date
    dealer.updated_by = actor_user_id
    await record_audit(
        session, actor_user_id=actor_user_id, action="update",
        entity_type="dealer", entity_id=dealer.id, **gst,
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
