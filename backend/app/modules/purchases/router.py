"""Dealer Purchase endpoints."""
import datetime as dt

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import require_permission
from app.common.list_query import MAX_PAGE_SIZE, ListParams
from app.core.config import settings
from app.core.database import get_session
from app.core.exceptions import NotFoundError, ValidationError
from app.core.uploads import discard, file_response, store_image
from app.modules.branches.models import Branch
from app.modules.dealers.models import Dealer
from app.modules.gst import document_views
from app.modules.purchase_returns import dealer_notes
from app.modules.purchase_returns.credit_notes import CreditNoteCancel
from app.modules.purchases import service, silver
from app.modules.purchases.schemas import (
    ChangeLogOut,
    PurchaseAmend,
    PurchaseCancel,
    DealerCrDr,
    PagedPurchases,
    PhotoOut,
    PurchaseCreate,
    PurchaseDetail,
    PurchasePost,
    SilverPreview,
    SilverPreviewIn,
    PurchaseUpdate,
)
from app.rbac.models import User

router = APIRouter(prefix="/purchases", tags=["purchases"])

CAN_READ = require_permission("purchase:read")
CAN_CREATE = require_permission("purchase:create")
CAN_UPDATE = require_permission("purchase:update")
CAN_POST = require_permission("purchase:post")
CAN_AMEND = require_permission("purchase:amend")
CAN_CANCEL = require_permission("purchase:cancel")
CAN_DELETE = require_permission("purchase:delete")


async def _default_branch(session: AsyncSession) -> Branch:
    branch = (
        await session.execute(select(Branch).where(Branch.code == settings.default_branch_code))
    ).scalar_one_or_none()
    if branch is None:
        branch = (await session.execute(select(Branch).limit(1))).scalar_one_or_none()
    if branch is None:
        raise ValidationError("No branch configured")
    return branch


@router.get("", response_model=PagedPurchases)
async def list_purchases(
    search: str | None = None,
    sort_by: str | None = None,
    sort_dir: str = Query("desc", pattern="^(asc|desc)$"),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=MAX_PAGE_SIZE),
    # Filter panel (ERP-DEV-012): all given filters must match (AND).
    date_from: dt.date | None = None,
    date_to: dt.date | None = None,
    receipt_no: str | None = None,
    dealer_name: str | None = None,
    dealer_id: int | None = Query(None, ge=1),   # the searchable Dealer filter (owner 2026-12-22)
    short_code: str | None = None,
    contact_number: str | None = None,
    product_type_id: int | None = Query(None, ge=1),
    invoice_no: str | None = None,
    status: str | None = Query(None, pattern="^(draft|posted|cancelled)$"),
    # Earlier names of some of the same filters, still accepted.
    f_receipt_no: str | None = None,
    f_invoice_no: str | None = None,
    f_dealer: str | None = None,
    f_status: str | None = Query(None, pattern="^(draft|posted|cancelled)$"),
    session: AsyncSession = Depends(get_session),
    _: User = Depends(CAN_READ),
):
    params = ListParams(
        search=search, sort_by=sort_by or "transaction_date", sort_dir=sort_dir,
        page=page, page_size=page_size,
    )
    panel = service.PurchaseFilters(
        date_from=date_from, date_to=date_to, receipt_no=receipt_no or f_receipt_no,
        dealer_name=dealer_name or f_dealer, dealer_id=dealer_id, short_code=short_code, contact_number=contact_number,
        product_type_id=product_type_id, invoice_no=invoice_no or f_invoice_no, status=status or f_status,
    )
    rows, total, summary = await service.list_purchases(session, params, panel=panel)
    return PagedPurchases(items=rows, total=total, page=page, page_size=page_size, summary=summary)


@router.get("/dealer/{dealer_id}/balance", response_model=DealerCrDr)
async def dealer_balance(
    dealer_id: int,
    session: AsyncSession = Depends(get_session),
    _: User = Depends(CAN_READ),
):
    d = (
        await session.execute(select(Dealer).where(Dealer.id == dealer_id, Dealer.is_deleted.is_(False)))
    ).scalar_one_or_none()
    if d is None:
        raise NotFoundError("Dealer not found")
    # Opening position (dealer master) + every dealer ledger entry.
    return await service.dealer_balance(session, d)


@router.get("/{purchase_id}", response_model=PurchaseDetail)
async def get_purchase(
    purchase_id: int,
    session: AsyncSession = Depends(get_session),
    _: User = Depends(CAN_READ),
):
    purchase = await service.get_purchase(session, purchase_id)
    return await service.build_detail(session, purchase)


@router.get("/{purchase_id}/history", response_model=list[ChangeLogOut])
async def purchase_history(
    purchase_id: int,
    session: AsyncSession = Depends(get_session),
    _: User = Depends(CAN_READ),
):
    """Field-level change history (posting, amendments, deletion)."""
    return await service.history(session, purchase_id)


@router.get("/{purchase_id}/documents", response_model=list[document_views.DocumentRow])
async def purchase_documents(purchase_id: int, session: AsyncSession = Depends(get_session), _: User = Depends(CAN_READ)):
    """The Self-Invoice of a reverse charge purchase, and the Metal Invoice and notes of the silver given on a Cash and
    Carry purchase, with their revisions."""
    out = await document_views.of_source(session, purchase_id=purchase_id)
    for t in await silver.entries(session, purchase_id):
        out += await document_views.of_source(session, dealer_transaction_id=t.id)
    return out


@router.post("", response_model=PurchaseDetail, status_code=201)
async def create_purchase(
    body: PurchaseCreate,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(CAN_CREATE),
):
    """Create a DRAFT purchase (the Purchase ID is issued on posting)."""
    branch = await _default_branch(session)
    purchase = await service.create_purchase(session, body, user.id, branch.id)
    return await service.build_detail(session, purchase)


@router.put("/{purchase_id}", response_model=PurchaseDetail)
async def update_purchase(
    purchase_id: int,
    body: PurchaseUpdate,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(CAN_UPDATE),
):
    """Edit a DRAFT. A posted purchase is locked (409) — use the amend endpoint."""
    purchase = await service.update_draft(session, purchase_id, body, user.id)
    return await service.build_detail(session, purchase)


@router.post("/{purchase_id}/post", response_model=PurchaseDetail)
async def post_purchase(
    purchase_id: int,
    body: PurchasePost | None = None,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(CAN_POST),
):
    """DRAFT -> POSTED: validates, issues the Purchase ID and locks the purchase."""
    branch = await _default_branch(session)
    purchase = await service.post_purchase(session, purchase_id, user.id, branch.code, body)
    return await service.build_detail(session, purchase)


@router.post("/silver-preview", response_model=SilverPreview)
async def preview_silver(
    body: SilverPreviewIn,
    session: AsyncSession = Depends(get_session),
    _: User = Depends(require_permission("purchase:create", "purchase:update", "purchase:post", "purchase:amend")),
):
    """The Metal Invoice of silver given on a Cash and Carry purchase. Nothing is saved."""
    return await service.preview_silver(session, body)


@router.put("/{purchase_id}/amend", response_model=PurchaseDetail)
async def amend_purchase(
    purchase_id: int,
    body: PurchaseAmend,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(CAN_AMEND),
):
    """Controlled amendment of a POSTED purchase (authorised roles only, audited)."""
    purchase = await service.amend_purchase(session, purchase_id, body, user.id)
    return await service.build_detail(session, purchase)


@router.delete("/{purchase_id}", status_code=204)
async def delete_purchase(
    purchase_id: int,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(CAN_DELETE),
):
    """Drafts only. A posted purchase is cancelled (409 here)."""
    await service.delete_purchase(session, purchase_id, user.id)


@router.post("/{purchase_id}/cancel", response_model=PurchaseDetail)
async def cancel_purchase(
    purchase_id: int,
    body: PurchaseCancel,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(CAN_CANCEL),
):
    """Controlled cancellation of a POSTED purchase: kept for history, tagged
    in-stock pieces reversed out of live stock, fully audited."""
    purchase = await service.cancel_purchase(session, purchase_id, user.id, reason=body.reason)
    return await service.build_detail(session, purchase)


@router.post("/{purchase_id}/image", response_model=PhotoOut)
async def upload_image(
    purchase_id: int,
    file: UploadFile = File(...),
    reason: str = Form(""),
    session: AsyncSession = Depends(get_session),
    user: User = Depends(require_permission("purchase:update", "purchase:amend")),
):
    """Bill image: JPEG/PNG/WebP only, validated and re-encoded; stored privately."""
    await service.get_purchase(session, purchase_id)
    key = await store_image(file, "purchase_images", purchase_id)
    try:
        await service.set_image(
            session, purchase_id, key, user.id, perms=user.effective_permission_codes, reason=reason,
        )
    except Exception:
        discard(key)  # refused (locked / cancelled / no permission): don't keep the file
        raise
    return PhotoOut(path=service.image_url(purchase_id, key))


@router.get("/{purchase_id}/image")
async def get_image(
    purchase_id: int,
    session: AsyncSession = Depends(get_session),
    _: User = Depends(CAN_READ),
):
    """The bill image (authenticated; never a public URL)."""
    purchase = await service.get_purchase(session, purchase_id)
    name = f"{purchase.receipt_no or f'purchase-{purchase.id}'}-bill"
    return file_response(purchase.image_path, download_name=name, attachment=False)


# ------------------------------------------------------------------ the dealer's credit or debit note for a changed price
@router.get("/{purchase_id}/dealer-notes", response_model=dealer_notes.PurchaseNotesOut)
async def list_dealer_notes(purchase_id: int, session: AsyncSession = Depends(get_session), _: User = Depends(CAN_READ)):
    return await dealer_notes.of_purchase(session, purchase_id)


@router.post("/{purchase_id}/dealer-notes", response_model=dealer_notes.PurchaseNotesOut, status_code=201)
async def add_dealer_note(purchase_id: int, body: dealer_notes.PurchaseNoteIn, session: AsyncSession = Depends(get_session),
                          user: User = Depends(CAN_AMEND)):
    """Linked to the purchase after it was amended; it moves no money."""
    await dealer_notes.add_to_purchase(session, purchase_id, body, user.id)
    return await dealer_notes.of_purchase(session, purchase_id)


@router.post("/{purchase_id}/dealer-notes/{note_id}/cancel", response_model=dealer_notes.PurchaseNotesOut)
async def cancel_dealer_note(purchase_id: int, note_id: int, body: CreditNoteCancel, session: AsyncSession = Depends(get_session),
                             user: User = Depends(CAN_AMEND)):
    await dealer_notes.cancel_on_purchase(session, purchase_id, note_id, body.reason, user.id)
    return await dealer_notes.of_purchase(session, purchase_id)
