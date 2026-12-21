"""Coupon Code endpoints (ERP-DEV-093). Codes are sent whole only to holders of ``coupon:print``, except the code in use on
a bill to whoever may see that bill."""
import datetime as dt
from typing import Literal

from fastapi import APIRouter, Depends, Header, Query, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import require_permission
from app.common.list_query import MAX_PAGE_SIZE, SortParams
from app.core.database import get_session
from app.core.uploads import file_response
from app.modules.coupons import changes, codes, lots, printing, redemption, reports
from app.modules.coupons.schemas import (
    CancelCoupon, CancelRemaining, CodeFormatOut, CodeFormatSave, CouponBill, CouponCheck, CouponList, CouponOffer, CouponOnBill,
    CouponReport, DesignOut, DesignSave, FoundList, HandoverIn, HistoryEntry, LotDetail, LotIn, LotList, NoteUpdate, OutcomeIn, PrintIn, PrintPreview, PrintRequestOut,
    RedemptionList, TermsUpdate,
)
from app.modules.sales import service as sales
from app.modules.sales.schemas import SaleDetail
from app.rbac.models import User

router = APIRouter(prefix="/coupons", tags=["coupons"])

# Whoever works with lots sees them.
LOTS = ("coupon:read", "coupon:generate", "coupon:print", "coupon:edit", "coupon:cancel", "coupon:cancel_printed")
READ = require_permission(*LOTS)
FIND = require_permission(*LOTS, "coupon_history:read")
GENERATE = require_permission("coupon:generate")
PRINT = require_permission("coupon:print")
EDIT = require_permission("coupon:edit")
CANCEL = require_permission("coupon:cancel")
CANCEL_PRINTED = require_permission("coupon:cancel_printed")
REDEEM = require_permission("coupon:redeem")          # used together with BILL
BILL = require_permission("sale:create")
VIEW_BILL = require_permission("sale:read", "sale:create")          # as GET /sales/{id} and its invoice
HISTORY = require_permission("coupon_history:read")
FORMAT = require_permission("coupon_settings:manage")
DESIGN = require_permission("print_settings:manage")
READ_DESIGN = require_permission("print_settings:manage", "coupon:print")
Session = Depends(get_session)
Key = Header(default=None, alias="Idempotency-Key")


def _has(user: User, code: str) -> bool:
    mine = user.effective_permission_codes
    return "*" in mine or code in mine


def _full_codes(user: User) -> bool:
    return _has(user, "coupon:print")


def sort_params(sort_by: str | None = Query(None, max_length=40),
                sort_dir: str = Query("asc", pattern="^(asc|desc)$")) -> SortParams:
    return SortParams(sort_by=sort_by, sort_dir=sort_dir)


# ----------------------------------------------------------------- settings
@router.get("/format", response_model=CodeFormatOut)
async def get_format(session: AsyncSession = Session, _: User = Depends(FORMAT)):
    return await codes.current(session)


@router.put("/format", response_model=CodeFormatOut)
async def save_format(body: CodeFormatSave, session: AsyncSession = Session, user: User = Depends(FORMAT)):
    return await codes.save(session, body, user.id)


@router.get("/design", response_model=DesignOut)
async def get_design(session: AsyncSession = Session, _: User = Depends(READ_DESIGN)):
    return await printing.design(session)


@router.put("/design", response_model=DesignOut)
async def save_design(body: DesignSave, session: AsyncSession = Session, user: User = Depends(DESIGN)):
    return await printing.save_design(session, body.base_version, body.design, user.id)


@router.get("/logo")
async def get_logo(session: AsyncSession = Session, _: User = Depends(READ_DESIGN)):
    """The shop logo of the Bill Print Configuration, for people who print coupons."""
    return file_response(await printing.logo_path(session), download_name="logo", attachment=False)


# ----------------------------------------------------------------- lots
@router.get("/lots", response_model=LotList)
async def list_lots(search: str | None = Query(None, max_length=120), date_from: dt.date | None = None,
                    date_to: dt.date | None = None, page: int = Query(1, ge=1),
                    page_size: int = Query(50, ge=1, le=MAX_PAGE_SIZE), sort: SortParams = Depends(sort_params),
                    session: AsyncSession = Session, _: User = Depends(READ)):
    return await lots.list_lots(session, search=search, date_from=date_from, date_to=date_to, page=page,
                                page_size=page_size, sort=sort)


@router.post("/lots", response_model=LotDetail, status_code=201)
async def generate(body: LotIn, response: Response, key: str | None = Key, session: AsyncSession = Session,
                   user: User = Depends(GENERATE)):
    """``Idempotency-Key`` (required): a repeat with the same key returns the same lot (200)."""
    lot_id, replayed = await lots.generate(session, body, user.id, key)
    if replayed:
        response.status_code = 200
    return await lots.detail(session, lot_id)


@router.get("/lots/{lot_id}", response_model=LotDetail)
async def get_lot(lot_id: int, session: AsyncSession = Session, _: User = Depends(READ)):
    return await lots.detail(session, lot_id)


@router.get("/lots/{lot_id}/coupons", response_model=CouponList)
async def list_coupons(lot_id: int, state: Literal["unprinted", "in_print", "printed", "cancelled"] | None = None,
                       page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=MAX_PAGE_SIZE),
                       sort: SortParams = Depends(sort_params), session: AsyncSession = Session,
                       user: User = Depends(READ)):
    return await lots.list_coupons(session, lot_id, state=state, full_codes=_full_codes(user),
                                   page=page, page_size=page_size, sort=sort)


@router.put("/lots/{lot_id}/terms", response_model=LotDetail)
async def edit_terms(lot_id: int, body: TermsUpdate, session: AsyncSession = Session, user: User = Depends(EDIT)):
    await changes.edit_terms(session, lot_id, body, user.id)
    return await lots.detail(session, lot_id)


@router.put("/lots/{lot_id}/note", response_model=LotDetail)
async def edit_note(lot_id: int, body: NoteUpdate, session: AsyncSession = Session, user: User = Depends(EDIT)):
    await changes.edit_note(session, lot_id, body.note, user.id)
    return await lots.detail(session, lot_id)


@router.post("/lots/{lot_id}/cancel-remaining", response_model=LotDetail)
async def cancel_remaining(lot_id: int, body: CancelRemaining, session: AsyncSession = Session,
                           user: User = Depends(CANCEL)):
    await changes.cancel_remaining(session, lot_id, body.expected_count, body.reason, user.id)
    return await lots.detail(session, lot_id)


@router.post("/{coupon_id}/cancel", response_model=LotDetail)
async def cancel_printed(coupon_id: int, body: CancelCoupon, session: AsyncSession = Session,
                         user: User = Depends(CANCEL_PRINTED)):
    return await lots.detail(session, await changes.cancel_printed(session, coupon_id, body.reason, user.id))


@router.get("/{coupon_id}/history", response_model=list[HistoryEntry])
async def coupon_history(coupon_id: int, session: AsyncSession = Session, _: User = Depends(HISTORY)):
    return await lots.history(session, coupon_id)


# ----------------------------------------------------------------- printing
@router.post("/lots/{lot_id}/print-preview", response_model=PrintPreview)
async def print_preview(lot_id: int, body: PrintIn, session: AsyncSession = Session, _: User = Depends(PRINT)):
    """Read-only: what Print would send now."""
    return await printing.preview(session, lot_id, body)


@router.post("/lots/{lot_id}/print-requests", response_model=PrintRequestOut, status_code=201)
async def request_print(lot_id: int, body: PrintIn, response: Response, key: str | None = Key,
                        session: AsyncSession = Session, user: User = Depends(PRINT)):
    """``Idempotency-Key`` (required): a repeat with the same key returns the same request (200)."""
    request_id, replayed = await printing.create(session, lot_id, body, user.id, key)
    if replayed:
        response.status_code = 200
    return await printing.get(session, request_id)


@router.get("/print-requests/{request_id}", response_model=PrintRequestOut)
async def get_print(request_id: int, session: AsyncSession = Session, _: User = Depends(PRINT)):
    return await printing.get(session, request_id)


@router.post("/print-requests/{request_id}/handover", response_model=PrintRequestOut)
async def handover(request_id: int, body: HandoverIn, session: AsyncSession = Session, user: User = Depends(PRINT)):
    """Recorded just before the page opens the print dialog."""
    await printing.handover(session, request_id, body.page_token, user.id)
    return await printing.get(session, request_id)


@router.post("/print-requests/{request_id}/outcome", response_model=PrintRequestOut)
async def outcome(request_id: int, body: OutcomeIn, session: AsyncSession = Session, user: User = Depends(PRINT)):
    await printing.outcome(session, request_id, body, user.id)
    return await printing.get(session, request_id)


# ----------------------------------------------------------------- finding and reports
@router.get("/find", response_model=FoundList)
async def find_coupons(search: str = Query(min_length=1, max_length=40), page: int = Query(1, ge=1),
                       page_size: int = Query(50, ge=1, le=MAX_PAGE_SIZE), sort: SortParams = Depends(sort_params),
                       session: AsyncSession = Session, user: User = Depends(FIND)):
    """A whole coupon code or a lot number. Bills and customers only with ``coupon_history:read``."""
    return await reports.find(session, search, full_codes=_full_codes(user), details=_has(user, "coupon_history:read"),
                              page=page, page_size=page_size, sort=sort)


@router.get("/report", response_model=CouponReport)
async def coupon_report(date_from: dt.date, date_to: dt.date, by: Literal["lot", "day"] = "lot",
                        search: str | None = Query(None, max_length=120), page: int = Query(1, ge=1),
                        page_size: int = Query(50, ge=1, le=MAX_PAGE_SIZE), sort: SortParams = Depends(sort_params),
                        session: AsyncSession = Session, _: User = Depends(READ)):
    return await reports.report(session, date_from=date_from, date_to=date_to, by=by, search=search, page=page,
                                page_size=page_size, sort=sort)


@router.get("/redemptions", response_model=RedemptionList)
async def list_redemptions(date_from: dt.date, date_to: dt.date, state: Literal["used", "reversed"] | None = None,
                           search: str | None = Query(None, max_length=120), page: int = Query(1, ge=1),
                           page_size: int = Query(50, ge=1, le=MAX_PAGE_SIZE), sort: SortParams = Depends(sort_params),
                           session: AsyncSession = Session, user: User = Depends(HISTORY)):
    return await reports.redemptions(session, date_from=date_from, date_to=date_to, state=state, search=search,
                                     full_codes=_full_codes(user), page=page, page_size=page_size, sort=sort)


# ----------------------------------------------------------------- use on a bill
@router.post("/check", response_model=CouponOffer, dependencies=[Depends(BILL)])
async def check_coupon(body: CouponCheck, session: AsyncSession = Session, user: User = Depends(REDEEM)):
    """Can this coupon be used on the bill on the screen? It changes nothing; a refused code is recorded."""
    return await redemption.check(session, body, user)


@router.get("/by-bill/{sale_id}", response_model=CouponOnBill | None)
async def bill_coupon(sale_id: int, session: AsyncSession = Session, user: User = Depends(VIEW_BILL)):
    """The coupon of a saved bill, or null. The bill's own figures already hold its amount."""
    return await redemption.on_saved_bill(session, sale_id, full_codes=_full_codes(user))


@router.post("/bills", response_model=SaleDetail, status_code=201, dependencies=[Depends(BILL)])
async def create_bill(body: CouponBill, response: Response, key: str | None = Key, session: AsyncSession = Session,
                      user: User = Depends(REDEEM)):
    """Save a new bill with a coupon, both or neither. Same ``Idempotency-Key`` rule and answer as ``POST /sales``."""
    sale_id, replayed = await redemption.create_bill(session, body, user, idempotency_key=key)
    if replayed:
        response.headers["Idempotent-Replayed"] = "true"
    return await sales.detail(session, sale_id, user)
