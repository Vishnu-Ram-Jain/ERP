"""Customer endpoints."""
from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import require_permission
from app.common.filter_options import FilterOption, filter_options
from app.common.list_query import MAX_PAGE_SIZE, ListParams
from app.core.database import get_session
from app.modules.customers import financials, service
from app.modules.customers.models import Customer
from app.modules.customers.schemas import (
    CustomerCreate,
    CustomerDetail,
    CustomerListRow,
    CustomerUpdate,
    MobileCheck,
    MobileCheckCustomer,
    PagedCustomers,
    ReferralDetail,
    SetActiveIn,
)
from app.rbac.models import User

router = APIRouter(prefix="/customers", tags=["customers"])

CAN_READ = require_permission("customer:read")
CAN_CREATE = require_permission("customer:create")
CAN_UPDATE = require_permission("customer:update")
CAN_DELETE = require_permission("customer:delete")
# The mobile check serves the Add and Modify forms (Phase 3, item 7).
CAN_CHECK_MOBILE = require_permission("customer:read", "customer:create", "customer:update")


def _can_read_customers(user: User) -> bool:
    """Whether a duplicate-mobile message may name the customer holding the number."""
    codes = user.effective_permission_codes
    return "*" in codes or "customer:read" in codes


@router.get("/mobile-check", response_model=MobileCheck)
async def mobile_check(
    mobile: str = Query(..., max_length=20),
    exclude_id: int | None = Query(default=None, ge=1),
    session: AsyncSession = Depends(get_session),
    user: User = Depends(CAN_CHECK_MOBILE),
):
    """Whether a mobile number is free: compared in its normalised form against customers
    that are not deleted (``exclude_id``: the customer being edited)."""
    normalized, holder = await service.mobile_holder(session, mobile, exclude_id=exclude_id)
    shown = None
    if holder is not None and _can_read_customers(user):
        shown = MobileCheckCustomer(id=holder.id, code=holder.code, name=holder.name, is_active=holder.is_active)
    return MobileCheck(normalized=normalized, available=holder is None, customer=shown)


# The Customer / Dealer filter of Sold Items (owner 2026-12-22): id, name and customer code only, for any user of
# that screen. A mobile number may be typed to search, but no mobile is returned.
CAN_FILTER = require_permission("customer:read", "sale:read")


@router.get("/filter-options", response_model=list[FilterOption])
async def customer_filter_options(search: str | None = Query(None, max_length=100), id: int | None = Query(None, ge=1),
                                  session: AsyncSession = Depends(get_session), _: User = Depends(CAN_FILTER)):
    return await filter_options(session, Customer, extra=Customer.code, search=search, record_id=id,
                                search_also=(Customer.mobile,))


@router.get("", response_model=PagedCustomers)
async def list_customers(
    search: str | None = None,
    sort_by: str | None = None,
    sort_dir: str = Query("desc", pattern="^(asc|desc)$"),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=MAX_PAGE_SIZE),
    chit_only: bool = Query(False),
    active: bool | None = Query(None),
    f_name: str | None = None,
    f_mobile: str | None = None,
    f_code: str | None = None,
    f_customer_type: str | None = None,
    f_city: str | None = None,
    session: AsyncSession = Depends(get_session),
    _: User = Depends(CAN_READ),
):
    params = ListParams(
        search=search, sort_by=sort_by or "enroll_date", sort_dir=sort_dir,
        page=page, page_size=page_size,
    )
    filters = {
        "name": f_name,
        "mobile": f_mobile,
        "code": f_code,
        "customer_type": f_customer_type,
        "city": f_city,
    }
    filters = {k: v for k, v in filters.items() if v}
    items, total = await service.list_customers(
        session, params, active_only=active, chit_only=chit_only, filters=filters
    )
    await financials.apply(session, items)
    return PagedCustomers(items=items, total=total, page=page, page_size=page_size)


@router.get("/{customer_id}", response_model=CustomerDetail)
async def get_customer(
    customer_id: int,
    session: AsyncSession = Depends(get_session),
    _: User = Depends(CAN_READ),
):
    cust = await service.get_customer(session, customer_id)
    return (await financials.apply(session, [CustomerDetail.model_validate(cust)]))[0]


@router.get("/{customer_id}/referrals", response_model=ReferralDetail)
async def get_referrals(
    customer_id: int,
    session: AsyncSession = Depends(get_session),
    _: User = Depends(CAN_READ),
):
    cust = await service.get_customer(session, customer_id)
    return ReferralDetail.model_validate(cust)


@router.post("", response_model=CustomerDetail, status_code=201)
async def create_customer(
    body: CustomerCreate,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(CAN_CREATE),
):
    cust = await service.create_customer(session, body, user.id, reveal=_can_read_customers(user))
    return (await financials.apply(session, [CustomerDetail.model_validate(cust)]))[0]


@router.put("/{customer_id}", response_model=CustomerDetail)
async def update_customer(
    customer_id: int,
    body: CustomerUpdate,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(CAN_UPDATE),
):
    cust = await service.update_customer(session, customer_id, body, user.id, reveal=_can_read_customers(user))
    return (await financials.apply(session, [CustomerDetail.model_validate(cust)]))[0]


@router.patch("/{customer_id}/active", response_model=CustomerListRow)
async def set_active(
    customer_id: int,
    body: SetActiveIn,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(CAN_UPDATE),
):
    cust = await service.set_active(session, customer_id, body.is_active, user.id)
    return (await financials.apply(session, [CustomerListRow.model_validate(cust)]))[0]


@router.delete("/{customer_id}", status_code=204)
async def delete_customer(
    customer_id: int,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(CAN_DELETE),
):
    await service.delete_customer(session, customer_id, user.id)
