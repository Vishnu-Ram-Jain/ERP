"""Customer business logic."""
import datetime as dt

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.audit.service import record_audit
from app.common.list_query import ListParams, apply_list_query, paginate
from app.core.exceptions import NotFoundError
from app.modules.customers.code_gen import build_customer_code, next_customer_sequence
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


async def create_customer(
    session: AsyncSession, data: CustomerCreate, actor_user_id: int
) -> Customer:
    seq = await next_customer_sequence(session)
    code = build_customer_code(seq)
    cust = Customer(
        code=code,
        cust_seq=seq,
        created_by=actor_user_id,
        updated_by=actor_user_id,
        enroll_date=data.enroll_date or dt.date.today(),
        **{f: getattr(data, f) for f in _SCALAR_FIELDS if f != "enroll_date"},
    )
    session.add(cust)
    await session.flush()
    await record_audit(
        session, actor_user_id=actor_user_id, action="create",
        entity_type="customer", entity_id=cust.id,
        after={"code": code, "name": cust.name},
    )
    await session.commit()
    return await get_customer(session, cust.id)


async def update_customer(
    session: AsyncSession, customer_id: int, data: CustomerUpdate, actor_user_id: int
) -> Customer:
    cust = await get_customer(session, customer_id)
    for f in _SCALAR_FIELDS:
        setattr(cust, f, getattr(data, f))
    if data.enroll_date is not None:
        cust.enroll_date = data.enroll_date
    cust.updated_by = actor_user_id
    await record_audit(
        session, actor_user_id=actor_user_id, action="update",
        entity_type="customer", entity_id=cust.id,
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
    cust = await get_customer(session, customer_id)
    cust.is_deleted = True
    cust.deleted_at = dt.datetime.now(dt.timezone.utc)
    cust.updated_by = actor_user_id
    await record_audit(
        session, actor_user_id=actor_user_id, action="delete",
        entity_type="customer", entity_id=cust.id,
        before={"code": cust.code, "name": cust.name},
    )
    await session.commit()
