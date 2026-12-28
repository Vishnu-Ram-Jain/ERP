"""Sales endpoints (Stage 3): save a bill, list and view bills, invoice, cancel; customer
balance. Cost fields are sent only to holders of ``sale:view_cost``."""
import datetime as dt

from fastapi import APIRouter, Depends, Header, Query, Response
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import require_permission
from app.common.list_query import MAX_PAGE_SIZE, ListParams
from app.core.database import get_session
from app.modules.branches import service as branches
from app.modules.print_settings import catalog
from app.modules.print_settings import service as print_settings
from app.modules.sales import cancel as cancel_service
from app.modules.sales import collection
from app.modules.sales import correct as correct_service
from app.modules.sales import edit as edit_service
from app.modules.sales import invoice, non_tag, service
from app.modules.inventory.schemas import ProductCreate
from app.modules.gst import document_views
from app.modules.schemes import gifts
from app.modules.schemes.schemas import GiftIn, ReasonIn
from app.modules.sales.models import Sale
from app.modules.sales.schemas import (
    BalanceHistory,
    BalanceOut,
    CancelPreview,
    CollectIn,
    CollectionReceipt,
    CorrectionPreview,
    DeliverIn,
    InvoiceCorrection,
    InvoiceCorrectionDraft,
    InvoiceOut,
    MissedSale,
    OpenBill,
    PagedSoldItems,
    PagedSales,
    SaleCancel,
    SaleEdit,
    SaleEditDraft,
    EditPreview,
    SaleContext,
    SaleCreate,
    SaleDetail,
    SellablePiece,
    OwnProductOut,
)
from app.rbac.models import User

router = APIRouter(prefix="/sales", tags=["sales"])

CAN_READ = require_permission("sale:read")
CAN_CREATE = require_permission("sale:create")
CAN_CANCEL = require_permission("sale:cancel")
CAN_EDIT = require_permission("sale:edit")
# The Silver Rate, employees and piece lookup serve Add Sale and (ERP-DEV-070) Edit Bill.
CAN_CREATE_OR_EDIT = require_permission("sale:create", "sale:edit")
CAN_CORRECT = require_permission("gst:correct")
CAN_ENTER_MISSED = require_permission("gst:close")
CAN_GIVE = require_permission("scheme_gift:issue")          # one gift record for bills and schemes
CAN_TAKE_BACK = require_permission("scheme_gift:cancel")
CAN_COLLECT = require_permission("sale:collect")      # collect payments, mark items delivered
CAN_VIEW_BILL = require_permission("sale:read", "sale:create")
CAN_SEE_BALANCE = require_permission("customer:read", "sale:create")
CAN_SEE_OPEN_BILLS = require_permission("sale:collect", "customer:read", "sale:create")
CAN_SEE_RECEIPT = require_permission("sale:read", "sale:collect")
CAN_READ_CUSTOMER = require_permission("customer:read")


class PrintableInvoice(BaseModel):
    invoice: InvoiceOut
    settings: catalog.InvoiceSettings
    settings_version: int
    has_logo: bool
    # Invoice formats (owner 2026-12-24): which digital-copy images are uploaded.
    has_heading_artwork: bool = False
    has_watermark: bool = False
    # GST Phase 1B: the saved tax invoice this is a copy of; its images come from the document. None = built now.
    document_id: int | None = None


@router.get("/context", response_model=SaleContext)
async def sale_context(bill_date: dt.date | None = None, session: AsyncSession = Depends(get_session),
                       _: User = Depends(CAN_CREATE_OR_EDIT)):
    """The Silver Rate default and the GST rates for the Add Sale form."""
    return await service.context(session, bill_date or service.business_today())


@router.get("/sellable", response_model=SellablePiece)
async def sellable(tag: str = Query(min_length=1, max_length=60), session: AsyncSession = Depends(get_session),
                   user: User = Depends(CAN_CREATE_OR_EDIT)):
    """The piece with this Tag Number and its pricing inputs, if it can be sold (404: no such
    tag; 409: voided, reversed or already sold)."""
    return await service.sellable(session, tag, user)


@router.post("/non-tag-items", response_model=SellablePiece, status_code=201)
async def non_tag_item(body: ProductCreate, response: Response,
                       idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
                       session: AsyncSession = Depends(get_session), user: User = Depends(CAN_CREATE)):
    """Non-Tag Entry from Add Sale (owner 2026-12-24): creates the piece as Non-Tag Entry does and returns it ready for
    the bill. Needs sale:create and inventory:create, and Settings → Sales Configuration switched on (409 when off).
    ``Idempotency-Key`` (required): a retry returns the same piece (header Idempotent-Replayed) and creates nothing."""
    tag, replayed = await non_tag.create(session, body, user, idempotency_key=idempotency_key)
    if replayed:
        response.headers["Idempotent-Replayed"] = "true"
    return await service.sellable(session, tag, user)


@router.get("/own-product", response_model=OwnProductOut)
async def own_product(tag: str = Query(min_length=1, max_length=60), session: AsyncSession = Depends(get_session),
                      _: User = Depends(CAN_CREATE)):
    """ERP-DEV-075: a shop piece that can be taken back in an exchange, with its Original Net
    Sale Value and Net Wt (404: no such tag; 409: not eligible, with the reason)."""
    return await service.own_product_lookup(session, tag)


@router.get("/customer-balance/{customer_id}", response_model=BalanceOut)
async def customer_balance(customer_id: int, session: AsyncSession = Depends(get_session),
                           _: User = Depends(CAN_SEE_BALANCE)):
    return await service.customer_balance(session, customer_id)


@router.get("/customer-balance/{customer_id}/open-bills", response_model=list[OpenBill])
async def open_bills(customer_id: int, session: AsyncSession = Depends(get_session), _: User = Depends(CAN_SEE_OPEN_BILLS)):
    """What the customer still owes, bill by bill, in every branch."""
    return await collection.open_bills(session, customer_id)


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
    pending: bool = Query(False, description="Pending Payments: active customer bills with an amount due"),
    due_from: dt.date | None = None,
    due_to: dt.date | None = None,
    overdue: bool = False,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(CAN_READ),
):
    params = ListParams(search=search, sort_by=sort_by or "bill_date", sort_dir=sort_dir, page=page,
                        page_size=page_size)
    panel = service.SaleFilters(date_from=date_from, date_to=date_to, bill_no=bill_no, party_type=party_type,
                                customer_id=customer_id, dealer_id=dealer_id, party_name=party_name,
                                party_mobile=party_mobile, payment_status=payment_status,
                                delivery_status=delivery_status, status=status, pending=pending,
                                due_from=due_from, due_to=due_to, overdue=overdue)
    rows, total, summary, cost = await service.list_sales(session, params, panel, user)
    return PagedSales(items=rows, total=total, page=page, page_size=page_size, summary=summary, cost_visible=cost)


@router.get("/items", response_model=PagedSoldItems)
async def list_sold_items(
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
    tag_number: str | None = None,
    category_id: int | None = Query(None, ge=1),
    subcategory_id: int | None = Query(None, ge=1),
    payment_status: str | None = Query(None, pattern="^(paid|partly_paid|unpaid)$"),
    delivery: str | None = Query(None, pattern="^(delivered|not_delivered)$"),
    session: AsyncSession = Depends(get_session),
    user: User = Depends(CAN_READ),
):
    """Sold Items (ERP-DEV-040): one row per active sold piece, from the bill's saved snapshot."""
    params = ListParams(search=search, sort_by=sort_by or "bill_date", sort_dir=sort_dir, page=page,
                        page_size=page_size)
    panel = collection.SoldItemFilters(
        date_from=date_from, date_to=date_to, bill_no=bill_no, party_type=party_type, customer_id=customer_id,
        dealer_id=dealer_id, party_name=party_name, tag_number=tag_number, category_id=category_id,
        subcategory_id=subcategory_id, payment_status=payment_status, delivery=delivery)
    rows, total, summary, cost = await collection.sold_items(session, params, panel, user)
    return PagedSoldItems(items=rows, total=total, page=page, page_size=page_size, summary=summary,
                          cost_visible=cost)


class Delivered(BaseModel):
    sale_ids: list[int]


@router.post("/deliver", response_model=Delivered)
async def deliver_items(
    body: DeliverIn,
    response: Response,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    session: AsyncSession = Depends(get_session),
    user: User = Depends(CAN_COLLECT),
):
    """Mark sold items delivered (one or several bills). Nothing financial changes."""
    return Delivered(sale_ids=await collection.deliver(session, body, user, idempotency_key=idempotency_key))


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


@router.post("/missed", response_model=SaleDetail, status_code=201)
async def create_missed_sale(
    body: MissedSale,
    response: Response,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    session: AsyncSession = Depends(get_session),
    user: User = Depends(CAN_ENTER_MISSED),
):
    """A sale of an earlier month that was never entered. Admin only; saved like a new bill, dated today."""
    sale_id, replayed = await service.create_missed(session, body, user, idempotency_key=idempotency_key)
    if replayed:
        response.headers["Idempotent-Replayed"] = "true"
    return await service.detail(session, sale_id, user)


@router.get("/{sale_id}", response_model=SaleDetail)
async def get_sale(sale_id: int, session: AsyncSession = Depends(get_session), user: User = Depends(CAN_VIEW_BILL)):
    return await service.detail(session, sale_id, user)


@router.get("/{sale_id}/invoice", response_model=PrintableInvoice)
async def get_invoice(sale_id: int, statement: bool = False, session: AsyncSession = Depends(get_session),
                      _: User = Depends(CAN_VIEW_BILL)):
    """The customer-safe invoice of the saved bill. A bill of the GST register: the saved copy of its tax invoice, as it
    was issued; ``statement``: the Bill Statement, the bill as it is today. Any other bill: built from the bill with the
    current print settings."""
    d = await document_views.invoice_of_sale(session, sale_id)
    if d is not None and not statement:
        c = await document_views.printable(session, d)
        return PrintableInvoice(invoice=c.invoice, settings=c.settings, settings_version=c.settings_version,
                                has_logo=c.has_logo, has_heading_artwork=c.has_heading_artwork,
                                has_watermark=c.has_watermark, document_id=d.id)
    inv = await invoice.build(session, sale_id)
    inv.statement = d is not None
    settings, version, has_logo = await print_settings.current(session, bill=await service.load(session, sale_id))
    art = print_settings.artwork_keys(settings)
    return PrintableInvoice(invoice=inv, settings=settings, settings_version=version, has_logo=has_logo,
                            has_heading_artwork=bool(art.heading), has_watermark=bool(art.watermark))


@router.get("/{sale_id}/documents", response_model=list[document_views.DocumentRow])
async def sale_documents(sale_id: int, session: AsyncSession = Depends(get_session), _: User = Depends(CAN_VIEW_BILL)):
    """The bill's tax invoice, its revisions, notes, added invoices and Purchase Voucher (GST Phase 1B)."""
    return await document_views.of_sale(session, sale_id)


@router.post("/{sale_id}/correct-preview", response_model=CorrectionPreview)
async def correction_preview(sale_id: int, body: InvoiceCorrectionDraft, session: AsyncSession = Depends(get_session),
                             _: User = Depends(CAN_CORRECT)):
    """The tax documents a correction would issue. Nothing is saved."""
    return await correct_service.preview(session, sale_id, body)


@router.post("/{sale_id}/correct", response_model=SaleDetail)
async def correct_invoice(
    sale_id: int,
    body: InvoiceCorrection,
    response: Response,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    session: AsyncSession = Depends(get_session),
    user: User = Depends(CAN_CORRECT),
):
    """Correct the tax type, the buyer's GSTIN or an item's code (reason required). The bill total never changes."""
    sid, replayed = await correct_service.correct(session, sale_id, body, user, idempotency_key=idempotency_key)
    if replayed:
        response.headers["Idempotent-Replayed"] = "true"
    return await service.detail(session, sid, user)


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


@router.post("/{sale_id}/collect", response_model=SaleDetail | CollectionReceipt)
async def collect_payment(
    sale_id: int,
    body: CollectIn,
    response: Response,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    session: AsyncSession = Depends(get_session),
    user: User = Depends(CAN_COLLECT),
):
    """Collect money against a customer bill's outstanding amount (ERP-DEV-041); optionally mark
    items delivered in the same transaction. Any branch may collect (ERP-DEV-099): the money is its own, and a person without
    the bill's branch gets the receipt instead of the bill."""
    sid, replayed = await collection.collect(session, sale_id, body, user, idempotency_key=idempotency_key)
    if replayed:
        response.headers["Idempotent-Replayed"] = "true"
    if await branches.known(session, await session.get(Sale, sid)) is None:
        return await collection.receipt(session, sid, key=service.check_key(idempotency_key))
    return await service.detail(session, sid, user)


@router.get("/{sale_id}/receipts/{event_no}", response_model=CollectionReceipt)
async def collection_receipt(sale_id: int, event_no: int, session: AsyncSession = Depends(get_session),
                             _: User = Depends(CAN_SEE_RECEIPT)):
    return await collection.receipt(session, sale_id, event_no=event_no)


# ------------------------------------------------------------------ gifts given with a bill (GST Phase 1B)
@router.get("/{sale_id}/gifts", response_model=list[gifts.SaleGiftOut])
async def sale_gifts(sale_id: int, session: AsyncSession = Depends(get_session), user: User = Depends(CAN_READ)):
    return await gifts.of_sale(session, sale_id, user)


@router.post("/{sale_id}/gifts", response_model=list[gifts.SaleGiftOut], status_code=201)
async def give_gift(sale_id: int, body: GiftIn, idempotency_key: str | None = Header(None, alias="Idempotency-Key"),
                    session: AsyncSession = Depends(get_session), user: User = Depends(CAN_GIVE)):
    """Record a gift with the bill. It is not on the invoice; a tagged piece leaves stock."""
    await gifts.give(session, sale_id, body, user, key=idempotency_key)
    return await gifts.of_sale(session, sale_id, user)


@router.post("/{sale_id}/gifts/{gift_id}/cancel", response_model=list[gifts.SaleGiftOut])
async def take_gift_back(sale_id: int, gift_id: int, body: ReasonIn,
                         idempotency_key: str | None = Header(None, alias="Idempotency-Key"),
                         session: AsyncSession = Depends(get_session), user: User = Depends(CAN_TAKE_BACK)):
    await gifts.take_back(session, sale_id, gift_id, body.reason, user, key=idempotency_key)
    return await gifts.of_sale(session, sale_id, user)
