"""Input credit and GSTR-2B (GST Phase 2, batch 1).

Reading needs ``gst:read``. Uploading a GSTR-2B needs ``gst:import_2b`` (Admin and Accountant); every decision about credit
needs ``gst:itc`` (Admin). Nothing here files a return or talks to the GST portal."""
from decimal import Decimal
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import require_permission
from app.common.dates import business_today
from app.common.list_query import ListParams
from app.core.database import get_session
from app.modules.gst import registers
from app.modules.gst.return_router import PERIOD, READ, Amount, Period, _params
from app.modules.gst.schemas import Reason, _In
from app.modules.itc import decisions, imports, reverse_charge, views
from app.modules.itc.amounts import Tax
from app.rbac.models import User

router = APIRouter(prefix="/gst", tags=["gst input credit"])
UPLOAD = require_permission("gst:import_2b")
DECIDE = require_permission("gst:itc")
Positive = Annotated[Amount, Field(ge=0)]


class TaxIn(_In):
    cgst: Positive = Decimal("0")
    sgst: Positive = Decimal("0")
    igst: Positive = Decimal("0")

    def tax(self) -> Tax:
        return Tax(self.cgst, self.sgst, self.igst)


class ConfirmIn(_In):
    amount: TaxIn                              # as the screen showed it
    period: str | None = Field(default=None, pattern=PERIOD)
    reason: str = Field(default="", max_length=500)


class ConfirmManyIn(_In):
    """Only documents that agree with the GSTR-2B: a difference is confirmed one by one, with its reason."""
    ids: list[Annotated[int, Field(ge=1)]] = Field(min_length=1, max_length=200)
    period: str | None = Field(default=None, pattern=PERIOD)


class DecisionIn(_In):
    reason: Reason
    amount: TaxIn | None = None                # None = all of it
    period: str | None = Field(default=None, pattern=PERIOD)


class CauseIn(DecisionIn):
    cause: str = Field(max_length=30)


class BlockIn(CauseIn):
    given_back: bool = False                   # it is the part that already stands reversed


class EndIn(_In):
    entry_id: int = Field(ge=1)
    reason: Reason
    period: str | None = Field(default=None, pattern=PERIOD)


class ReasonIn(_In):
    reason: Reason


class LinkIn(_In):
    line_id: int = Field(ge=1)
    document_id: int = Field(ge=1)
    reason: Reason


class LineIn(_In):
    line_id: int = Field(ge=1)
    decision: Literal["not_ours", "hold"]
    reason: Reason


class PagedRegister(BaseModel):
    items: list[views.RegisterRow]
    total: int
    totals: dict[str, Decimal]


class PagedComparison(BaseModel):
    period: str
    uploaded: bool
    summary: list[views.Summary]
    items: list[views.CompareRow]
    total: int


class CaseOut(BaseModel):
    key: str
    name: str
    code: str
    rate: Decimal
    only_unregistered: bool


def _amount(a: TaxIn | None) -> Tax | None:
    return a.tax() if a is not None else None


# ------------------------------------------------------------------ the register
@router.get("/input-credit", response_model=PagedRegister)
async def list_register(period: str | None = Query(None, pattern=PERIOD),
                        state: Literal["ready", "waiting", "decide", "pending", "eligible", "claimed", "blocked", "temporary",
                                       "permanent", "reduced", "lost"] | None = None,
                        source: Literal["purchase", "silver", "bill", "note"] | None = None,
                        supplier: str = Query("", max_length=100), place: str = Query("", pattern="^([0-9]{2})?$"),
                        result: views.Result = "", claimed_in: list[Annotated[str, Field(pattern=PERIOD)]] = Query([], max_length=12),
                        params: ListParams = Depends(_params),
                        session: AsyncSession = Depends(get_session), _: User = Depends(READ)):
    r = registers.page(await views.register(session, views.Filter(
        period, state, source, supplier, place, result, tuple(claimed_in))), params,
                       ("ref", "supplier_name", "supplier_gstin", "doc_no"), (*views.AMOUNTS, "ready"))
    return PagedRegister(items=r.items, total=r.total, totals=r.totals)


@router.get("/input-credit/of/{source}/{source_id}", response_model=views.RegisterDetail | None)
async def register_of(source: Literal["purchase", "silver", "bill"], source_id: int, session: AsyncSession = Depends(get_session),
                      _: User = Depends(READ)):
    """The credit of one purchase, silver entry or GST bill, for its small card; null when it has none."""
    from app.modules.itc import register
    d = await register.of(session, {"purchase": "purchase_id", "silver": "dealer_transaction_id", "bill": "supplier_bill_id"}[source],
                          source_id)
    return await views.detail(session, d.id) if d is not None else None


@router.get("/input-credit/{document_id}", response_model=views.RegisterDetail)
async def register_detail(document_id: int, session: AsyncSession = Depends(get_session), _: User = Depends(READ)):
    return await views.detail(session, document_id)


@router.get("/months/{period}/input-credit", response_model=views.MonthCredit)
async def month_credit(period: Period, session: AsyncSession = Depends(get_session), _: User = Depends(READ)):
    return await views.month_credit(session, period)


@router.post("/input-credit/confirm", response_model=int)
async def confirm_many(body: ConfirmManyIn, session: AsyncSession = Depends(get_session), user: User = Depends(DECIDE)):
    """All or nothing. Returns how many were confirmed."""
    ids = sorted(set(body.ids))
    for i in ids:
        await decisions.confirm(session, i, user.id, period=body.period)
    await session.commit()
    return len(ids)


@router.post("/input-credit/{document_id}/confirm", response_model=views.RegisterDetail)
async def confirm(document_id: int, body: ConfirmIn, session: AsyncSession = Depends(get_session), user: User = Depends(DECIDE)):
    await decisions.confirm(session, document_id, user.id, period=body.period, reason=body.reason, expected=body.amount.tax())
    await session.commit()
    return await views.detail(session, document_id)


@router.post("/input-credit/{document_id}/take-back", response_model=views.RegisterDetail)
async def take_back(document_id: int, body: ReasonIn, session: AsyncSession = Depends(get_session), user: User = Depends(DECIDE)):
    await decisions.take_back(session, document_id, body.reason, user.id)
    await session.commit()
    return await views.detail(session, document_id)


@router.post("/input-credit/{document_id}/block", response_model=views.RegisterDetail)
async def block(document_id: int, body: BlockIn, session: AsyncSession = Depends(get_session), user: User = Depends(DECIDE)):
    await decisions.block(session, document_id, _amount(body.amount), body.cause, body.reason, user.id, period=body.period,
                          given_back=body.given_back)
    await session.commit()
    return await views.detail(session, document_id)


@router.post("/input-credit/{document_id}/unblock", response_model=views.RegisterDetail)
async def unblock(document_id: int, body: DecisionIn, session: AsyncSession = Depends(get_session), user: User = Depends(DECIDE)):
    await decisions.unblock(session, document_id, _amount(body.amount), body.reason, user.id, period=body.period)
    await session.commit()
    return await views.detail(session, document_id)


@router.post("/input-credit/{document_id}/reverse", response_model=views.RegisterDetail)
async def reverse(document_id: int, body: CauseIn, session: AsyncSession = Depends(get_session), user: User = Depends(DECIDE)):
    await decisions.reverse(session, document_id, _amount(body.amount), body.cause, body.reason, user.id, period=body.period)
    await session.commit()
    return await views.detail(session, document_id)


@router.post("/input-credit/{document_id}/end-reason", response_model=views.RegisterDetail)
async def end_reason(document_id: int, body: EndIn, session: AsyncSession = Depends(get_session), user: User = Depends(DECIDE)):
    await decisions.end_reason(session, document_id, body.entry_id, body.reason, user.id, period=body.period)
    await session.commit()
    return await views.detail(session, document_id)


# ------------------------------------------------------------------ GSTR-2B
@router.get("/gstr2b", response_model=list[imports.ImportOut])
async def list_imports(period: str | None = Query(None, pattern=PERIOD), session: AsyncSession = Depends(get_session),
                       _: User = Depends(READ)):
    return await imports.listing(session, period)


@router.post("/gstr2b/{period}/check", response_model=imports.CheckOut)
async def check_file(period: Period, files: list[UploadFile] = File(...), session: AsyncSession = Depends(get_session),
                     _: User = Depends(UPLOAD)):
    return await imports.check(session, period, await imports.contents(files))


@router.post("/gstr2b/{period}/import", response_model=imports.SavedOut, status_code=201)
async def save_file(period: Period, files: list[UploadFile] = File(...), sha256: str = Form(min_length=64, max_length=64),
                    session: AsyncSession = Depends(get_session), user: User = Depends(UPLOAD)):
    return await imports.save(session, period, await imports.contents(files), sha256, user.id)


@router.get("/gstr2b/{period}/compare", response_model=PagedComparison)
async def compare(period: Period, result: str | None = Query(None, max_length=20), params: ListParams = Depends(_params),
                  session: AsyncSession = Depends(get_session), _: User = Depends(READ)):
    c = await views.compare(session, period)
    rows = [r for r in c.rows if result in (None, r.result)]
    r = registers.page(rows, params, ("supplier_name", "supplier_gstin", "doc_no", "ref"), ())
    return PagedComparison(period=period, uploaded=c.uploaded, summary=c.summary, items=r.items, total=r.total)


@router.post("/gstr2b/link", status_code=204)
async def link(body: LinkIn, session: AsyncSession = Depends(get_session), user: User = Depends(DECIDE)) -> None:
    await decisions.link(session, body.line_id, body.document_id, body.reason, user.id)
    await session.commit()


@router.post("/gstr2b/decide", status_code=204)
async def decide(body: LineIn, session: AsyncSession = Depends(get_session), user: User = Depends(DECIDE)) -> None:
    await decisions.decide(session, body.line_id, body.decision, body.reason, user.id)
    await session.commit()


@router.post("/gstr2b/matches/{match_id}/undo", status_code=204)
async def undo_match(match_id: int, body: ReasonIn, session: AsyncSession = Depends(get_session), user: User = Depends(DECIDE)) -> None:
    await decisions.undo_match(session, match_id, body.reason, user.id)
    await session.commit()


# ------------------------------------------------------------------ for the GST bill block of other screens
@router.get("/reverse-charge-cases", response_model=list[CaseOut])
async def cases(session: AsyncSession = Depends(get_session), _: User = Depends(require_permission("expense:read"))):
    return [CaseOut(key=c.key, name=reverse_charge.NAMES[c.key], code=c.code, rate=c.rate,
                    only_unregistered=c.key in reverse_charge.ONLY_UNREGISTERED)
            for c in await reverse_charge.cases_on(session, business_today())]
