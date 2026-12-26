"""Dealer Transaction endpoints (ERP-DEV-034): settle dealer balances; history; edit; cancel."""
import datetime as dt

from fastapi import APIRouter, Depends, Header, Query, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import require_permission
from app.common.list_query import MAX_PAGE_SIZE, ListParams
from app.core.config import settings
from app.core.database import get_session
from app.core.exceptions import ValidationError
from app.modules.branches.models import Branch
from app.modules.dealer_transactions import service
from app.modules.dealer_transactions.schemas import (
    DealerOutstanding,
    DealerTxnAmend,
    DealerTxnCancel,
    DealerTxnCreate,
    DealerTxnDetail,
    GstPreview,
    PagedDealerTxns,
    SupplierInvoice,
)
from app.modules.gst import document_views
from app.rbac.models import User

router = APIRouter(prefix="/dealer-transactions", tags=["dealer-transactions"])

CAN_READ = require_permission("dealer_transaction:read")
CAN_CREATE = require_permission("dealer_transaction:create")
CAN_UPDATE = require_permission("dealer_transaction:update")
CAN_CANCEL = require_permission("dealer_transaction:cancel")
# The Add / Edit form reads the outstanding rows: allowed to whoever may view, add or edit.
CAN_SETTLE = require_permission("dealer_transaction:read", "dealer_transaction:create", "dealer_transaction:update")


async def _branch_id(session: AsyncSession) -> int:
    bid = (await session.execute(select(Branch.id).where(Branch.code == settings.default_branch_code))
           ).scalar_one_or_none()
    if bid is None:
        bid = (await session.execute(select(Branch.id).limit(1))).scalar_one_or_none()
    if bid is None:
        raise ValidationError("No branch configured")
    return bid


@router.get("/outstanding", response_model=DealerOutstanding)
async def outstanding(
    dealer_id: int = Query(ge=1),
    exclude_txn_id: int | None = Query(None, ge=1),
    session: AsyncSession = Depends(get_session),
    _: User = Depends(CAN_SETTLE),
):
    """The dealer's balance and outstanding rows (opening balance + posted Credit
    purchases), oldest first. ``exclude_txn_id``: as if that transaction's current
    settlements were not there (the Edit form)."""
    return await service.outstanding(session, dealer_id, exclude_txn_id=exclude_txn_id)


@router.get("", response_model=PagedDealerTxns)
async def list_transactions(
    search: str | None = None,
    sort_by: str | None = None,
    sort_dir: str = Query("desc", pattern="^(asc|desc)$"),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=MAX_PAGE_SIZE),
    date_from: dt.date | None = None,
    date_to: dt.date | None = None,
    txn_no: str | None = None,
    dealer_id: int | None = Query(None, ge=1),
    dealer_name: str | None = None,
    contact_number: str | None = None,
    direction: str | None = Query(None, pattern="^(pay|receive|adjust)$"),
    status: str | None = Query(None, pattern="^(active|cancelled)$"),
    session: AsyncSession = Depends(get_session),
    _: User = Depends(CAN_READ),
):
    params = ListParams(search=search, sort_by=sort_by or "txn_date", sort_dir=sort_dir, page=page,
                        page_size=page_size)
    panel = service.TxnFilters(date_from=date_from, date_to=date_to, txn_no=txn_no, dealer_id=dealer_id,
                               dealer_name=dealer_name, contact_number=contact_number, direction=direction,
                               status=status)
    rows, total, summary = await service.list_transactions(session, params, panel)
    return PagedDealerTxns(items=rows, total=total, page=page, page_size=page_size, summary=summary)


@router.get("/{txn_id}", response_model=DealerTxnDetail)
async def get_transaction(txn_id: int, session: AsyncSession = Depends(get_session), _: User = Depends(CAN_READ)):
    return await service.detail(session, txn_id)


@router.get("/{txn_id}/documents", response_model=list[document_views.DocumentRow])
async def documents(txn_id: int, session: AsyncSession = Depends(get_session), _: User = Depends(CAN_READ)):
    """The Metal Invoices, credit and debit notes of a silver entry."""
    return await document_views.of_source(session, dealer_transaction_id=txn_id)


@router.post("", response_model=DealerTxnDetail, status_code=201)
async def create_transaction(
    body: DealerTxnCreate,
    response: Response,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    session: AsyncSession = Depends(get_session),
    user: User = Depends(CAN_CREATE),
):
    """Save a settlement. ``Idempotency-Key`` (required): one key per new transaction; a
    retry with the same key returns the saved transaction (header Idempotent-Replayed)."""
    txn_id, replayed = await service.create(session, body, user.id, await _branch_id(session),
                                            idempotency_key=idempotency_key)
    if replayed:
        response.headers["Idempotent-Replayed"] = "true"
    return await service.detail(session, txn_id)


@router.post("/gst-preview", response_model=GstPreview)
async def preview_new_gst(body: DealerTxnCreate, session: AsyncSession = Depends(get_session), _: User = Depends(CAN_CREATE)):
    """The GST and the tax documents this new entry would make (GST Phase 1B). Nothing is saved."""
    return await service.gst_preview(session, body, direction=body.direction)


@router.post("/{txn_id}/gst-preview", response_model=GstPreview)
async def preview_amended_gst(txn_id: int, body: DealerTxnAmend, session: AsyncSession = Depends(get_session),
                              _: User = Depends(CAN_UPDATE)):
    return await service.gst_preview(session, body, txn_id=txn_id)


@router.post("/{txn_id}/supplier-invoice", response_model=DealerTxnDetail)
async def add_supplier_invoice(txn_id: int, body: SupplierInvoice, session: AsyncSession = Depends(get_session),
                               user: User = Depends(CAN_UPDATE)):
    """The dealer's invoice number and date, when it arrives after the silver."""
    return await service.detail(session, await service.supplier_invoice(session, txn_id, body, user.id))


@router.put("/{txn_id}", response_model=DealerTxnDetail)
async def amend_transaction(txn_id: int, body: DealerTxnAmend, session: AsyncSession = Depends(get_session),
                            user: User = Depends(CAN_UPDATE)):
    """Edit (reason required): reverses the current entries and posts the new version."""
    return await service.detail(session, await service.amend(session, txn_id, body, user.id))


@router.post("/{txn_id}/cancel", response_model=DealerTxnDetail)
async def cancel_transaction(txn_id: int, body: DealerTxnCancel, session: AsyncSession = Depends(get_session),
                             user: User = Depends(CAN_CANCEL)):
    """Cancel (reason required): reverses the current entries. Final."""
    return await service.detail(session, await service.cancel(session, txn_id, body, user.id))
