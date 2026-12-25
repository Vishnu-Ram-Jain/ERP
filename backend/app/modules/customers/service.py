"""Customer business logic."""
import datetime as dt

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.audit.service import record_audit
from app.common import party_gst
from app.common.list_query import ListParams, apply_list_query, name_of, paginate, user_name_of
from app.common.dates import business_today
from app.core.exceptions import ConflictError, NotFoundError
from app.modules.customers import financials
from app.modules.customers.code_gen import build_customer_code, next_customer_sequence
from app.modules.customers.mobile import normalise_mobile
from app.modules.customers.models import Customer
from app.modules.customers.schemas import (
    CustomerCreate,
    CustomerListRow,
    CustomerUpdate,
)
from app.modules.lookups.models import LookupItem
from app.rbac.models import User

_SCALAR_FIELDS = [
    "name", "mobile", "email", "customer_type_id", "is_chit_customer",
    "address", "pincode", "city", "state", "district", "home_country",
    "id_proof", "dob", "anniversary_date", "religion_id", "crm_status_id",
    "is_active", "enquiry_source_id", "enroll_date", "referred_by_id",
    "referrer_name", "referrer_mobile", "referral_count", "referral_points",
    "referral_value",
]


async def _created_by_names(
    session: AsyncSession, customers: list[Customer]
) -> dict[int, str]:
    ids = {c.created_by for c in customers if c.created_by}
    if not ids:
        return {}
    rows = (
        await session.execute(
            select(User.id, User.full_name, User.username).where(User.id.in_(ids))
        )
    ).all()
    return {r.id: (r.full_name or r.username) for r in rows}


def _to_row(customer: Customer, names: dict[int, str]) -> CustomerListRow:
    row = CustomerListRow.model_validate(customer)
    if customer.created_by:
        row.created_by_name = names.get(customer.created_by, "")
    return row


async def list_customers(
    session: AsyncSession,
    params: ListParams,
    *,
    active_only: bool | None = None,
    chit_only: bool = False,
    filters: dict[str, str] | None = None,
):
    type_alias = aliased(LookupItem)
    stmt = (
        select(Customer)
        .outerjoin(type_alias, Customer.customer_type_id == type_alias.id)
        .where(Customer.is_deleted.is_(False))
    )
    if active_only is not None:
        stmt = stmt.where(Customer.is_active.is_(active_only))
    if chit_only:
        stmt = stmt.where(Customer.is_chit_customer.is_(True))

    columns = {
        "name": Customer.name,
        "code": Customer.code,
        "mobile": Customer.mobile,
        "email": Customer.email,
        "customer_type": type_alias.label,
        "enroll_date": Customer.enroll_date,
        "referral_count": Customer.referral_count,
        "city": Customer.city,
    }
    stmt = apply_list_query(
        stmt,
        columns,
        params,
        search_fields=["name", "mobile", "email", "code"],
        filters=filters,
        sorts={**financials.sort_expressions(Customer.id),
               **{k: name_of(LookupItem, "label", getattr(Customer, f"{k}_id"))
                  for k in ("crm_status", "enquiry_source", "referred_by", "religion")},
               "created_by_name": user_name_of(Customer.created_by)},
        model=Customer,
        default_sort=Customer.enroll_date.desc(),
        tiebreak=Customer.id,
    )
    result = await paginate(session, stmt, params.page, params.page_size)
    names = await _created_by_names(session, result.items)
    return [_to_row(c, names) for c in result.items], result.total


async def get_customer(session: AsyncSession, customer_id: int) -> Customer:
    cust = (
        await session.execute(
            select(Customer).where(
                Customer.id == customer_id, Customer.is_deleted.is_(False)
            )
        )
    ).scalar_one_or_none()
    if cust is None:
        raise NotFoundError("Customer not found")
    return cust


async def mobile_holder(
    session: AsyncSession, mobile: str | None, *, exclude_id: int | None = None
) -> tuple[str | None, Customer | None]:
    """The normalised form of ``mobile`` and the customer (not deleted) already holding it.

    Active and inactive customers both hold their number; a deleted customer does not
    (Phase 3, item 7). ``exclude_id`` is the customer being edited."""
    normalized = normalise_mobile(mobile)
    if normalized is None:
        return None, None
    stmt = select(Customer).where(
        Customer.mobile_normalized == normalized, Customer.is_deleted.is_(False)
    )
    if exclude_id is not None:
        stmt = stmt.where(Customer.id != exclude_id)
    return normalized, (await session.execute(stmt.limit(1))).scalars().first()


def _duplicate_mobile(mobile: str, holder: Customer | None, reveal: bool) -> ConflictError:
    who = f"customer {holder.name} ({holder.code})" if (holder and reveal) else "another customer"
    return ConflictError(
        f"Mobile number {mobile} is already used by {who}. Each customer needs a different mobile number.",
        details={"field": "mobile", "customer_id": holder.id if (holder and reveal) else None},
    )


async def _claim_mobile(
    session: AsyncSession, cust: Customer, *, reveal: bool, exclude_id: int | None
) -> None:
    """Sets ``mobile_normalized`` after refusing a number another customer holds."""
    normalized, holder = await mobile_holder(session, cust.mobile, exclude_id=exclude_id)
    if holder is not None:
        raise _duplicate_mobile(cust.mobile, holder, reveal)
    cust.mobile_normalized = normalized


async def _flush_unique_mobile(session: AsyncSession, cust: Customer, reveal: bool) -> None:
    """Flush; a concurrent save that took the same number first (the unique index refuses
    the second) becomes the same 409 as the check above, never a 500."""
    try:
        await session.flush()
    except IntegrityError as exc:
        if "mobile_normalized" not in str(exc.orig):
            raise
        await session.rollback()
        _, holder = await mobile_holder(session, cust.mobile)
        raise _duplicate_mobile(cust.mobile, holder, reveal) from exc


async def create_customer(
    session: AsyncSession, data: CustomerCreate, actor_user_id: int, *, reveal: bool = True
) -> Customer:
    seq = await next_customer_sequence(session)
    code = build_customer_code(seq)
    cust = Customer(
        code=code,
        cust_seq=seq,
        created_by=actor_user_id,
        updated_by=actor_user_id,
        enroll_date=data.enroll_date or business_today(),
        **{f: getattr(data, f) for f in _SCALAR_FIELDS if f != "enroll_date"},
    )
    gst = party_gst.apply(cust, data, gstin_field="gstin", is_new=True, type_needs_gstin=True)
    await _claim_mobile(session, cust, reveal=reveal, exclude_id=None)
    session.add(cust)
    await _flush_unique_mobile(session, cust, reveal)
    await record_audit(
        session, actor_user_id=actor_user_id, action="create",
        entity_type="customer", entity_id=cust.id,
        after={"code": code, "name": cust.name, **gst.get("after", {})},
    )
    await session.commit()
    return await get_customer(session, cust.id)


async def update_customer(
    session: AsyncSession, customer_id: int, data: CustomerUpdate, actor_user_id: int,
    *, reveal: bool = True,
) -> Customer:
    cust = await get_customer(session, customer_id)
    gst = party_gst.apply(cust, data, gstin_field="gstin", is_new=False, type_needs_gstin=True)
    for f in _SCALAR_FIELDS:
        setattr(cust, f, getattr(data, f))
    if data.enroll_date is not None:
        cust.enroll_date = data.enroll_date
    cust.updated_by = actor_user_id
    # Keeping one's own number always succeeds (the customer itself is excluded).
    await _claim_mobile(session, cust, reveal=reveal, exclude_id=cust.id)
    await _flush_unique_mobile(session, cust, reveal)
    await record_audit(
        session, actor_user_id=actor_user_id, action="update",
        entity_type="customer", entity_id=cust.id, **gst,
    )
    await session.commit()
    return await get_customer(session, cust.id)


async def set_active(
    session: AsyncSession, customer_id: int, is_active: bool, actor_user_id: int
) -> Customer:
    cust = await get_customer(session, customer_id)
    cust.is_active = is_active
    cust.updated_by = actor_user_id
    await session.commit()
    return await get_customer(session, cust.id)


async def delete_customer(
    session: AsyncSession, customer_id: int, actor_user_id: int
) -> None:
    from app.modules.orders.service import open_order_of_customer

    cust = await get_customer(session, customer_id)
    if (order_no := await open_order_of_customer(session, customer_id)) is not None:
        raise ConflictError(f"{cust.name} has an open Product Order ({order_no}). Deliver or cancel it first.")
    cust.is_deleted = True
    cust.deleted_at = dt.datetime.now(dt.timezone.utc)
    cust.updated_by = actor_user_id
    await record_audit(
        session, actor_user_id=actor_user_id, action="delete",
        entity_type="customer", entity_id=cust.id,
        before={"code": cust.code, "name": cust.name},
    )
    await session.commit()
