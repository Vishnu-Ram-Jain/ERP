"""Savings Scheme endpoints (Batch A). Every permission is checked here, on the server; none is
given to the Employee role automatically (the Admin ticks them per user)."""
import datetime as dt

from fastapi import APIRouter, Depends, Header, Query, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import require_permission
from app.common.dates import business_today
from app.common.list_query import MAX_PAGE_SIZE, ListParams
from app.core.database import get_session
from app.modules.schemes import closure, quote, reports, service, transfers
from app.modules.sales.schemas import SaleCreate
from app.modules.schemes.models import SchemeGiftIssue
from app.modules.schemes.schemas import CustomerStatement, SchemeDashboard
from app.modules.schemes.schemas import (
    ChitCreate, ChitDetail, CloseIn, OpenDisbursement, TransferIn, ClosurePreview, DisbursementVoucher, RefundIn, ChitUpdate, CredibilityIn, DueOffsetIn, GiftIn, PagedChits, Passbook, PaymentCorrect,
    PaymentIn, PaymentReceipt, PaymentVersionOut, RateOut, ReasonIn, SchemeTypeIn, SchemeTypeOut,
)
from app.rbac.models import User

router = APIRouter(prefix="/schemes", tags=["schemes"])
READ = require_permission("scheme:read")
TYPE_MANAGE = require_permission("scheme_type:manage")
ENROL = require_permission("scheme:enrol")
UPDATE = require_permission("scheme:update")
DUE = require_permission("scheme:due_update")
CANCEL = require_permission("scheme:cancel")
COLLECT = require_permission("scheme:collect")
EDIT_PAY = require_permission("scheme:payment_edit")
VOID_PAY = require_permission("scheme:payment_cancel")
GIFT = require_permission("scheme_gift:issue")
GIFT_CANCEL = require_permission("scheme_gift:cancel")
CLOSE = require_permission("scheme:close")
CLOSE_CANCEL = require_permission("scheme:close_cancel")
REFUND = require_permission("scheme:refund")
PICK = require_permission("scheme:read", "sale:create", "order:update")     # any one: see what a customer can use
BILL = require_permission("sale:create")
ORDER_ADVANCE = require_permission("order:update")


def Key():
    return Header(default=None, alias="Idempotency-Key")


# ------------------------------------------------------------------ scheme types
@router.get("/types", response_model=list[SchemeTypeOut])
async def list_types(status: str | None = Query(None, pattern="^(draft|active|stopped)$"),
                     session: AsyncSession = Depends(get_session), _: User = Depends(READ)):
    return await service.list_types(session, status=status)


@router.get("/types/{type_id}", response_model=SchemeTypeOut)
async def get_type(type_id: int, session: AsyncSession = Depends(get_session), _: User = Depends(READ)):
    return await service._type_out(session, await service.get_type(session, type_id))


@router.post("/types", response_model=SchemeTypeOut, status_code=201)
async def create_type(body: SchemeTypeIn, session: AsyncSession = Depends(get_session), user: User = Depends(TYPE_MANAGE)):
    tid = await service.save_type(session, body, user)
    return await service._type_out(session, await service.get_type(session, tid))


@router.put("/types/{type_id}", response_model=SchemeTypeOut)
async def update_type(type_id: int, body: SchemeTypeIn, session: AsyncSession = Depends(get_session),
                      user: User = Depends(TYPE_MANAGE)):
    await service.save_type(session, body, user, type_id)
    session.expire_all()
    return await service._type_out(session, await service.get_type(session, type_id))


@router.get("/rate", response_model=RateOut)
async def day_rate(on: dt.date | None = None, session: AsyncSession = Depends(get_session), _: User = Depends(READ)):
    return await service.rate_for(session, on or business_today())


# ------------------------------------------------------------------ chits
@router.get("/chits", response_model=PagedChits)
async def list_chits(
    search: str | None = None, sort_by: str | None = Query(None, max_length=40),
    sort_dir: str = Query("asc", pattern="^(asc|desc)$"),
    status: str | None = Query(None, pattern="^(active|closed|cancelled)$"),
    progress: str | None = Query(None, pattern="^(overdue|awaiting|matured|maturity_passed)$"),
    gift: str | None = Query(None, pattern="^(issued|pending)$"),
    maturity_from: dt.date | None = None, maturity_to: dt.date | None = None,
    kind: str | None = Query(None, pattern="^(money|weight)$"),
    scheme_type_id: int | None = Query(None, ge=1), customer_id: int | None = Query(None, ge=1),
    employee_id: int | None = Query(None, ge=1), date_from: dt.date | None = None, date_to: dt.date | None = None,
    page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=MAX_PAGE_SIZE),
    session: AsyncSession = Depends(get_session), _: User = Depends(READ),
):
    params = ListParams(search=search, sort_by=sort_by, sort_dir=sort_dir, page=page, page_size=page_size)
    rows, total, summary = await service.list_chits(
        session, params, status=status, scheme_type_id=scheme_type_id, customer_id=customer_id, kind=kind,
        employee_id=employee_id, progress=progress, date_from=date_from, date_to=date_to,
        maturity_from=maturity_from, maturity_to=maturity_to, gift=gift)
    return PagedChits(items=rows, total=total, page=page, page_size=page_size, summary=summary)


@router.post("/chits", response_model=ChitDetail, status_code=201)
async def enrol(body: ChitCreate, response: Response, idempotency_key: str | None = Key(),
                session: AsyncSession = Depends(get_session), user: User = Depends(ENROL)):
    chit_id, replayed = await service.enrol(session, body, user, idempotency_key=idempotency_key)
    if replayed:
        response.status_code = 200
    return await service.detail(session, chit_id)


@router.get("/chits/{chit_id}", response_model=ChitDetail)
async def get_chit(chit_id: int, session: AsyncSession = Depends(get_session), _: User = Depends(READ)):
    return await service.detail(session, chit_id)


async def _detail(session: AsyncSession, chit_id: int) -> ChitDetail:
    session.expire_all()
    return await service.detail(session, chit_id)


@router.put("/chits/{chit_id}", response_model=ChitDetail)
async def update_chit(chit_id: int, body: ChitUpdate, idempotency_key: str | None = Key(),
                      session: AsyncSession = Depends(get_session), user: User = Depends(UPDATE)):
    await service.update_chit(session, chit_id, body, user, key=idempotency_key)
    return await _detail(session, chit_id)


@router.post("/chits/{chit_id}/credibility", response_model=ChitDetail)
async def credibility(chit_id: int, body: CredibilityIn, idempotency_key: str | None = Key(),
                      session: AsyncSession = Depends(get_session), user: User = Depends(UPDATE)):
    await service.set_credibility(session, chit_id, body, user, key=idempotency_key)
    return await _detail(session, chit_id)


@router.post("/chits/{chit_id}/due-offset", response_model=ChitDetail)
async def due_offset(chit_id: int, body: DueOffsetIn, idempotency_key: str | None = Key(),
                     session: AsyncSession = Depends(get_session), user: User = Depends(DUE)):
    await service.set_due_offset(session, chit_id, body, user, key=idempotency_key)
    return await _detail(session, chit_id)


@router.post("/chits/{chit_id}/cancel", response_model=ChitDetail)
async def cancel_chit(chit_id: int, body: ReasonIn, idempotency_key: str | None = Key(),
                      session: AsyncSession = Depends(get_session), user: User = Depends(CANCEL)):
    await service.cancel_chit(session, chit_id, body.reason, user, key=idempotency_key)
    return await _detail(session, chit_id)


@router.get("/chits/{chit_id}/passbook", response_model=Passbook)
async def passbook(chit_id: int, session: AsyncSession = Depends(get_session), _: User = Depends(READ)):
    return await service.passbook(session, chit_id)


# ------------------------------------------------------------------ payments
@router.post("/chits/{chit_id}/payments", response_model=ChitDetail, status_code=201)
async def add_payment(chit_id: int, body: PaymentIn, idempotency_key: str | None = Key(),
                      session: AsyncSession = Depends(get_session), user: User = Depends(COLLECT)):
    await service.add_payment(session, chit_id, body, user, key=idempotency_key)
    return await _detail(session, chit_id)


@router.post("/payments/{payment_id}/correct", response_model=ChitDetail)
async def correct_payment(payment_id: int, body: PaymentCorrect, idempotency_key: str | None = Key(),
                          session: AsyncSession = Depends(get_session), user: User = Depends(EDIT_PAY)):
    await service.correct_payment(session, payment_id, body, user, key=idempotency_key)
    p = await service._payment(session, payment_id)
    return await _detail(session, p.chit_id)


@router.post("/payments/{payment_id}/void", response_model=ChitDetail)
async def void_payment(payment_id: int, body: ReasonIn, idempotency_key: str | None = Key(),
                       session: AsyncSession = Depends(get_session), user: User = Depends(VOID_PAY)):
    await service.void_payment(session, payment_id, body.reason, user, key=idempotency_key)
    p = await service._payment(session, payment_id)
    return await _detail(session, p.chit_id)


@router.get("/payments/{payment_id}/versions", response_model=list[PaymentVersionOut])
async def versions(payment_id: int, session: AsyncSession = Depends(get_session), _: User = Depends(READ)):
    return await service.payment_versions(session, payment_id)


@router.get("/payments/{payment_id}/receipt", response_model=PaymentReceipt)
async def receipt(payment_id: int, session: AsyncSession = Depends(get_session), _: User = Depends(READ)):
    return await service.receipt(session, payment_id)


# ------------------------------------------------------------------ gifts
@router.post("/chits/{chit_id}/gifts", response_model=ChitDetail, status_code=201)
async def issue_gift(chit_id: int, body: GiftIn, idempotency_key: str | None = Key(),
                     session: AsyncSession = Depends(get_session), user: User = Depends(GIFT)):
    await service.issue_gift(session, chit_id, body, user, key=idempotency_key)
    return await _detail(session, chit_id)


@router.post("/gifts/{gift_id}/cancel", response_model=ChitDetail)
async def cancel_gift(gift_id: int, body: ReasonIn, idempotency_key: str | None = Key(),
                      session: AsyncSession = Depends(get_session), user: User = Depends(GIFT_CANCEL)):
    await service.cancel_gift(session, gift_id, body.reason, user, key=idempotency_key)
    g = await session.get(SchemeGiftIssue, gift_id)
    return await _detail(session, g.chit_id)


# ------------------------------------------------------------------ closure (Batch B)
@router.get("/chits/{chit_id}/closure", response_model=ClosurePreview)
async def closure_preview(chit_id: int, session: AsyncSession = Depends(get_session), _: User = Depends(READ)):
    return await closure.preview(session, chit_id)


@router.post("/chits/{chit_id}/close", response_model=ChitDetail)
async def close_chit(chit_id: int, body: CloseIn, idempotency_key: str | None = Key(),
                     session: AsyncSession = Depends(get_session), user: User = Depends(CLOSE)):
    await closure.close(session, chit_id, body, user, key=idempotency_key)
    return await _detail(session, chit_id)


@router.post("/disbursements/{disb_id}/cancel", response_model=ChitDetail)
async def cancel_closure(disb_id: int, body: ReasonIn, idempotency_key: str | None = Key(),
                         session: AsyncSession = Depends(get_session), user: User = Depends(CLOSE_CANCEL)):
    await closure.cancel_closure(session, disb_id, body.reason, user, key=idempotency_key)
    return await _detail(session, (await closure._disbursement(session, disb_id)).chit_id)


@router.post("/disbursements/{disb_id}/refund", response_model=ChitDetail)
async def refund(disb_id: int, body: RefundIn, idempotency_key: str | None = Key(),
                 session: AsyncSession = Depends(get_session), user: User = Depends(REFUND)):
    await closure.refund(session, disb_id, body, user, key=idempotency_key)
    return await _detail(session, (await closure._disbursement(session, disb_id)).chit_id)


@router.get("/disbursements/{disb_id}/voucher", response_model=DisbursementVoucher)
async def voucher(disb_id: int, session: AsyncSession = Depends(get_session), _: User = Depends(READ)):
    return await closure.voucher(session, disb_id)


# ------------------------------------------------------------------ redemption (Batch C)
@router.get("/disbursements/open", response_model=list[OpenDisbursement])
async def open_disbursements(customer_id: int = Query(ge=1), session: AsyncSession = Depends(get_session),
                             _: User = Depends(PICK)):
    return await transfers.open_for(session, customer_id)


@router.post("/quote", response_model=quote.SchemeQuoteOut)
async def scheme_quote(body: SaleCreate, session: AsyncSession = Depends(get_session), user: User = Depends(BILL)):
    """What the chosen disbursement does on the bill being entered (nothing is saved)."""
    return await quote.quote(session, body, user)


@router.post("/disbursements/{disb_id}/transfer")
async def transfer(disb_id: int, body: TransferIn, idempotency_key: str | None = Key(),
                   session: AsyncSession = Depends(get_session), user: User = Depends(ORDER_ADVANCE)):
    return {"order_id": await transfers.transfer(session, disb_id, body, user, key=idempotency_key)}


@router.post("/transfers/{entry_id}/return")
async def return_transfer(entry_id: int, body: ReasonIn, idempotency_key: str | None = Key(),
                          session: AsyncSession = Depends(get_session), user: User = Depends(ORDER_ADVANCE)):
    return {"order_id": await transfers.return_transfer(session, entry_id, body.reason, user, key=idempotency_key)}


# ------------------------------------------------------------------ Batch D: statement and dashboard
@router.get("/customers/{customer_id}/statement", response_model=CustomerStatement)
async def customer_statement(customer_id: int, session: AsyncSession = Depends(get_session), _: User = Depends(READ)):
    return await reports.customer_statement(session, customer_id)


@router.get("/dashboard", response_model=SchemeDashboard)
async def dashboard(date_from: dt.date, date_to: dt.date, session: AsyncSession = Depends(get_session),
                    _: User = Depends(READ)):
    return await reports.dashboard(session, date_from, date_to)
