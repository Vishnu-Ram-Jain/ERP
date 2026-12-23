"""Savings Scheme, Batch C: what a disbursement would do on a bill being entered (the Sales screen's preview).

It runs the released Sales save itself (``sales.service._create`` with ``quote=True``), which stops right after the
scheme figures are worked out and before anything is written; the transaction is then rolled back. So the preview is
exactly what saving would give: there is no second pricing engine. Payments, the Due Date and the employee are not
needed for it.
"""
import uuid
from decimal import Decimal

from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ValidationError
from app.common.money import money
from app.modules.sales import service as sales
from app.modules.sales.schemas import SaleCreate
from app.modules.schemes import redemption
from app.rbac.models import User


class QuoteLine(BaseModel):
    index: int
    tag: str
    covered_grams: Decimal
    waiver: Decimal


class SchemeQuoteOut(BaseModel):
    disbursement_id: int
    disb_no: str
    adjustment_type: str
    waives: bool
    rate: Decimal | None
    lines: list[QuoteLine]
    waiver: Decimal
    covered_grams: Decimal
    bill_total: Decimal
    net_payable: Decimal
    payable_before: Decimal        # what is left to pay before the scheme
    max_amount: Decimal            # the most the scheme can pay here
    amount: Decimal                # what it pays (the amount asked for, or the most)
    grams: Decimal | None
    rounding: Decimal
    left_after: Decimal | None     # ₹ (INR basis) or grams (Weight basis) left on the disbursement
    customer_pays: Decimal


async def quote(session: AsyncSession, body: SaleCreate, actor: User) -> SchemeQuoteOut:
    if body.scheme is None:
        raise ValidationError("Choose the scheme disbursement.", details={"field_errors": {"scheme": "required"}})
    draft = body.model_copy(update={"payments": [], "due_date": None})
    try:
        await sales._create(session, draft, actor, f"quote-{uuid.uuid4().hex}", "", quote=True)
        raise ValidationError("This bill does not use the scheme.")        # not reached: the quote always stops
    except sales.SchemeQuote as q:
        return _out(q.figures)                     # read before the rollback expires the rows
    finally:
        await session.rollback()
        await session.refresh(actor)


def _out(f: dict) -> SchemeQuoteOut:
    use: redemption.BillUse = f["use"]
    t, d = use.taken, use.disb
    cap = min(money(f["payable_before"]), redemption.value_of(d, use.rate))
    weight = d.basis == "WEIGHT"
    return SchemeQuoteOut(
        disbursement_id=d.id, disb_no=d.disb_no, adjustment_type=use.kind, waives=use.kind in redemption.WAIVER_TYPES,
        rate=use.rate, lines=[QuoteLine(index=c.index, tag=c.tag, covered_grams=c.covered, waiver=c.waiver)
                              for c in use.covers],
        waiver=use.waiver_total, covered_grams=use.covered_total, bill_total=f["totals"].bill_total,
        net_payable=f["totals"].net_payable, payable_before=money(f["payable_before"]), max_amount=cap,
        amount=money(f["amount"]), grams=t.grams if weight else None, rounding=t.rounding,
        left_after=(redemption.w3(Decimal(d.bonus_left) + Decimal(d.principal_left) - t.grams) if weight else
                    money(redemption.value_of(d, None) - t.amount)),
        customer_pays=money(f["payable_before"] - f["amount"]))
