"""Enter what the GST portal shows and what was paid (GST Phase 2, batch 4). The only writer of ``gst_portal_balances`` and
``gst_payments``. A payment is money leaving the shop: the Day Book lists it once, no dealer balance changes, and the tax in it
is never an expense. Using a balance that is already on the portal is part of the return, not a payment."""
import datetime as dt
import json
from decimal import Decimal
from hashlib import sha256

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.service import record_audit
from app.common.dates import business_today
from app.core.exceptions import ConflictError, NotFoundError, ValidationError
from app.modules.gst import options, periods
from app.modules.gst.document_models import GSTR3B_FILED
from app.modules.gst.portal_models import ACTIVE, CANCELLED, CLOSING, CURRENT, OPENING, REPLACED, GstPayment, GstPortalBalance
from app.modules.gst.service import values
from app.modules.itc.amounts import NONE, Tax

B, P = GstPortalBalance, GstPayment


class BalanceOut(BaseModel):
    period: str
    ledger: str
    kind: str
    cgst: Decimal
    sgst: Decimal
    igst: Decimal
    version: int
    reason: str
    created_at: dt.datetime
    created_by_name: str = ""

    @property
    def tax(self) -> Tax:
        return Tax.of(self)


class PaymentOut(BaseModel):
    id: int
    period: str
    paid_on: dt.date
    cgst: Decimal
    sgst: Decimal
    igst: Decimal
    interest: Decimal
    late_fee: Decimal
    total: Decimal
    mode: str
    reference: str
    status: str
    cancel_reason: str
    created_at: dt.datetime
    created_by_name: str = ""


def _refuse(field: str, message: str) -> None:
    raise ValidationError(message, details={"field_errors": {field: message}})


# ------------------------------------------------------------------ reading
async def balances(session: AsyncSession, months) -> dict[tuple[str, str, str], BalanceOut]:
    """{(month, ledger, opening/closing): the figure in force}"""
    from app.modules.sales.service import user_names
    rows = list((await session.execute(select(B).where(B.period.in_(list(months)), B.status == CURRENT)
                                       .execution_options(populate_existing=True))).scalars())
    names = await user_names(session, {r.created_by for r in rows})
    return {(r.period, r.ledger, r.kind): BalanceOut(**{k: getattr(r, k) for k in BalanceOut.model_fields if k != "created_by_name"},
                                                    created_by_name=names.get(r.created_by, "")) for r in rows}


async def payments(session: AsyncSession, *where) -> list[PaymentOut]:
    from app.modules.sales.service import user_names
    rows = list((await session.execute(select(P).where(*where).order_by(P.paid_on.desc(), P.id.desc())
                                       .execution_options(populate_existing=True))).scalars())
    names = await user_names(session, {r.created_by for r in rows})
    return [PaymentOut(**{k: getattr(r, k) for k in PaymentOut.model_fields if k != "created_by_name"},
                       created_by_name=names.get(r.created_by, "")) for r in rows]


async def paid(session: AsyncSession, months) -> dict[str, tuple[Tax, Decimal, Decimal]]:
    """{month: (tax, interest, late fee) paid for it}"""
    out: dict[str, tuple[Tax, Decimal, Decimal]] = {}
    for r in (await session.execute(select(P).where(P.period.in_(list(months)), P.status == ACTIVE))).scalars():
        tax, interest, fee = out.get(r.period, (NONE, Decimal("0"), Decimal("0")))
        out[r.period] = tax.plus(Tax.of(r)), interest + r.interest, fee + r.late_fee
    return out


# ------------------------------------------------------------------ writing
async def _month(session: AsyncSession, period: str):
    await options.check_month(session, period)
    return await periods.lock(session, period)


async def set_balance(session: AsyncSession, period: str, ledger: str, kind: str, amount: Tax, version: int, reason: str, actor: int
                      ) -> None:
    """``version``: the one on the screen (0 = none yet)."""
    row = await _month(session, period)
    if kind == OPENING and row.status == GSTR3B_FILED:
        raise ConflictError(f"The GSTR-3B of {period} is recorded with its opening balances. They no longer change.")
    if kind == CLOSING and not periods.ended(period):
        raise ConflictError(f"{period} has not ended yet, so it has no closing balance.")
    now = (await session.execute(select(B).where(B.period == period, B.ledger == ledger, B.kind == kind, B.status == CURRENT)
                                 .execution_options(populate_existing=True))).scalar_one_or_none()
    if version != (now.version if now else 0):
        raise ConflictError("This balance was changed meanwhile by someone else. Load it again. Nothing was saved.")
    if now is not None and Tax.of(now) == amount:
        _refuse("cgst", "This is the figure already saved.")
    if now is not None and len(reason.strip()) < 5:
        _refuse("reason", "Enter why the figure changes (at least 5 characters).")
    before = values(now) if now is not None else None
    if now is not None:
        now.status = REPLACED
        await session.flush()
    new = B(period=period, ledger=ledger, kind=kind, **amount.heads(), version=version + 1, reason=reason.strip(), created_by=actor)
    session.add(new)
    await session.flush()
    await record_audit(session, actor_user_id=actor, action="create" if now is None else "update", entity_type="gst_portal_balance",
                       entity_id=new.id, before=before, after=values(new))
    await session.commit()


async def _replay(session: AsyncSession, key: str, wanted: str, actor: int) -> int | None:
    from app.modules.sales.service import IdempotencyConflictError
    row = (await session.execute(select(P.id, P.created_by, P.request_hash).where(P.idempotency_key == key))).first()
    if row is None:
        return None
    if row.created_by != actor or row.request_hash != wanted:
        raise IdempotencyConflictError("This request key was already used for a different payment. Nothing was saved by this request.",
                                       details={"saved": False})
    return row.id


async def pay(session: AsyncSession, *, period: str, paid_on: dt.date, tax: Tax, interest: Decimal, late_fee: Decimal, mode: str,
              reference: str, key: str | None, actor: int) -> int:
    from app.modules.sales.service import MONEY_MODES, check_key
    key = check_key(key)
    if mode not in MONEY_MODES:
        _refuse("mode", "Choose how it was paid.")
    if paid_on > business_today():
        _refuse("paid_on", "The day cannot be in the future.")
    if paid_on < dt.date(int(period[:4]), int(period[5:]), 1):
        _refuse("paid_on", "The payment cannot be older than its GST month.")
    if tax.total + interest + late_fee <= 0:
        _refuse("cgst", "Enter at least one amount.")
    data = {"period": period, "paid_on": paid_on, **tax.heads(), "interest": interest, "late_fee": late_fee, "mode": mode,
            "reference": reference.strip()}
    wanted = sha256(json.dumps({k: str(v) for k, v in data.items()}, sort_keys=True).encode()).hexdigest()
    if (done := await _replay(session, key, wanted, actor)) is not None:
        return done
    await _month(session, period)
    if (done := await _replay(session, key, wanted, actor)) is not None:
        await session.rollback()
        return done
    twin = (await session.execute(select(P.id).where(P.status == ACTIVE, P.reference == reference.strip(), P.paid_on == paid_on)
                                  .limit(1))).scalar_one_or_none()
    if twin is not None:
        raise ConflictError(f"The challan {reference.strip()} of {paid_on:%d-%m-%Y} is already entered.")
    row = P(**data, idempotency_key=key, request_hash=wanted, created_by=actor)
    session.add(row)
    try:
        await session.flush()
    except IntegrityError as exc:
        raise ConflictError("This payment was entered at the same time. Load the page again.") from exc
    await record_audit(session, actor_user_id=actor, action="create", entity_type="gst_payment", entity_id=row.id, after=values(row))
    await session.commit()
    return row.id


async def cancel(session: AsyncSession, payment_id: int, reason: str, actor: int) -> None:
    """A payment entered by mistake. The recorded return keeps the figures it was recorded with."""
    row = await session.get(P, payment_id)
    if row is None:
        raise NotFoundError("GST payment not found")
    await _month(session, row.period)
    await session.refresh(row)
    if row.status != ACTIVE:
        raise ConflictError("This payment is already cancelled.")
    before = values(row)
    row.status, row.cancel_reason = CANCELLED, reason.strip()
    await session.flush()
    await record_audit(session, actor_user_id=actor, action="cancel", entity_type="gst_payment", entity_id=row.id, before=before,
                       after=values(row))
    await session.commit()
