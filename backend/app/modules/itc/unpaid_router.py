"""The 180-day rule, its interest, the credit ledger, suppliers who did not file, and earlier purchases (GST Phase 2, batch 2).

Reading needs ``gst:read``, every decision ``gst:itc``, and the lines of the credit ledger ``gst:close`` (all three: Admin;
the Accountant reads only)."""
import datetime as dt
from decimal import Decimal
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query
from pydantic import Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import require_permission
from app.common.dates import business_today
from app.core.database import get_session
from app.modules.gst.return_router import PERIOD, READ, Period
from app.modules.gst.schemas import Reason, _In
from app.modules.itc import credit_ledger, filing, start_list, supplier_filing, unpaid, unpaid_views
from app.modules.itc.router import DECIDE, Positive, ReasonIn, TaxIn
from app.rbac.models import User

router = APIRouter(prefix="/gst", tags=["gst input credit"])
CLOSE = require_permission("gst:close")
Year = Annotated[str, Field(pattern=r"^20[0-9]{2}-[0-9]{2}$")]


class DecideIn(_In):
    amount: TaxIn                              # as the screen showed it
    note: str = Field(default="", max_length=500)


class InterestIn(_In):
    filed_on: dt.date
    interest: Decimal = Field(ge=0, max_digits=14, decimal_places=2)               # as the ERP worked it out
    adjusted: Decimal | None = Field(default=None, ge=0, max_digits=14, decimal_places=2)
    reason: str = Field(default="", max_length=500)


class LedgerIn(_In):
    entry_date: dt.date
    kind: Literal["credit", "debit"]
    return_period: str | None = Field(default=None, pattern=PERIOD)
    reference: str = Field(default="", max_length=60)
    cgst: Positive = Decimal("0")
    sgst: Positive = Decimal("0")
    igst: Positive = Decimal("0")
    balance: TaxIn


class FilingIn(_In):
    document_ids: list[Annotated[int, Field(ge=1)]] = Field(min_length=1, max_length=500)
    filed: bool
    reason: Reason


class EarlierIn(_In):
    purchase_id: int = Field(ge=1)
    claimed: TaxIn = TaxIn()                   # zero = not claimed yet
    claimed_on: dt.date | None = None
    reason: Reason


@router.get("/unpaid-180", response_model=list[unpaid_views.UnpaidRow])
async def list_unpaid(session: AsyncSession = Depends(get_session), _: User = Depends(READ)):
    return await unpaid_views.listing(session)


@router.post("/unpaid-180/{document_id}", response_model=list[unpaid_views.UnpaidRow])
async def decide_unpaid(document_id: int, body: DecideIn, session: AsyncSession = Depends(get_session), user: User = Depends(DECIDE)):
    """Confirm the proposed reversal or reclaim."""
    await unpaid.decide(session, document_id, body.amount.tax(), user.id, note=body.note)
    await session.commit()
    return await unpaid_views.listing(session)


@router.get("/reversal-interest", response_model=list[unpaid_views.InterestRow])
async def list_interest(period: str | None = Query(None, pattern=PERIOD), filed_on: dt.date | None = None,
                        session: AsyncSession = Depends(get_session), _: User = Depends(READ)):
    return await unpaid_views.interest_rows(session, period, filed_on)


@router.post("/reversal-interest/{entry_id}", status_code=204)
async def review_interest(entry_id: int, body: InterestIn, session: AsyncSession = Depends(get_session), user: User = Depends(DECIDE)) -> None:
    await filing.review_interest(session, entry_id, body.filed_on, body.interest, user.id, adjusted=body.adjusted,
                                 reason=body.reason)
    await session.commit()


@router.get("/months/{period}/credit-problems", response_model=list[filing.Problem])
async def credit_problems(period: Period, session: AsyncSession = Depends(get_session), _: User = Depends(READ)):
    """What keeps the GSTR-3B of this month from being recorded."""
    return await filing.problems(session, period)


@router.get("/credit-ledger", response_model=list[credit_ledger.LedgerRow])
async def list_ledger(session: AsyncSession = Depends(get_session), _: User = Depends(READ)):
    return await credit_ledger.listing(session)


@router.post("/credit-ledger", response_model=list[credit_ledger.LedgerRow], status_code=201)
async def add_line(body: LedgerIn, session: AsyncSession = Depends(get_session), user: User = Depends(CLOSE)):
    await credit_ledger.add(session, day=body.entry_date, kind=body.kind, amount=TaxIn(cgst=body.cgst, sgst=body.sgst, igst=body.igst).tax(),
                            balance=body.balance.tax(), reference=body.reference, period=body.return_period, actor=user.id)
    return await credit_ledger.listing(session)


@router.post("/credit-ledger/{entry_id}/correct", response_model=list[credit_ledger.LedgerRow])
async def correct_line(entry_id: int, body: ReasonIn, session: AsyncSession = Depends(get_session), user: User = Depends(CLOSE)):
    await credit_ledger.correct(session, entry_id, body.reason, user.id)
    return await credit_ledger.listing(session)


@router.get("/supplier-filing", response_model=supplier_filing.FilingYear)
async def list_filing(fy: Year | None = None, session: AsyncSession = Depends(get_session), _: User = Depends(READ)):
    return await supplier_filing.year(session, fy or supplier_filing.last_year(business_today()))


@router.post("/supplier-filing/{fy}", response_model=supplier_filing.FilingYear)
async def record_filing(fy: Year, body: FilingIn, session: AsyncSession = Depends(get_session), user: User = Depends(DECIDE)):
    await supplier_filing.record(session, fy, body.document_ids, body.filed, body.reason, user.id)
    return await supplier_filing.year(session, fy)


@router.get("/earlier-purchases", response_model=list[start_list.EarlierPurchase])
async def earlier_purchases(session: AsyncSession = Depends(get_session), _: User = Depends(READ)):
    return await start_list.candidates(session)


@router.post("/earlier-purchases", response_model=list[start_list.EarlierPurchase], status_code=201)
async def add_earlier(body: EarlierIn, session: AsyncSession = Depends(get_session), user: User = Depends(DECIDE)):
    await start_list.add(session, body.purchase_id, claimed=body.claimed.tax(), claimed_on=body.claimed_on, reason=body.reason, actor=user.id)
    return await start_list.candidates(session)
