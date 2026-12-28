"""Inventory (product item) endpoints."""
from fastapi import APIRouter, Depends, Header, Query, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import require_permission
from app.common.list_query import MAX_PAGE_SIZE, ListParams
from app.core.database import get_session
from app.core.exceptions import PermissionDeniedError
from app.modules.branches import service as branches
from app.modules.inventory import editing, elsewhere, gst_bill, service, tagging
from app.modules.inventory.schemas import (
    AssetHistoryEntry,
    NonTagCreate,
    PagedInventory,
    PhotoOut,
    ProductDetail,
    ProductEdit,
    ReceiptStatus,
    ReceiptSuggestion,
    TagRequest,
    TagRequestStatus,
    TagResult,
)
from app.modules.itc import bills
from app.modules.itc.bill_schemas import GstBillOut
from app.rbac.models import User

router = APIRouter(prefix="/inventory", tags=["inventory"])

CAN_READ = require_permission("inventory:read")
CAN_CREATE = require_permission("inventory:create")
CAN_UPDATE = require_permission("inventory:update")
CAN_DELETE = require_permission("inventory:delete")


@router.get("", response_model=PagedInventory)
async def list_inventory(
    search: str | None = None,
    sort_by: str | None = None,
    sort_dir: str = Query("desc", pattern="^(asc|desc)$"),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=MAX_PAGE_SIZE),
    # "in_stock" (default), "in_transit" and "lost" (Stock Transfer), "sold" (Sales Stage 3), "reversed", "voided", or "all".
    status: str | None = Query("in_stock", pattern="^(in_stock|in_transit|lost|sold|gifted|reversed|returned|voided|all)?$"),
    f_name: str | None = None,
    f_tag_number: str | None = None,
    f_dealer: str | None = None,
    f_tray_no: str | None = Query(None, max_length=30),   # Tray Number (owner 2026-12-22)
    # Filter panel (ERP-DEV-012).
    f_receipt_no: str | None = None,
    category_id: int | None = Query(None, ge=1),
    subcategory_id: int | None = Query(None, ge=1),
    section_id: int | None = Query(None, ge=1),
    product_type_id: int | None = Query(None, ge=1),
    dealer_id: int | None = Query(None, ge=1),   # the searchable Dealer filter (owner 2026-12-22)
    session: AsyncSession = Depends(get_session),
    user: User = Depends(CAN_READ),
):
    params = ListParams(
        search=search, sort_by=sort_by or "inward_date", sort_dir=sort_dir,
        page=page, page_size=page_size,
    )
    filters = {"name": f_name, "tag_number": f_tag_number, "dealer": f_dealer, "tray_no": f_tray_no}
    filters = {k: v for k, v in filters.items() if v}
    codes = set(user.effective_permission_codes)
    rows, total, summary = await service.list_inventory(
        session, params, filters=filters, status=status, receipt_no=f_receipt_no,
        ids={"category_id": category_id, "subcategory_id": subcategory_id, "section_id": section_id,
             "product_type_id": product_type_id, "dealer_id": dealer_id}, cost=service.can_view_cost(codes),
    )
    rows = [service.strip_cost(r, codes) for r in rows]
    return PagedInventory(items=rows, total=total, page=page, page_size=page_size, summary=summary)


@router.get("/receipt-suggestions", response_model=list[ReceiptSuggestion])
async def receipt_suggestions(
    q: str = Query(..., max_length=40),
    limit: int = Query(tagging.SUGGEST_LIMIT, ge=1, le=tagging.SUGGEST_LIMIT),
    session: AsyncSession = Depends(get_session),
    _: User = Depends(CAN_READ),
):
    """Add Product type-ahead (Phase 3, item 8): up to 10 posted purchases with pieces still
    to tag whose current or earlier Purchase ID contains ``q`` (5 characters or more)."""
    return await tagging.receipt_suggestions(session, q, limit)


@router.get("/receipt/{receipt_no}", response_model=ReceiptStatus)
async def receipt_status(
    receipt_no: str,
    session: AsyncSession = Depends(get_session),
    _: User = Depends(CAN_READ),
):
    """Purchase + tagging status for a Purchase ID (current or earlier): Total / Tagged / Pending per line."""
    return await tagging.receipt_status(session, receipt_no)


@router.post("/tag", response_model=TagResult, status_code=201)
async def tag_items(
    body: TagRequest,
    response: Response,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    session: AsyncSession = Depends(get_session),
    user: User = Depends(CAN_CREATE),
):
    """Tag N pending pieces of one purchase line into individual inventory items.

    ``Idempotency-Key`` (required): one key per tagging operation, reused only to retry
    that same operation. A retry of a completed operation returns its original result
    (same status and body, header ``Idempotent-Replayed: true``) and tags nothing."""
    if body.order_item_id is not None:
        codes = user.effective_permission_codes
        if "*" not in codes and "order:update" not in codes:
            raise PermissionDeniedError("Tagging for a Product Order also needs the permission order:update.")
    branch_id = await branches.current_id(session)
    result, replayed = await tagging.tag_items(
        session, body, user.id, branch_id, idempotency_key=idempotency_key,
    )
    if replayed:
        response.headers["Idempotent-Replayed"] = "true"
    return result


@router.get("/tag-requests/{idempotency_key}", response_model=TagRequestStatus)
async def tag_request_status(
    idempotency_key: str,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(CAN_READ),
):
    """Recovery: the outcome of the caller's own tagging request with this key (404 if
    nothing is recorded for the caller). Needs only inventory:read, so an employee who
    lost inventory:create can still resolve a request whose answer was lost."""
    return await tagging.tag_request_status(session, idempotency_key, user.id)


@router.get("/asset/{tag_number}", response_model=ProductDetail)
async def get_asset_by_tag(
    tag_number: str,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(CAN_READ),
):
    """Read-only asset lookup by Tag Number (Find the Asset)."""
    p = await service.get_by_tag(session, tag_number)
    return service.strip_cost(await service.build_detail(session, p), set(user.effective_permission_codes))


@router.get("/other-branches", response_model=elsewhere.PagedOtherStock)
async def other_branches(
    search: str = Query(..., min_length=2, max_length=60), sort_by: str | None = None,
    sort_dir: str = Query("asc", pattern="^(asc|desc)$"), page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=MAX_PAGE_SIZE), session: AsyncSession = Depends(get_session),
    _: User = Depends(require_permission("stock:other_branches")),
):
    """Stock enquiry: the pieces other branches have, found by tag or item. No cost."""
    return await elsewhere.find(session, ListParams(search=search, sort_by=sort_by, sort_dir=sort_dir, page=page, page_size=page_size))


@router.get("/{product_id}", response_model=ProductDetail)
async def get_product(
    product_id: int,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(CAN_READ),
):
    p = await service.get_product(session, product_id, include_voided=True)
    return service.strip_cost(await service.build_detail(session, p), set(user.effective_permission_codes))


@router.post("", response_model=ProductDetail, status_code=201)
async def create_product(
    body: NonTagCreate,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(CAN_CREATE),
):
    branch_id = await branches.current_id(session)
    p = await service.create_product(session, body, user.id, branch_id)
    return service.strip_cost(ProductDetail.model_validate(p), set(user.effective_permission_codes))


@router.api_route("/{product_id}", methods=["PUT", "PATCH"], response_model=ProductDetail)
async def update_product(
    product_id: int,
    body: ProductEdit,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(CAN_UPDATE),
):
    """Edit an asset that is in stock (ERP-DEV-033): only the fields sent change; a reason
    is required. Tag Number, Purchase ID, purchase line, Dealer, status and creation
    details never change. Recorded in the asset's Change History."""
    codes = set(user.effective_permission_codes)
    p = await editing.edit_product(session, product_id, body, user.id, can_view_cost=service.can_view_cost(codes))
    return service.strip_cost(await service.build_detail(session, p), codes)


@router.get("/{product_id}/gst-bill", response_model=GstBillOut | None)
async def get_gst_bill(product_id: int, session: AsyncSession = Depends(get_session), user: User = Depends(CAN_READ)):
    """The supplier's GST bill of a Non-Tag Entry; its value is a cost, so it needs sale:view_cost."""
    if not service.can_view_cost(set(user.effective_permission_codes)):
        return None
    p = await service.get_product(session, product_id, include_voided=True)
    return await bills.out(session, await gst_bill.of(session, p))


@router.put("/{product_id}/gst-bill", response_model=GstBillOut | None)
async def put_gst_bill(product_id: int, body: gst_bill.StockBillIn, session: AsyncSession = Depends(get_session),
                       user: User = Depends(CAN_UPDATE)):
    """Enter, change, share or take off the GST bill of a Non-Tag Entry, for example when the supplier was paid."""
    if not service.can_view_cost(set(user.effective_permission_codes)):
        raise PermissionDeniedError("The GST bill shows what a piece cost. Your account may not see costs.")
    p = await gst_bill.save(session, product_id, body, user.id)
    return await bills.out(session, await gst_bill.of(session, p))


@router.get("/{product_id}/history", response_model=list[AssetHistoryEntry])
async def product_history(
    product_id: int,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(CAN_READ),
):
    """Change History of an asset: its audit entries, oldest first. Purchase Value figures
    are left out for users without sale:view_cost."""
    entries = await editing.history(session, product_id)
    product = await service.get_product(session, product_id, include_voided=True)
    return editing.history_for(entries, product, service.can_view_cost(set(user.effective_permission_codes)))


@router.delete("/{product_id}", status_code=204)
async def delete_product(
    product_id: int,
    reason: str = Query("", max_length=500),
    session: AsyncSession = Depends(get_session),
    user: User = Depends(CAN_DELETE),
):
    """Void a piece: status 'voided' + reason/user/time, only while in stock. The row
    stays for traceability (Find the Asset) but never counts as stock again."""
    await service.delete_product(session, product_id, user.id, reason=reason)


@router.post("/{product_id}/image", response_model=PhotoOut, status_code=409)
async def upload_image(
    product_id: int,
    session: AsyncSession = Depends(get_session),
    _: User = Depends(CAN_UPDATE),
):
    """Blocked: photos are not uploaded for inventory items (always 409)."""
    await service.reject_update(session, product_id, "changed")
