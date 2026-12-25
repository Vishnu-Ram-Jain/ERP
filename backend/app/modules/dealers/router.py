"""Dealer endpoints."""
import datetime as dt

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import require_permission
from app.common.filter_options import FilterOption, filter_options
from app.common.list_query import MAX_PAGE_SIZE, ListParams
from app.core.database import get_session
from app.modules.dealers import history, service
from app.modules.dealers.models import Dealer
from app.modules.dealers.schemas import (
    DealerCreate,
    DealerDetail,
    DealerListRow,
    DealerUpdate,
    PagedDealers,
    SetActiveIn,
)
from app.rbac.models import User

router = APIRouter(prefix="/dealers", tags=["dealers"])

CAN_READ = require_permission("dealer:read")
CAN_CREATE = require_permission("dealer:create")
CAN_UPDATE = require_permission("dealer:update")
CAN_DELETE = require_permission("dealer:delete")


@router.get("", response_model=PagedDealers)
async def list_dealers(
    search: str | None = None,
    sort_by: str | None = None,
    sort_dir: str = Query("desc", pattern="^(asc|desc)$"),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=MAX_PAGE_SIZE),
    # dealer filter panel (all given filters must match)
    name: str | None = None,
    contact_number: str | None = None,
    short_code: str | None = None,
    address: str | None = None,
    state: str | None = None,
    district: str | None = None,
    taluk: str | None = None,
    type_id: int | None = None,
    metal_type_id: int | None = None,
    date_from: dt.date | None = None,
    date_to: dt.date | None = None,
    # ERP-DEV-012: the dealer master has no City field: City matches District or Taluk.
    city: str | None = None,
    active: bool | None = None,
    dealer_id: int | None = Query(None, ge=1),   # the searchable Dealer filter (owner 2026-12-22)
    gst_missing: bool = Query(False),            # only dealers whose GST details are incomplete (GST Phase 1A)
    session: AsyncSession = Depends(get_session),
    _: User = Depends(CAN_READ),
):
    params = ListParams(
        search=search, sort_by=sort_by or "enroll_date", sort_dir=sort_dir,
        page=page, page_size=page_size,
    )
    filters = {
        "name": name,
        "contact_number": contact_number,
        "short_code": short_code,
        "address": address,
        "state": state,
        "district": district,
        "taluk": taluk,
    }
    filters = {k: v for k, v in filters.items() if v}
    items, total, totals, balances, all_totals = await service.list_dealers(
        session, params, filters=filters, type_id=type_id,
        metal_type_id=metal_type_id, date_from=date_from, date_to=date_to, city=city, active=active,
        dealer_id=dealer_id, gst_missing=gst_missing,
    )
    return PagedDealers(
        items=[_with_balance(DealerListRow.model_validate(d), balances[d.id]) for d in items],
        total=total, page=page, page_size=page_size, page_totals=totals, totals=all_totals,
    )


def _with_balance(row, bal):
    """Current Balance = opening (dealer master) + ledger (ERP-DEV-011), signed."""
    row.balance_value = bal.value
    row.balance_metal = bal.metal
    return row


# The Dealer filter of the Inventory, Purchases, Dealer Transactions, Dealer and Sold Items lists (owner 2026-12-22):
# id, name and short code only, for any user of those screens, without dealer:read.
CAN_FILTER = require_permission("dealer:read", "inventory:read", "purchase:read", "dealer_transaction:read", "sale:read")


@router.get("/filter-options", response_model=list[FilterOption])
async def dealer_filter_options(search: str | None = Query(None, max_length=100), id: int | None = Query(None, ge=1),
                                session: AsyncSession = Depends(get_session), _: User = Depends(CAN_FILTER)):
    return await filter_options(session, Dealer, extra=Dealer.short_code, search=search, record_id=id)


@router.get("/{dealer_id}", response_model=DealerDetail)
async def get_dealer(
    dealer_id: int,
    session: AsyncSession = Depends(get_session),
    _: User = Depends(CAN_READ),
):
    dealer = await service.get_dealer(session, dealer_id)
    return _with_balance(DealerDetail.model_validate(dealer), await service.dealer_balance(session, dealer))


@router.get("/{dealer_id}/ledger", response_model=history.LedgerHistory)
async def dealer_ledger_history(
    dealer_id: int,
    date_from: dt.date | None = None,
    date_to: dt.date | None = None,
    source_type: str | None = None,
    search: str | None = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=MAX_PAGE_SIZE),
    sort_by: str | None = Query(None, max_length=40),
    sort_dir: str = Query("asc", pattern="^(asc|desc)$"),
    session: AsyncSession = Depends(get_session),
    _: User = Depends(CAN_READ),
):
    """The dealer's ledger history (Dealer Details -> Transactions), read-only."""
    return await history.history(session, dealer_id, history.LedgerHistoryParams(
        date_from=date_from, date_to=date_to, source_type=source_type, search=search, page=page, page_size=page_size,
        sort_by=sort_by, sort_dir=sort_dir))


@router.post("", response_model=DealerDetail, status_code=201)
async def create_dealer(
    body: DealerCreate,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(CAN_CREATE),
):
    dealer = await service.create_dealer(session, body, user.id)
    return DealerDetail.model_validate(dealer)


@router.put("/{dealer_id}", response_model=DealerDetail)
async def update_dealer(
    dealer_id: int,
    body: DealerUpdate,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(CAN_UPDATE),
):
    dealer = await service.update_dealer(session, dealer_id, body, user.id)
    return DealerDetail.model_validate(dealer)


@router.patch("/{dealer_id}/active", response_model=DealerListRow)
async def set_active(
    dealer_id: int,
    body: SetActiveIn,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(CAN_UPDATE),
):
    dealer = await service.set_active(session, dealer_id, body.is_active, user.id)
    return DealerListRow.model_validate(dealer)


@router.delete("/{dealer_id}", status_code=204)
async def delete_dealer(
    dealer_id: int,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(CAN_DELETE),
):
    await service.delete_dealer(session, dealer_id, user.id)
