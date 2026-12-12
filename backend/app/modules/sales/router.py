"""Sales endpoints (Stage 3): save a bill, list and view bills, invoice, cancel; customer
balance. Cost fields are sent only to holders of ``sale:view_cost``."""
import datetime as dt

from fastapi import APIRouter, Depends, Header, Query, Response
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import require_permission
from app.common.list_query import MAX_PAGE_SIZE, ListParams
from app.core.database import get_session
from app.modules.print_settings import catalog
from app.modules.print_settings import service as print_settings
from app.modules.sales import cancel as cancel_service
from app.modules.sales import edit as edit_service
from app.modules.sales import invoice, service
from app.modules.sales.schemas import (
    BalanceHistory,
    BalanceOut,
    CancelPreview,
    InvoiceOut,
    PagedSales,
    SaleCancel,
    SaleEdit,
    SaleEditDraft,
    EditPreview,
    SaleContext,
    SaleCreate,
    SaleDetail,
    SellablePiece,
)
from app.rbac.models import User

router = APIRouter(prefix="/sales", tags=["sales"])

CAN_READ = require_permission("sale:read")
CAN_CREATE = require_permission("sale:create")
CAN_CANCEL = require_permission("sale:cancel")
CAN_EDIT = require_permission("sale:edit")
CAN_VIEW_BILL = require_permission("sale:read", "sale:create")
CAN_SEE_BALANCE = require_permission("customer:read", "sale:create")
CAN_READ_CUSTOMER = require_permission("customer:read")


class PrintableInvoice(BaseModel):
    invoice: InvoiceOut
    settings: catalog.InvoiceSettings
    settings_version: int
    has_logo: bool


@router.get("/context", response_model=SaleContext)
async def sale_context(bill_date: dt.date | None = None, session: AsyncSession = Depends(get_session),
                       _: User = Depends(CAN_CREATE)):
    """The Silver Rate default and the GST rates for the Add Sale form."""
    return await service.context(session, bill_date or service.business_today())


@router.get("/sellable", response_model=SellablePiece)
async def sellable(tag: str = Query(min_length=1, max_length=60), session: AsyncSession = Depends(get_session),
                   user: User = Depends(CAN_CREATE)):
    """The piece with this Tag Number and its pricing inputs, if it can be sold (404: no such
    tag; 409: voided, reversed or already sold)."""
    return await service.sellable(session, tag, user)


@router.get("/customer-balance/{customer_id}", response_model=BalanceOut)
async def customer_balance(customer_id: int, session: AsyncSession = Depends(get_session),
                           _: User = Depends(CAN_SEE_BALANCE)):
    return await service.customer_balance(session, customer_id)


@router.get("/customer-balance/{customer_id}/history", response_model=BalanceHistory)
async def balance_history(customer_id: int, session: AsyncSession = Depends(get_session),
                          _: User = Depends(CAN_READ_CUSTOMER)):
    return await service.balance_history(session, customer_id)


@router.get("", response_model=PagedSales)
async def list_sales(
    search: str | None = None,
    sort_by: str | None = None,
    sort_dir: str = Query("desc", pattern="^(asc|desc)$"),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=MAX_PAGE_SIZE),
    date_from: dt.date | None = None,
    date_to: dt.date | None = None,
    bill_no: str | None = None,
    party_type: str | None = Query(None, pattern="^(customer|dealer)$"),
    customer_id: int | None = Query(None, ge=1),
    dealer_id: int | None = Query(None, ge=1),
    party_name: str | None = None,
    party_mobile: str | None = None,
    payment_status: str | None = Query(None, pattern="^(paid|partly_paid|unpaid)$"),
    delivery_status: str | None = Query(None, pattern="^(delivered|partly_delivered|not_delivered)$"),
    status: str | None = Query(None, pattern="^(active|cancelled)$"),
    session: AsyncSession = Depends(get_session),
    user: User = Depends(CAN_READ),
):
    params = ListParams(search=search, sort_by=sort_by or "bill_date", sort_dir=sort_dir, page=page,
                        page_size=page_size)
    panel = service.SaleFilters(date_from=date_from, date_to=date_to, bill_no=bill_no, party_type=party_type,
                                customer_id=customer_id, dealer_id=dealer_id, party_name=party_name,
                                party_mobile=party_mobile, payment_status=payment_status,
                                delivery_status=delivery_status, status=status)
    rows, total, summary, cost = await service.list_sales(session, params, panel, user)
    return PagedSales(items=rows, total=total, page=page, page_size=page_size, summary=summary, cost_visible=cost)


@router.post("", response_model=SaleDetail, status_code=201)
async def create_sale(
    body: SaleCreate,
    response: Response,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    session: AsyncSession = Depends(get_session),
    user: User = Depends(CAN_CREATE),
):
    """Save a bill. ``Idempotency-Key`` (required): one key per new bill; a retry with the
    same key returns the saved bill (header Idempotent-Replayed)."""
    sale_id, replayed = await service.create(session, body, user, idempotency_key=idempotency_key)
    if replayed:
        response.headers["Idempotent-Replayed"] = "true"
    return await service.detail(session, sale_id, user)


@router.get("/{sale_id}", response_model=SaleDetail)
async def get_sale(sale_id: int, session: AsyncSession = Depends(get_session), user: User = Depends(CAN_VIEW_BILL)):
    return await service.detail(session, sale_id, user)


@router.get("/{sale_id}/invoice", response_model=PrintableInvoice)
async def get_invoice(sale_id: int, session: AsyncSession = Depends(get_session), _: User = Depends(CAN_VIEW_BILL)):
    """The customer-safe invoice of the saved bill, with the current print settings."""
    inv = await invoice.build(session, sale_id)
    settings, version, has_logo = await print_settings.current(session)
    return PrintableInvoice(invoice=inv, settings=settings, settings_version=version, has_logo=has_logo)


@router.get("/{sale_id}/cancel-preview", response_model=CancelPreview)
async def cancel_preview(sale_id: int, session: AsyncSession = Depends(get_session), user: User = Depends(CAN_CANCEL)):
    return await cancel_service.preview(session, sale_id, user)


@router.post("/{sale_id}/cancel", response_model=SaleDetail)
async def cancel_sale(
    sale_id: int,
    body: SaleCancel,
    response: Response,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    session: AsyncSession = Depends(get_session),
    user: User = Depends(CAN_CANCEL),
):
    """Cancel the bill (reason required; also after delivery). Final."""
    sid, replayed = await cancel_service.cancel(session, sale_id, body, user, idempotency_key=idempotency_key)
    if replayed:
        response.headers["Idempotent-Replayed"] = "true"
    return await service.detail(session, sid, user)


@router.post("/{sale_id}/edit-preview", response_model=EditPreview)
async def edit_preview(sale_id: int, body: SaleEditDraft, session: AsyncSession = Depends(get_session),
                       user: User = Depends(CAN_EDIT)):
    """The bill as the edit would leave it (owner 2026-12-12). Nothing is saved."""
    return await edit_service.preview(session, sale_id, body, user)


@router.post("/{sale_id}/edit", response_model=SaleDetail)
async def edit_sale(
    sale_id: int,
    body: SaleEdit,
    response: Response,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    session: AsyncSession = Depends(get_session),
    user: User = Depends(CAN_EDIT),
):
    """Edit the bill: remove items, re-set the discount, Due Date, Remark (reason required)."""
    sid, replayed = await edit_service.edit(session, sale_id, body, user, idempotency_key=idempotency_key)
    if replayed:
        response.headers["Idempotent-Replayed"] = "true"
    return await service.detail(session, sid, user)
