"""GST menu: months, registers, returns, reconciliation, corrections and the Accountant pack (GST Phase 1B, batch 3).

Reading needs ``gst:read``. Every change is the Admin's: ``gst:close`` for a month, ``gst:correct`` for a correction. The
Accountant role reads and exports only."""
import datetime as dt
from decimal import Decimal
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import require_permission
from app.common.dates import business_today
from app.common.list_query import MAX_PAGE_SIZE, ListParams
from app.core.database import get_session
from app.modules.gst import months, options, pack, registers, returns
from app.modules.gst.document_models import REVERSE_CHARGE
from app.modules.gst.returns import Figures
from app.modules.gst.schemas import Reason, _In
from app.rbac.models import User

router = APIRouter(prefix="/gst", tags=["gst returns"])
READ = require_permission("gst:read")
EXPORT = require_permission("gst:export")
CLOSE = require_permission("gst:close")
CORRECT = require_permission("gst:correct")
PERIOD = "^[0-9]{4}-(0[1-9]|1[0-2])$"
Amount = Annotated[Decimal, Field(max_digits=14, decimal_places=2)]


class PortalTotals(_In):
    taxable: Amount
    cgst: Amount
    sgst: Amount
    igst: Amount

    def figures(self) -> Figures:
        return Figures(**self.model_dump())


class LeftOut(_In):
    document_id: int = Field(ge=1)
    reason: Reason


class FilingIn(_In):
    form: Literal["GSTR1", "GSTR1A", "GSTR3B"]
    arn: str = Field(min_length=10, max_length=20, pattern="^[A-Za-z0-9]+$")
    filed_on: dt.date
    portal: PortalTotals                       # as the portal shows them; GSTR-1A: the change it made
    left_out: list[LeftOut] = Field(default_factory=list, max_length=500)
    reason: str = Field(default="", max_length=500)
    version: int = Field(ge=0)

    @field_validator("arn")
    @classmethod
    def _upper(cls, v: str) -> str:
        return v.upper()


class ReviewIn(_In):
    version: int = Field(ge=0)
    note: str = Field(default="", max_length=500)


class ReopenIn(_In):
    version: int = Field(ge=1)
    reason: Reason


class NotesIn(_In):
    keys: list[str] = Field(min_length=1, max_length=200)
    state: Literal["explained", "accountant_position"]
    note: Reason
    given_by: str = Field(default="", max_length=120)
    given_on: dt.date | None = None
    reference: str = Field(default="", max_length=200)


class AnswerIn(_In):
    note: Reason
    given_by: str = Field(min_length=2, max_length=120)
    given_on: dt.date
    reference: str = Field(min_length=2, max_length=200)


class CorrectionIn(_In):
    document_id: int = Field(ge=1)
    filed: PortalTotals
    filed_gstin: str | None = Field(default=None, max_length=15)
    target_period: str | None = Field(default=None, pattern=PERIOD)
    reason: Reason
    accountant_reference: str = Field(default="", max_length=200)


class WithdrawIn(_In):
    reason: Reason


class Overview(BaseModel):
    starts_on: dt.date | None
    today: dt.date
    reverse_charge: bool
    months: list[months.MonthDetail]           # the running month and the one before


@router.get("/overview", response_model=Overview)
async def overview(session: AsyncSession = Depends(get_session), _: User = Depends(READ)):
    today = business_today()
    return Overview(starts_on=await options.register_start(session), today=today,
                    reverse_charge=await options.is_on(session, REVERSE_CHARGE, today),
                    months=[await months.detail(session, p) for p in reversed((await months.register_months(session, today))[-2:])])


@router.get("/months", response_model=list[months.MonthRow])
async def list_months(session: AsyncSession = Depends(get_session), _: User = Depends(READ)):
    return list(reversed(await months.rows(session, await months.register_months(session))))


Period = Annotated[str, Field(pattern=PERIOD)]


@router.get("/months/{period}", response_model=months.MonthDetail)
async def month_detail(period: Period, session: AsyncSession = Depends(get_session), _: User = Depends(READ)):
    return await months.detail(session, period)


@router.get("/months/{period}/gstr1", response_model=returns.Gstr1)
async def month_gstr1(period: Period, session: AsyncSession = Depends(get_session), _: User = Depends(READ)):
    await months.check_month(session, period)
    return await returns.gstr1(session, await returns.month(session, period))


@router.get("/months/{period}/gstr3b", response_model=returns.Gstr3b)
async def month_gstr3b(period: Period, session: AsyncSession = Depends(get_session), _: User = Depends(READ)):
    await months.check_month(session, period)
    return await months.paper_3b(session, await returns.month(session, period))


@router.get("/months/{period}/pack", response_model=pack.Pack)
async def month_pack(period: Period, session: AsyncSession = Depends(get_session), user: User = Depends(EXPORT)):
    return await pack.build(session, period, user.id)


@router.post("/months/{period}/review", response_model=months.MonthDetail)
async def review_month(period: Period, body: ReviewIn, session: AsyncSession = Depends(get_session), user: User = Depends(CLOSE)):
    await months.review(session, period, body.version, body.note, user.id)
    return await months.detail(session, period)


@router.post("/months/{period}/reopen", response_model=months.MonthDetail)
async def reopen_month(period: Period, body: ReopenIn, session: AsyncSession = Depends(get_session), user: User = Depends(CLOSE)):
    await months.reopen(session, period, body.version, body.reason, user.id)
    return await months.detail(session, period)


@router.post("/months/{period}/filings", response_model=months.MonthDetail, status_code=201)
async def record_filing(period: Period, body: FilingIn, session: AsyncSession = Depends(get_session), user: User = Depends(CLOSE)):
    await months.record_filing(session, period, form=body.form, arn=body.arn, filed_on=body.filed_on, portal=body.portal.figures(),
                               left_out={x.document_id: x.reason for x in body.left_out}, reason=body.reason, version=body.version,
                               actor=user.id)
    return await months.detail(session, period)


@router.post("/months/{period}/notes", response_model=months.MonthDetail, status_code=201)
async def add_notes(period: Period, body: NotesIn, session: AsyncSession = Depends(get_session), user: User = Depends(CLOSE)):
    await months.add_notes(session, period, body.keys, state=body.state, note=body.note, given_by=body.given_by, given_on=body.given_on,
                           reference=body.reference, actor=user.id)
    return await months.detail(session, period)


@router.get("/points", response_model=list[months.PointOut])
async def statutory_points(session: AsyncSession = Depends(get_session), _: User = Depends(READ)):
    return await months.points(session)


@router.post("/points/{no}", response_model=list[months.PointOut], status_code=201)
async def answer_point(no: int, body: AnswerIn, session: AsyncSession = Depends(get_session), user: User = Depends(CLOSE)):
    await months.answer_point(session, no, note=body.note, given_by=body.given_by, given_on=body.given_on, reference=body.reference,
                              actor=user.id)
    return await months.points(session)


# ------------------------------------------------------------------ corrections
@router.get("/corrections", response_model=list[months.CorrectionOut])
async def list_corrections(period: str | None = Query(None, pattern=PERIOD), session: AsyncSession = Depends(get_session),
                           _: User = Depends(READ)):
    return await months.list_corrections(session, period)


@router.post("/corrections", response_model=list[months.CorrectionOut], status_code=201)
async def add_correction(body: CorrectionIn, session: AsyncSession = Depends(get_session), user: User = Depends(CORRECT)):
    await months.correct_filing(session, document_id=body.document_id, filed=body.filed.figures(), filed_gstin=body.filed_gstin,
                                target=body.target_period, reason=body.reason, accountant_reference=body.accountant_reference,
                                actor=user.id)
    return await months.list_corrections(session)


@router.post("/corrections/{correction_id}/withdraw", response_model=list[months.CorrectionOut])
async def withdraw_correction(correction_id: int, body: WithdrawIn, session: AsyncSession = Depends(get_session),
                              user: User = Depends(CORRECT)):
    await months.withdraw(session, correction_id, body.reason, user.id)
    return await months.list_corrections(session)


# ------------------------------------------------------------------ purchase registers
class PagedPurchases(BaseModel):
    items: list[registers.PurchaseRow]
    total: int
    totals: dict[str, Decimal]


class PagedDealerNotes(BaseModel):
    items: list[registers.DealerNoteRow]
    total: int
    totals: dict[str, Decimal]


def _params(search: str | None = None, sort_by: str | None = None, sort_dir: str = Query("asc", pattern="^(asc|desc)$"),
            page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=MAX_PAGE_SIZE)) -> ListParams:
    return ListParams(search=search, sort_by=sort_by, sort_dir=sort_dir, page=page, page_size=page_size)


@router.get("/registers/purchases", response_model=PagedPurchases)
async def purchase_register(period: str = Query(pattern=PERIOD), params: ListParams = Depends(_params),
                            session: AsyncSession = Depends(get_session), _: User = Depends(READ)):
    r = registers.page(await registers.purchases(session, period), params, ("ref", "dealer_name", "dealer_gstin", "invoice_no"),
                       ("taxable", "cgst", "sgst", "igst", "tax"))
    return PagedPurchases(items=r.items, total=r.total, totals=r.totals)


@router.get("/registers/dealer-credit-notes", response_model=PagedDealerNotes)
async def dealer_note_register(period: str = Query(pattern=PERIOD), params: ListParams = Depends(_params),
                               session: AsyncSession = Depends(get_session), _: User = Depends(READ)):
    r = registers.page(await registers.dealer_notes(session, period), params, ("return_no", "dealer_name", "dealer_gstin", "note_no"),
                       ("taxable", "cgst", "sgst", "igst", "tax"), counts=lambda x: x.state == "received")
    return PagedDealerNotes(items=r.items, total=r.total, totals=r.totals)
