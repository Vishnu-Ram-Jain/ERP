"""Purchase Return endpoints (owner-approved design, 2026-12-16)."""
import datetime as dt

from fastapi import APIRouter, Depends, Header, Query, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import require_permission
from app.common.list_query import MAX_PAGE_SIZE, ListParams
from app.core.database import get_session
from app.modules.branches import service as branches
from app.modules.purchase_returns import credit_notes, dealer_notes, service
from app.modules.purchase_returns.schemas import (
    BatchOut,
    LotOut,
    PagedReturns,
    PieceOut,
    PreviewOut,
    ReturnAmend,
    ReturnCancel,
    ReturnCreate,
    ReturnDetail,
    ReturnPreview,
)
from app.rbac.models import User

router = APIRouter(prefix="/purchase-returns", tags=["purchase-returns"])

CAN_READ = require_permission("purchase_return:read")
CAN_CREATE = require_permission("purchase_return:create")
CAN_UPDATE = require_permission("purchase_return:update")
CAN_CANCEL = require_permission("purchase_return:cancel")
# The Add / Edit screens look up pieces and lots and preview the settlement.
CAN_PREPARE = require_permission("purchase_return:create", "purchase_return:update")


@router.get("/piece", response_model=PieceOut)
async def piece(tag: str = Query(min_length=1, max_length=60), session: AsyncSession = Depends(get_session),
                _: User = Depends(CAN_PREPARE)):
    """A scanned Tag Number: the piece, or why it cannot be returned."""
    return await service.piece_for_tag(session, tag)


@router.get("/lot", response_model=LotOut)
async def lot(receipt_no: str = Query(min_length=1, max_length=40), return_id: int | None = Query(None, ge=1),
              session: AsyncSession = Depends(get_session), _: User = Depends(CAN_PREPARE)):
    """A purchase by Purchase ID: its lines (tagged / sold / returned / pending), eligible
    pieces and cost reconciliation. ``return_id``: as an edit of that return."""
    return await service.lot(session, receipt_no, return_id=return_id)


@router.post("/preview", response_model=PreviewOut)
async def preview(body: ReturnPreview, session: AsyncSession = Depends(get_session), _: User = Depends(CAN_PREPARE)):
    """Check and calculate the returns without saving."""
    return PreviewOut(blocks=await service.preview(session, body.dealers, return_id=body.return_id))


@router.get("", response_model=PagedReturns)
async def list_returns(
    search: str | None = None,
    sort_by: str | None = None,
    sort_dir: str = Query("desc", pattern="^(asc|desc)$"),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=MAX_PAGE_SIZE),
    date_from: dt.date | None = None,
    date_to: dt.date | None = None,
    dealer_id: int | None = Query(None, ge=1),
    short_code: str | None = None,
    contact_number: str | None = None,
    return_no: str | None = None,
    receipt_no: str | None = None,
    tag_number: str | None = None,
    category_id: int | None = Query(None, ge=1),
    subcategory_id: int | None = Query(None, ge=1),
    method: str | None = Query(None, pattern="^(gross|pure|value|metal_value)$"),
    status: str | None = Query(None, pattern="^(active|cancelled)$"),
    session: AsyncSession = Depends(get_session),
    _: User = Depends(CAN_READ),
):
    params = ListParams(search=search, sort_by=sort_by or "return_date", sort_dir=sort_dir, page=page,
                        page_size=page_size)
    panel = service.ReturnFilters(
        date_from=date_from, date_to=date_to, dealer_id=dealer_id, short_code=short_code,
        contact_number=contact_number, return_no=return_no, receipt_no=receipt_no, tag_number=tag_number,
        category_id=category_id, subcategory_id=subcategory_id, method=method, status=status)
    rows, total, summary = await service.list_returns(session, params, panel)
    return PagedReturns(items=rows, total=total, page=page, page_size=page_size, summary=summary)


@router.get("/batches/{batch_id}", response_model=BatchOut)
async def get_batch(batch_id: int, session: AsyncSession = Depends(get_session), _: User = Depends(CAN_READ)):
    """Every return of one submission (Print All)."""
    return await service.batch(session, batch_id)


@router.get("/{return_id}", response_model=ReturnDetail)
async def get_return(return_id: int, session: AsyncSession = Depends(get_session), _: User = Depends(CAN_READ)):
    return await service.detail(session, return_id)


@router.get("/{return_id}/credit-notes", response_model=credit_notes.CreditNotesOut)
async def list_credit_notes(return_id: int, session: AsyncSession = Depends(get_session), _: User = Depends(CAN_READ)):
    """The dealer's GST credit notes for these goods, and whether one is still awaited."""
    return await credit_notes.of_return(session, return_id)


@router.post("/{return_id}/credit-notes", response_model=credit_notes.CreditNotesOut, status_code=201)
async def add_credit_note(return_id: int, body: credit_notes.CreditNoteIn, session: AsyncSession = Depends(get_session),
                          user: User = Depends(CAN_UPDATE)):
    await dealer_notes.add(session, return_id, body, user.id)
    return await credit_notes.of_return(session, return_id)


@router.post("/{return_id}/credit-notes/{note_id}/post", response_model=credit_notes.CreditNotesOut)
async def post_credit_note(return_id: int, note_id: int, session: AsyncSession = Depends(get_session), user: User = Depends(CAN_UPDATE)):
    """A note recorded before its GST was taken off the dealer's account."""
    await dealer_notes.post(session, return_id, note_id, user.id)
    return await credit_notes.of_return(session, return_id)


@router.post("/{return_id}/credit-notes/{note_id}/cancel", response_model=credit_notes.CreditNotesOut)
async def cancel_credit_note(return_id: int, note_id: int, body: credit_notes.CreditNoteCancel,
                             session: AsyncSession = Depends(get_session), user: User = Depends(CAN_UPDATE)):
    await dealer_notes.cancel(session, return_id, note_id, body.reason, user.id)
    return await credit_notes.of_return(session, return_id)


@router.post("", response_model=BatchOut, status_code=201)
async def create_returns(
    body: ReturnCreate,
    response: Response,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    session: AsyncSession = Depends(get_session),
    user: User = Depends(CAN_CREATE),
):
    """Save one submission: one return per dealer, all or nothing. ``Idempotency-Key``
    (required): a retry with the same key returns the saved returns (Idempotent-Replayed)."""
    batch_id, replayed = await service.create(session, body, user.id, await branches.current_id(session),
                                              idempotency_key=idempotency_key)
    if replayed:
        response.headers["Idempotent-Replayed"] = "true"
    return await service.batch(session, batch_id)


@router.put("/{return_id}", response_model=ReturnDetail)
async def amend_return(return_id: int, body: ReturnAmend, session: AsyncSession = Depends(get_session),
                       user: User = Depends(CAN_UPDATE)):
    """Edit (reason required): a new version; only the remark while a Receive settles it."""
    return await service.detail(session, await service.amend(session, return_id, body, user.id))


@router.post("/{return_id}/cancel", response_model=ReturnDetail)
async def cancel_return(return_id: int, body: ReturnCancel, session: AsyncSession = Depends(get_session),
                        user: User = Depends(CAN_CANCEL)):
    """Cancel (reason required): reverses the entries and brings the pieces back to stock."""
    return await service.detail(session, await service.cancel(session, return_id, body, user.id))
