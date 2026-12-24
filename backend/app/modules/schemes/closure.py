"""Savings Scheme, Batch B (owner-approved 2026-12-23): bonus eligibility, closure, the disbursement
(Dis. ID ``M2627DISB0001``), cancelling an unused closure and the refund exception.

* **Closure type is found, never chosen**: Maturity when every instalment is paid AND the maturity
  date is reached; otherwise Early. The request repeats it, so an early closure is never made by
  mistake.
* **Bonus** only at a maturity closure that met the scheme's lateness rule. An **offer** (₹, with a
  reason, ``scheme:offer``) only at a maturity closure.
* **Early closure** (P4): the original money principal, as ₹ purchase credit. No bonus, offer or
  waiver; a Weight chit does not keep its grams.
* **Basis**: Money chits INR. Weight chits at maturity WEIGHT (the grams) by default, or INR at the
  customer's request: ₹ = round2(grams x closing rate), principal and bonus valued apart.
* What is left is kept in three parts, used in the order offer -> bonus -> principal, plus the cost
  basis of the principal (the ₹ actually collected).
* **Closure cancel** only while the disbursement is unused (``scheme:close_cancel``, reason): the
  chit becomes Active again and the Dis. ID is never reused.
* **Refund** (exception: the scheme type allows it, ``scheme:refund``, reason): pays the unused
  principal only, at its cost basis for a Weight chit (P10); what is left of the bonus and the offer
  is forfeited. Day Book money out.

Locks: chit -> disbursement -> branch.
"""
import datetime as dt
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.dates import business_today
from app.common.locking import lock_row
from app.common.money import money
from app.common.references import raise_field_errors
from app.core.config import settings
from app.core.exceptions import ConflictError, NotFoundError, ValidationError
from app.modules.branches.models import Branch
from app.modules.purchases import receipts
from app.modules.sales import service as sales
from app.modules.sales.pricing import w3
from app.modules.schemes import rules
from app.modules.schemes import service as svc
from app.modules.schemes.models import (
    BASIS_INR, BASIS_WEIGHT, CHIT_ACTIVE, CHIT_CLOSED, CLOSE_EARLY, CLOSE_MATURITY, DISB_ACTIVE, DISB_CANCELLED,
    E_REFUND, E_REVERSAL, MONEY, PAY_ACTIVE, WEIGHT, SchemeChit, SchemeDisbursement, SchemeDisbursementEntry,
    SchemePayment,
)
from app.modules.schemes.schemas import (
    CloseIn, ClosureOption, ClosurePreview, DisbursementOut, DisbursementVoucher, EntryOut, ReasonIn, RefundIn,
)
from app.rbac.models import User

DISB_TAG = "DISB"
_ZERO = Decimal("0")


# ------------------------------------------------------------------ figures
async def _figures(session: AsyncSession, chit: SchemeChit, today: dt.date) -> dict:
    pays = await svc._payments(session, chit.id)
    dues = svc._dues_map(chit, pays)
    active = [p for p in pays if p.status == PAY_ACTIVE]
    paid = chit.due_offset + sum(p.instalments for p in active)
    cost = money(sum((p.amount for p in active), _ZERO))
    grams = w3(sum((p.grams or _ZERO for p in active), _ZERO)) if chit.kind == WEIGHT else None
    complete, matured = paid >= chit.months, today >= chit.maturity_date
    late = rules.late_dues(chit.enrol_date, chit.late_days if chit.late_rule == "within_days" else None,
                           [(p.payment_date, *dues[p.id]) for p in active])
    maturity = complete and matured
    eligible = maturity and not late
    reason = ("" if eligible else
              "Early closure: principal only" if not maturity else
              f"Paid late (due {', '.join(map(str, late))}): no bonus")
    bonus = rules.bonus(chit.kind, chit.bonus_type, chit.bonus_value, chit.months, cost, grams,
                        chit.instalment) if eligible else (Decimal("0.00") if chit.kind == MONEY else Decimal("0.000"))
    return dict(paid=paid, cost=cost, grams=grams, complete=complete, matured=matured, late=late, maturity=maturity,
                eligible=eligible, reason=reason, bonus=bonus, receipts=len(active))


def _option(chit: SchemeChit, f: dict, basis: str, rate: Decimal | None, offer: Decimal) -> ClosureOption:
    if chit.kind == MONEY or not f["maturity"]:
        principal = f["cost"]
        bonus = money(f["bonus"]) if chit.kind == MONEY else Decimal("0.00")
        return ClosureOption(basis=BASIS_INR, principal=principal, bonus=bonus, offer=offer,
                             value_inr=money(principal + bonus + offer), grams=None)
    if basis == BASIS_WEIGHT:
        return ClosureOption(basis=BASIS_WEIGHT, principal=f["grams"], bonus=f["bonus"], offer=offer, value_inr=None,
                             grams=w3(f["grams"] + f["bonus"]))
    # Weight at maturity, taken as rupees: principal and bonus valued apart at the closing rate.
    principal = money(f["grams"] * rate) if rate else Decimal("0.00")
    total = money((f["grams"] + f["bonus"]) * rate) if rate else Decimal("0.00")
    return ClosureOption(basis=BASIS_INR, principal=principal, bonus=money(total - principal), offer=offer,
                         value_inr=money(total + offer), grams=None)


async def preview(session: AsyncSession, chit_id: int) -> ClosurePreview:
    chit = await svc._chit(session, chit_id)
    today = business_today()
    f = await _figures(session, chit, today)
    rate = await svc.base_rate(session, today) if chit.kind == WEIGHT else None
    blocked = ("" if chit.status == CHIT_ACTIVE and f["receipts"] else
               f"The chit is {chit.status}." if chit.status != CHIT_ACTIVE else "The chit has no payment to close.")
    if chit.kind == MONEY or not f["maturity"]:
        options = [_option(chit, f, BASIS_INR, rate, _ZERO)]
    else:
        options = [_option(chit, f, BASIS_WEIGHT, rate, _ZERO), _option(chit, f, BASIS_INR, rate, _ZERO)]
    return ClosurePreview(
        chit_id=chit.id, chit_no=chit.chit_no, kind=chit.kind,
        closure_type=CLOSE_MATURITY if f["maturity"] else CLOSE_EARLY, instalments_complete=f["complete"],
        maturity_reached=f["matured"], late_dues=f["late"], bonus_eligible=f["eligible"], bonus_reason=f["reason"],
        principal_cost=f["cost"], principal_grams=f["grams"], bonus=f["bonus"], rate=rate, options=options,
        blocked=blocked)


async def next_disb_no(session: AsyncSession, day: dt.date) -> str:
    """Branch code + FY + DISB + counter (the caller holds the branch lock). M2627DISB0002."""
    prefix = f"{settings.default_branch_code}{receipts.fy_code(day)}{DISB_TAG}"
    rows = (await session.execute(select(SchemeDisbursement.disb_no)
                                  .where(SchemeDisbursement.disb_no.like(f"{prefix}%")))).scalars()
    n = max((int(x[len(prefix):]) for x in rows if x[len(prefix):].isdigit()), default=0) + 1
    return f"{prefix}{n:0{svc.RECEIPT_DIGITS}d}"


# ------------------------------------------------------------------ close
async def close(session: AsyncSession, chit_id: int, body: CloseIn, actor: User, *, key: str | None) -> int:
    """Close a chit: one disbursement, once per key. Returns the disbursement id."""
    svc.needs(actor, "scheme:close", "Closing a chit")
    if body.offer_amount > 0:
        svc.needs(actor, "scheme:offer", "An offer on a closure")

    async def work(chit: SchemeChit, k, h):
        svc._require_active(chit, "it cannot be closed")
        today = business_today()
        f = await _figures(session, chit, today)
        found = CLOSE_MATURITY if f["maturity"] else CLOSE_EARLY
        errors: dict[str, str] = {}
        if not f["receipts"]:
            raise ConflictError(f"Chit {chit.chit_no} has no payment: cancel the enrolment instead.")
        if body.closure_type != found:
            raise ConflictError(
                f"Chit {chit.chit_no} is a{'n early' if found == CLOSE_EARLY else ' maturity'} closure today "
                f"({f['paid']} of {chit.months} instalments paid, matures {chit.maturity_date:%d-%m-%Y}). Nothing was "
                "saved: confirm the closure type shown.", details={"closure_type": found})
        weight_basis = chit.kind == WEIGHT and found == CLOSE_MATURITY
        if body.basis == BASIS_WEIGHT and not weight_basis:
            errors["basis"] = ("A Money chit closes in rupees." if chit.kind == MONEY else
                               "An early closure gives the money paid in as rupees (the grams are not kept).")
        if found == CLOSE_EARLY and body.offer_amount > 0:
            errors["offer_amount"] = "An early closure has no offer: principal only."
        if body.offer_amount > 0 and len(body.offer_reason.strip()) < 5:
            errors["offer_reason"] = "Give the reason for the offer."
        rate = None
        if weight_basis:
            day_rate = await svc.base_rate(session, today)
            rate = body.rate if body.rate is not None else day_rate
            if rate is None:
                errors["rate"] = "No 99.9 silver rate is set for today: enter the closing rate."
            elif rate != day_rate and not svc.has(actor, "scheme:rate_override"):
                errors["rate"] = "Another closing rate than today's needs the permission scheme:rate_override."
        elif body.rate is not None:
            errors["rate"] = "Only a Weight chit closing at maturity uses a closing rate."
        employee = await svc._employee(session, body.employee_id, errors)
        raise_field_errors(errors, "Cannot close: ")
        opt = _option(chit, f, body.basis if weight_basis else BASIS_INR, rate, money(body.offer_amount))
        # The bonus enters the P&L once, here, at its ₹ value on the closing day.
        bonus_value = (Decimal("0.00") if not f["eligible"] else
                       money(opt.bonus) if opt.basis == BASIS_INR else money(f["bonus"] * rate))
        await lock_row(session, Branch, chit.branch_id, "code")
        d = SchemeDisbursement(
            disb_no=await next_disb_no(session, today), chit_id=chit.id, branch_id=chit.branch_id, disb_date=today,
            closure_type=found, basis=opt.basis, disbursement_type=body.disbursement_type, rate=rate,
            employee_id=employee.id if employee else None, employee_name=employee.name if employee else "",
            principal_cost=f["cost"], principal_grams=f["grams"], principal_open=opt.principal,
            bonus_eligible=f["eligible"], bonus_open=opt.bonus, bonus_value=bonus_value,
            offer_amount=money(body.offer_amount), offer_reason=body.offer_reason.strip(),
            offer_left=money(body.offer_amount), bonus_left=opt.bonus, principal_left=opt.principal,
            cost_left=f["cost"], remarks=body.remarks, status=DISB_ACTIVE, created_by=actor.id, updated_by=actor.id)
        session.add(d)
        chit.status = CHIT_CLOSED
        await session.flush()
        await svc._event(session, chit, "closed", actor.id, key=k, req_hash=h, details={
            "id": d.id, "disb_no": d.disb_no, "closure_type": found, "basis": d.basis,
            "principal": str(d.principal_open), "bonus": str(d.bonus_open), "offer": str(d.offer_amount),
            "rate": str(rate) if rate else None, "bonus_value": str(bonus_value)})
        return d.id
    return await svc._write(session, chit_id, "close", body, actor, key, work)


async def _disbursement(session: AsyncSession, disb_id: int) -> SchemeDisbursement:
    d = await session.get(SchemeDisbursement, disb_id)
    if d is None:
        raise NotFoundError("Disbursement not found.")
    return d


async def _locked_disbursement(session: AsyncSession, disb_id: int) -> SchemeDisbursement:
    await lock_row(session, SchemeDisbursement, disb_id)
    return (await session.execute(select(SchemeDisbursement).where(SchemeDisbursement.id == disb_id)
                                  .execution_options(populate_existing=True))).scalar_one()


async def cancel_closure(session: AsyncSession, disb_id: int, reason: str, actor: User, *, key: str | None) -> int:
    d0 = await _disbursement(session, disb_id)

    async def work(chit: SchemeChit, k, h):
        d = await _locked_disbursement(session, disb_id)
        if d.status != DISB_ACTIVE:
            raise ConflictError(f"Disbursement {d.disb_no} is already cancelled.")
        if await _has_entries(session, d.id):
            raise ConflictError(f"Disbursement {d.disb_no} has been used or refunded, so the closure stays. "
                                "What is left can still be used.")
        d.status = DISB_CANCELLED
        d.cancel_reason = reason
        d.cancelled_at = dt.datetime.now(dt.timezone.utc)
        d.cancelled_by = actor.id
        d.updated_by = actor.id
        chit.status = CHIT_ACTIVE
        await svc._event(session, chit, "closure_cancelled", actor.id, key=k, req_hash=h, reason=reason,
                         details={"id": d.id, "disb_no": d.disb_no})
        return d.id
    return await svc._write(session, d0.chit_id, f"close_cancel:{disb_id}", ReasonIn(reason=reason), actor, key, work)


async def _has_entries(session: AsyncSession, disb_id: int) -> bool:
    return bool((await session.execute(select(func.count(SchemeDisbursementEntry.id))
                                       .where(SchemeDisbursementEntry.disbursement_id == disb_id))).scalar_one())


def refundable(chit: SchemeChit, d: SchemeDisbursement) -> Decimal | None:
    """What a refund pays now: the unused principal (its cost basis for grams), or None."""
    if not chit.refund_allowed or d.status != DISB_ACTIVE:
        return None
    return money(d.cost_left if d.basis == BASIS_WEIGHT else d.principal_left)


async def refund(session: AsyncSession, disb_id: int, body: RefundIn, actor: User, *, key: str | None) -> int:
    d0 = await _disbursement(session, disb_id)

    async def work(chit: SchemeChit, k, h):
        d = await _locked_disbursement(session, disb_id)
        amount = refundable(chit, d)
        if amount is None:
            raise ConflictError(f"Scheme {chit.scheme_name} does not allow refunds." if not chit.refund_allowed
                                else f"Disbursement {d.disb_no} is cancelled.")
        if body.mode not in sales.MONEY_MODES:
            raise ValidationError(f"Choose a payment mode: {', '.join(sales.MONEY_MODES)}.",
                                  details={"field_errors": {"mode": "Choose a money mode."}})
        if amount <= 0:
            raise ConflictError(f"Nothing of the principal of {d.disb_no} is left to refund.")
        ev = await svc._event(session, chit, "refunded", actor.id, key=k, req_hash=h, reason=body.reason, details={
            "disb_no": d.disb_no, "amount": str(amount), "mode": body.mode, "principal": str(d.principal_left),
            "forfeited_bonus": str(d.bonus_left), "forfeited_offer": str(d.offer_left)})
        e = SchemeDisbursementEntry(
            disbursement_id=d.id, event_id=ev.id, kind=E_REFUND, entry_date=business_today(), offer=_ZERO, bonus=_ZERO,
            principal=d.principal_left, cost=d.cost_left, forfeited_offer=d.offer_left, forfeited_bonus=d.bonus_left,
            amount=amount, mode=body.mode, reference=body.reference, reason=body.reason, created_by=actor.id)
        session.add(e)
        d.principal_left = d.bonus_left = d.offer_left = d.cost_left = _ZERO
        d.updated_by = actor.id
        await session.flush()
        ev.details = {**ev.details, "id": d.id, "entry_id": e.id}
        return d.id
    svc.needs(actor, "scheme:refund", "A scheme refund")
    return await svc._write(session, d0.chit_id, f"refund:{disb_id}", body, actor, key, work)


# ------------------------------------------------------------------ reading
def use_status(d: SchemeDisbursement, entries: list[SchemeDisbursementEntry]) -> str:
    if d.status == DISB_CANCELLED:
        return "Cancelled"
    if any(e.kind == E_REFUND for e in entries):
        return "Refunded"
    if d.offer_left <= 0 and d.bonus_left <= 0 and d.principal_left <= 0:
        return "Used"
    reversed_ids = {e.reverses_id for e in entries if e.kind == E_REVERSAL}
    live = [e for e in entries if e.kind != E_REVERSAL and e.id not in reversed_ids]
    return "Partially Used" if live else "Completed"


async def disbursement_out(session: AsyncSession, chit: SchemeChit, d: SchemeDisbursement) -> DisbursementOut:
    entries = list((await session.execute(select(SchemeDisbursementEntry)
                                          .where(SchemeDisbursementEntry.disbursement_id == d.id)
                                          .order_by(SchemeDisbursementEntry.id))).scalars())
    names = await sales.user_names(session, {d.created_by, *(e.created_by for e in entries)})
    reversed_ids = {e.reverses_id for e in entries if e.reverses_id}
    inr = d.basis == BASIS_INR
    return DisbursementOut(
        id=d.id, disb_no=d.disb_no, chit_id=d.chit_id, disb_date=d.disb_date, closure_type=d.closure_type,
        basis=d.basis, disbursement_type=d.disbursement_type, rate=d.rate, employee_name=d.employee_name or "",
        principal_cost=money(d.principal_cost), principal_grams=d.principal_grams, principal_open=_unit(d, d.principal_open),
        bonus_eligible=d.bonus_eligible, bonus_open=_unit(d, d.bonus_open), bonus_value=money(d.bonus_value),
        offer_amount=money(d.offer_amount), offer_reason=d.offer_reason or "", offer_left=money(d.offer_left),
        bonus_left=_unit(d, d.bonus_left), principal_left=_unit(d, d.principal_left), cost_left=money(d.cost_left),
        available_inr=money(d.offer_left + d.bonus_left + d.principal_left) if inr else None,
        available_grams=w3(d.bonus_left + d.principal_left) if not inr else None,
        use_status=use_status(d, entries), remarks=d.remarks or "", status=d.status,
        cancel_reason=d.cancel_reason or "", can_cancel=d.status == DISB_ACTIVE and not entries,
        refundable=refundable(chit, d),
        entries=[EntryOut(id=e.id, kind=e.kind, entry_date=e.entry_date, offer=money(e.offer), bonus=_unit(d, e.bonus),
                          principal=_unit(d, e.principal), cost=money(e.cost), forfeited_offer=money(e.forfeited_offer),
                          forfeited_bonus=_unit(d, e.forfeited_bonus), amount=money(e.amount), rate=e.rate,
                          mode=e.mode or "", reference=e.reference or "", source_type=e.source_type or "",
                          source_id=e.source_id, source_ref=e.reference or "", reverses_id=e.reverses_id,
                          reversed=e.id in reversed_ids, reason=e.reason or "",
                          created_by_name=names.get(e.created_by, ""), created_at=e.created_at) for e in entries],
        created_by_name=names.get(d.created_by, ""), created_at=d.created_at)


def _unit(d: SchemeDisbursement, v) -> Decimal:
    return money(v) if d.basis == BASIS_INR else w3(v)


async def for_chit(session: AsyncSession, chit: SchemeChit) -> tuple[DisbursementOut | None, list[str]]:
    rows = list((await session.execute(select(SchemeDisbursement).where(SchemeDisbursement.chit_id == chit.id)
                                       .order_by(SchemeDisbursement.id))).scalars())
    active = next((d for d in rows if d.status == DISB_ACTIVE), None)
    return (await disbursement_out(session, chit, active) if active else None,
            [d.disb_no for d in rows if d.status == DISB_CANCELLED])


async def statuses(session: AsyncSession, chit_ids: list[int]) -> dict[int, tuple[str, str]]:
    """(Dis. ID, use status) of each closed chit's active disbursement, for the lists."""
    if not chit_ids:
        return {}
    ds = list((await session.execute(select(SchemeDisbursement).where(
        SchemeDisbursement.chit_id.in_(chit_ids), SchemeDisbursement.status == DISB_ACTIVE))).scalars())
    if not ds:
        return {}
    entries: dict[int, list] = {}
    for e in (await session.execute(select(SchemeDisbursementEntry).where(
            SchemeDisbursementEntry.disbursement_id.in_([d.id for d in ds])))).scalars():
        entries.setdefault(e.disbursement_id, []).append(e)
    return {d.chit_id: (d.disb_no, use_status(d, entries.get(d.id, []))) for d in ds}


async def voucher(session: AsyncSession, disb_id: int) -> DisbursementVoucher:
    d = await _disbursement(session, disb_id)
    chit = await svc._chit(session, d.chit_id)
    paid = chit.due_offset + int((await session.execute(select(func.coalesce(func.sum(SchemePayment.instalments), 0))
                                                        .where(SchemePayment.chit_id == chit.id,
                                                               SchemePayment.status == PAY_ACTIVE))).scalar_one())
    return DisbursementVoucher(
        seller=await svc._seller(session), show_rate=await svc.show_rate(session),
        disbursement=await disbursement_out(session, chit, d), chit_no=chit.chit_no,
        scheme_name=chit.scheme_name, kind=chit.kind, adjustment_type=chit.adjustment_type,
        customer_name=chit.customer_name, customer_mobile=chit.customer_mobile, customer_address=chit.customer_address,
        enrol_date=chit.enrol_date, maturity_date=chit.maturity_date, months=chit.months, dues_paid=paid)
