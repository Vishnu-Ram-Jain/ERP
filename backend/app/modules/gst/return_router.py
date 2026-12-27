"""GST menu: months, registers, returns, reconciliation, corrections and the Accountant pack (GST Phase 1B, batch 3).

Reading needs ``gst:read``. Every change is the Admin's: ``gst:close`` for a month, ``gst:correct`` for a correction. The
Accountant role reads and exports only."""
import datetime as dt
from decimal import Decimal
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Header, Query
from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import require_permission
from app.common.dates import business_today
from app.common.list_query import MAX_PAGE_SIZE, ListParams
from app.core.database import get_session
from app.modules.gst import dashboard, gstr3b, missed_invoices, months, options, pack, portal, registers, returns, service
from app.modules.gst.credit_use import Use
from app.modules.gst.returns import Figures
from app.modules.gst.schemas import MissingOut, Reason, _In
from app.modules.itc import views
from app.modules.itc.amounts import Tax
from app.modules.itc.table4 import Amount as Heads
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


NotBelowZero = Annotated[Decimal, Field(ge=0, max_digits=14, decimal_places=2)]


class HeadsIn(_In):
    cgst: NotBelowZero = Decimal("0")
    sgst: NotBelowZero = Decimal("0")
    igst: NotBelowZero = Decimal("0")

    def tax(self) -> Tax:
        return Tax(self.cgst, self.sgst, self.igst)


class SignedHeadsIn(_In):
    cgst: Amount = Decimal("0")
    sgst: Amount = Decimal("0")
    igst: Amount = Decimal("0")


class ReverseIn(HeadsIn):
    taxable: NotBelowZero = Decimal("0")


class UseIn(_In):
    igst_igst: NotBelowZero = Decimal("0")
    igst_cgst: NotBelowZero = Decimal("0")
    igst_sgst: NotBelowZero = Decimal("0")
    cgst_cgst: NotBelowZero = Decimal("0")
    cgst_igst: NotBelowZero = Decimal("0")
    sgst_sgst: NotBelowZero = Decimal("0")
    sgst_igst: NotBelowZero = Decimal("0")


class TablesIn(_In):
    """The tables of the GSTR-3B besides 3.1(a), as they were filed."""
    reverse: ReverseIn
    a3: HeadsIn
    a5: SignedHeadsIn                          # below zero when the credit notes are higher
    b1: HeadsIn
    b2: HeadsIn
    d1: HeadsIn
    d2: HeadsIn
    interest: HeadsIn
    late_fee: HeadsIn
    use: UseIn
    seen_net: SignedHeadsIn                    # 4(C) as the ERP worked it out on the screen the figures were typed on

    def filed(self, outward: Figures) -> gstr3b.Filed3b:
        data = self.model_dump(exclude={"seen_net"})
        return gstr3b.Filed3b(outward=outward, reverse=Figures(**data.pop("reverse")), use=Use(**data.pop("use")),
                              **{k: Heads(**v) for k, v in data.items()})


class BalanceIn(HeadsIn):
    ledger: Literal["credit", "cash", "reclaim", "reverse_charge"]
    kind: Literal["opening", "closing"]
    cgst: Amount = Decimal("0")                # the reverse charge statement may be below zero
    sgst: Amount = Decimal("0")
    igst: Amount = Decimal("0")
    version: int = Field(ge=0)
    reason: str = Field(default="", max_length=500)

    @model_validator(mode="after")
    def _sign(self) -> "BalanceIn":
        if self.ledger != "reverse_charge" and min(self.cgst, self.sgst, self.igst) < 0:
            raise ValueError("This balance cannot be below zero")
        return self


class PaymentIn(HeadsIn):
    period: str = Field(pattern=PERIOD)
    paid_on: dt.date
    interest: NotBelowZero = Decimal("0")
    late_fee: NotBelowZero = Decimal("0")
    mode: str = Field(min_length=2, max_length=30)
    reference: str = Field(min_length=3, max_length=100)          # the challan number


class LeftOut(_In):
    document_id: int = Field(ge=1)
    reason: Reason


class FilingIn(_In):
    form: Literal["GSTR1", "GSTR1A", "GSTR3B"]
    arn: str = Field(min_length=10, max_length=20, pattern="^[A-Za-z0-9]+$")
    filed_on: dt.date
    tax_paid_on: dt.date | None = None         # GSTR-3B with a missed sale: the day its tax was really paid
    portal: PortalTotals                       # as the portal shows them; GSTR-1A: the change it made
    tables: TablesIn | None = None             # GSTR-3B only, and always with it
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
    register_on: bool
    reverse_charge: bool
    missed_invoices: int                       # bills without an invoice that nobody explained
    missing: MissingOut                        # dealers and purchases without all GST details; also before the register starts
    months: list[months.MonthDetail]           # the running month and the one before


@router.get("/overview", response_model=Overview)
async def overview(session: AsyncSession = Depends(get_session), _: User = Depends(READ)):
    today = business_today()
    return Overview(starts_on=await options.register_start(session), today=today, register_on=await options.register_on(session),
                    reverse_charge=await options.reverse_charge_on(session, today),
                    missed_invoices=sum(not b.explained for b in (await missed_invoices.preview(session)).items),
                    missing=await service.missing(session),
                    months=[await months.detail(session, p) for p in reversed((await months.register_months(session, today))[-2:])])


class MakeInvoicesIn(_In):
    sale_ids: list[Annotated[int, Field(ge=1)]] = Field(min_length=1, max_length=missed_invoices.AT_ONCE)


class ExcludedPage(BaseModel):
    items: list[missed_invoices.Excluded]
    total: int


@router.get("/missed-invoices", response_model=missed_invoices.Missed)
async def list_missed_invoices(session: AsyncSession = Depends(get_session), _: User = Depends(READ)):
    """The bills without a GST invoice: the preview before they are made."""
    return await missed_invoices.preview(session)


@router.post("/missed-invoices", response_model=missed_invoices.Missed, status_code=201)
async def make_missed_invoices(body: MakeInvoicesIn, session: AsyncSession = Depends(get_session),
                               user: User = Depends(require_permission("gst:settings"))):
    await missed_invoices.make(session, body.sale_ids, user.id)
    return await missed_invoices.preview(session)


@router.get("/excluded", response_model=ExcludedPage)
async def list_excluded(page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=200),
                        session: AsyncSession = Depends(get_session), _: User = Depends(READ)):
    """Everything saved while the register was switched off, and what became of it."""
    items, total = await missed_invoices.excluded(session, page, page_size)
    return ExcludedPage(items=items, total=total)


@router.get("/dashboard", response_model=dashboard.Dashboard)
async def dashboard_cards(period: str | None = Query(None, pattern=PERIOD), fy: str | None = Query(None, pattern="^[0-9]{4}$"),
                          supplier: str = Query("", max_length=100), state: str = Query("", pattern="^([0-9]{2})?$"),
                          source: Literal["", "purchase", "silver", "bill", "note"] = "",
                          result: views.Result = "",
                          session: AsyncSession = Depends(get_session), _: User = Depends(READ)):
    return await dashboard.cards(session, views.Filter(
        period, source=source or None, supplier=supplier, place=state, result=result), fy or "")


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


@router.get("/months/{period}/gstr3b", response_model=gstr3b.Return3b)
async def month_gstr3b(period: Period, filed_on: dt.date | None = None, tax_paid_on: dt.date | None = None,
                       session: AsyncSession = Depends(get_session),
                       _: User = Depends(READ)):
    """``filed_on``: work out interest and late fee for a filing on that day; ``tax_paid_on``: the tax was paid on that day."""
    await months.check_month(session, period)
    return await gstr3b.work(session, period, filed_on, tax_paid_on)


@router.post("/months/{period}/balances", response_model=gstr3b.Return3b, status_code=201)
async def enter_balance(period: Period, body: BalanceIn, session: AsyncSession = Depends(get_session), user: User = Depends(CLOSE)):
    """A balance the portal shows, typed by the Admin."""
    await portal.set_balance(session, period, body.ledger, body.kind, body.tax(), body.version, body.reason, user.id)
    return await gstr3b.work(session, period)


@router.get("/payments", response_model=list[portal.PaymentOut])
async def list_payments(period: str | None = Query(None, pattern=PERIOD), session: AsyncSession = Depends(get_session),
                        _: User = Depends(READ)):
    return await portal.payments(session, *([portal.P.period == period] if period else []))


@router.post("/payments", response_model=list[portal.PaymentOut], status_code=201)
async def enter_payment(body: PaymentIn, session: AsyncSession = Depends(get_session), user: User = Depends(CLOSE),
                        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key")):
    await portal.pay(session, period=body.period, paid_on=body.paid_on, tax=body.tax(), interest=body.interest, late_fee=body.late_fee,
                     mode=body.mode, reference=body.reference, key=idempotency_key, actor=user.id)
    return await portal.payments(session, portal.P.period == body.period)


@router.post("/payments/{payment_id}/cancel", response_model=list[portal.PaymentOut])
async def cancel_payment(payment_id: int, body: WithdrawIn, session: AsyncSession = Depends(get_session), user: User = Depends(CLOSE)):
    await portal.cancel(session, payment_id, body.reason, user.id)
    return await portal.payments(session)


@router.get("/months/{period}/pack", response_model=pack.Pack)
async def month_pack(period: Period, session: AsyncSession = Depends(get_session), user: User = Depends(EXPORT)):
    return await pack.build(session, period, user)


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
    await months.record_filing(session, period, form=body.form, arn=body.arn, filed_on=body.filed_on, tax_paid_on=body.tax_paid_on, portal=body.portal.figures(),
                               left_out={x.document_id: x.reason for x in body.left_out}, reason=body.reason, version=body.version,
                               actor=user.id, filed=body.tables.filed(body.portal.figures()) if body.tables else None,
                               seen_net=Tax(**body.tables.seen_net.model_dump()) if body.tables else None)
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
