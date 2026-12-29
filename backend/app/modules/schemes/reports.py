"""Savings Scheme, Batch D (owner-approved 2026-12-23): the ten scheme reports, the customer's scheme
statement, the dashboard figures and the scheme lines of the Profit & Loss. Read-only.

Reports (``report:scheme``; the period is a business-date range, Maturity Due may look ahead):

1. Collections          receipts by payment date (or Day Book posting date); current / late / imported apart
2. Active Schemes       the chit list (``service.list_chits``), active chits
3. Pending Instalments  active chits with an overdue due: dues and ₹ pending
4. Maturity Due         active chits by maturity date; "matured, not closed" when the date is reached
5. Scheme Closures      disbursements created in the period (cancelled ones shown, never counted)
6. Disbursement Register  every movement of a disbursement: uses on bills and orders, reversals, refunds
7. Unused Disbursements   active disbursements with something left; Weight valued at today's rate
8. Gift Register        gifts issued in the period; pending = active chits with no gift (chit list)
9. Employee Performance enrolments (chit employee), collections (receipt agent), closures
10. Scheme Liability    as of a date, rebuilt from history: payment versions and voids known by that day,
                        closures (and closure cancellations), disbursement entries dated by then.
                        Liability = principal + earned bonus (P11) + offer - used + reversed - refunded.

Nothing here is revenue: collections are a liability; saved grams are never Shop Metal Stock.

By branch (docs/INSTANCES_AND_BRANCHES.md §8): a chit, what is due on it and what the shop holds for it belong to the branch that
enrolled it; a receipt, a refund and a gift to the branch where they were taken or given; a closure to the branch that closed it; a
use to the branch of the bill or order. The customer's own statement is always whole.
"""
import datetime as dt
from decimal import Decimal

from sqlalchemy import and_, case, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.dates import business_today, business_tz
from app.common.list_query import ListParams, SortParams, apply_list_query, ilike, sort_items
from app.common.money import money
from app.core.exceptions import ValidationError
from app.modules.branches import service as branches
from app.modules.sales.models import Sale
from app.modules.sales.pricing import w3
from app.modules.schemes import rules
from app.modules.schemes import service as svc
from app.modules.schemes.models import (
    BASIS_INR, BASIS_WEIGHT, CHIT_ACTIVE, CHIT_CANCELLED, CLOSE_EARLY, DISB_ACTIVE, DISB_CANCELLED, E_REFUND, E_REVERSAL, E_USE,
    GIFT_ISSUED, IMPORTED, MONEY, PAY_ACTIVE, PAY_CANCELLED, WEIGHT, SchemeChit, SchemeDisbursement,
    SchemeDisbursementEntry, SchemeGiftIssue, SchemePayment, SchemePaymentVersion,
)
from app.modules.schemes.schemas import (
    ClosureRow, CollectionRow, CustomerStatement, EmployeeRow, GiftRow, LiabilityRow, MovementRow, SchemeDashboard,
    SchemePaged, StatementRow, UnusedRow,
)

_ZERO = Decimal("0")
MAX_RANGE_DAYS = 3660
NOT_ASSIGNED = "Not assigned"


def _bdate(ts: dt.datetime | None) -> dt.date | None:
    """A stored UTC time as the shop's business date."""
    if ts is None:
        return None
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=dt.timezone.utc)
    return ts.astimezone(business_tz()).date()


def check_range(date_from: dt.date, date_to: dt.date, *, future: bool = False) -> None:
    if date_from > date_to:
        raise ValidationError("From date must be on or before To date.", details={"field": "date_from"})
    if not future and date_to > business_today():
        raise ValidationError("The period cannot end after today.", details={"field": "date_to"})
    if (date_to - date_from).days > MAX_RANGE_DAYS:
        raise ValidationError("The period is too long (at most ten years).", details={"field": "date_from"})


async def _page(session: AsyncSession, stmt, params: ListParams) -> tuple[list, int]:
    total = (await session.execute(select(func.count()).select_from(stmt.order_by(None).subquery()))).scalar_one()
    rows = (await session.execute(stmt.limit(params.page_size).offset((params.page - 1) * params.page_size))).all()
    return list(rows), int(total)


def _search(params: ListParams, *cols):
    if params.search and params.search.strip():
        return [or_(*(ilike(c, params.search) for c in cols))]
    return []


def _nosearch(params: ListParams) -> ListParams:
    return params.model_copy(update={"search": None})


# ================================================================== 1. Collections
async def collections(session: AsyncSession, date_from: dt.date, date_to: dt.date, params: ListParams, *,
                      basis: str = "payment", entry_kind: str | None = None, mode: str | None = None,
                      kind: str | None = None, scheme_type_id: int | None = None, agent_id: int | None = None,
                      status: str | None = None) -> SchemePaged:
    """``basis`` payment: the day the money was received; posting: the Day Book day (late entries on the
    entry day, imported history never). Totals count active receipts only; voided ones are listed apart."""
    check_range(date_from, date_to)
    P, C = SchemePayment, SchemeChit
    day = P.posting_date if basis == "posting" else P.payment_date
    conds = [await branches.shown(session, P.branch_id), day >= date_from, day <= date_to]
    for col, v in ((P.entry_kind, entry_kind), (P.mode, mode), (C.kind, kind), (C.scheme_type_id, scheme_type_id),
                   (P.agent_id, agent_id), (P.status, status)):
        if v:
            conds.append(col == v)
    conds += _search(params, P.receipt_no, C.chit_no, C.customer_name, C.customer_mobile, P.reference, P.source_ref)
    stmt = apply_list_query(
        select(P, C).join(C, P.chit_id == C.id).where(*conds),
        {"receipt_no": P.receipt_no, "payment_date": P.payment_date, "entered_on": P.entered_on,
         "posting_date": P.posting_date, "chit_no": C.chit_no, "customer_name": C.customer_name,
         "scheme_name": C.scheme_name, "entry_kind": P.entry_kind, "instalments": P.instalments, "amount": P.amount,
         "grams": P.grams, "rate": P.rate, "mode": P.mode, "agent_name": P.agent_name, "status": P.status},
        _nosearch(params), tiebreak=P.id, default_sort=P.payment_date)
    rows, total = await _page(session, stmt, params)
    items = [CollectionRow(
        id=p.id, receipt_no=p.receipt_no or "", chit_id=c.id, chit_no=c.chit_no, customer_id=c.customer_id,
        customer_name=c.customer_name, scheme_name=c.scheme_name, kind=c.kind, entry_kind=p.entry_kind,
        payment_date=p.payment_date, entered_on=p.entered_on, posting_date=p.posting_date, instalments=p.instalments,
        amount=money(p.amount), rate=p.rate, grams=w3(p.grams) if p.grams is not None else None, mode=p.mode,
        reference=p.reference or "", agent_name=p.agent_name or "", version=p.version, status=p.status,
        source_ref=p.source_ref or "") for p, c in rows]
    base = select(P).join(C, P.chit_id == C.id).where(*conds)
    by_kind = {k: (int(n), money(a), w3(g)) for k, n, a, g in (await session.execute(
        base.with_only_columns(P.entry_kind, func.count(), func.coalesce(func.sum(P.amount), 0),
                               func.coalesce(func.sum(P.grams), 0))
        .where(P.status == PAY_ACTIVE).group_by(P.entry_kind))).all()}
    by_mode = [{"mode": m, "receipts": int(n), "amount": str(money(a))} for m, n, a in (await session.execute(
        base.with_only_columns(P.mode, func.count(), func.coalesce(func.sum(P.amount), 0))
        .where(P.status == PAY_ACTIVE).group_by(P.mode).order_by(P.mode))).all()]
    voided = (await session.execute(base.with_only_columns(func.count()).where(P.status == PAY_CANCELLED))).scalar_one()
    tot = [sum((v[i] for v in by_kind.values()), 0 if i == 0 else _ZERO) for i in range(3)]
    summary = {"receipts": tot[0], "amount": str(money(tot[1])), "grams": str(w3(tot[2])), "voided": int(voided),
               "by_mode": by_mode}
    for k in ("current", "late", "imported"):
        n, a, g = by_kind.get(k, (0, _ZERO, _ZERO))
        summary.update({f"{k}_receipts": n, f"{k}_amount": str(money(a)), f"{k}_grams": str(w3(g))})
    return SchemePaged(total=total, items=items, summary=summary)


# ================================================================== 3. Pending Instalments (summary)
async def _active_dues(session: AsyncSession) -> list[tuple[SchemeChit, int]]:
    """Every active chit with its dues paid (offset included)."""
    P, C = SchemePayment, SchemeChit
    dues = (select(func.coalesce(func.sum(P.instalments), 0)).where(P.chit_id == C.id, P.status == PAY_ACTIVE)
            .correlate(C).scalar_subquery())
    return [(c, int(c.due_offset + d)) for c, d in (await session.execute(
        select(C, dues).where(await branches.shown(session, C.branch_id), C.status == CHIT_ACTIVE))).all()]


async def pending_summary(session: AsyncSession) -> dict:
    today = business_today()
    chits = dues = 0
    amount = _ZERO
    for c, paid in await _active_dues(session):
        n = svc._overdue(c, paid, today)
        if n:
            chits, dues, amount = chits + 1, dues + n, amount + c.instalment * n
    return {"chits": chits, "dues": dues, "amount": str(money(amount))}


# ================================================================== 5. Scheme Closures
async def closures(session: AsyncSession, date_from: dt.date, date_to: dt.date, params: ListParams, *,
                   closure_type: str | None = None, basis: str | None = None, kind: str | None = None,
                   status: str | None = None) -> SchemePaged:
    check_range(date_from, date_to)
    D, C = SchemeDisbursement, SchemeChit
    conds = [await branches.shown(session, D.branch_id), D.disb_date >= date_from, D.disb_date <= date_to]
    for col, v in ((D.closure_type, closure_type), (D.basis, basis), (C.kind, kind), (D.status, status)):
        if v:
            conds.append(col == v)
    conds += _search(params, D.disb_no, C.chit_no, C.customer_name, C.customer_mobile)
    stmt = apply_list_query(
        select(D, C).join(C, D.chit_id == C.id).where(*conds),
        {"disb_no": D.disb_no, "disb_date": D.disb_date, "chit_no": C.chit_no, "customer_name": C.customer_name,
         "scheme_name": C.scheme_name, "closure_type": D.closure_type, "basis": D.basis,
         "principal_cost": D.principal_cost, "principal_grams": D.principal_grams, "bonus_value": D.bonus_value,
         "offer_amount": D.offer_amount, "employee_name": D.employee_name, "status": D.status},
        _nosearch(params), tiebreak=D.id, default_sort=D.disb_date)
    rows, total = await _page(session, stmt, params)
    unit = lambda d, v: money(v) if d.basis == BASIS_INR else w3(v)   # noqa: E731
    items = [ClosureRow(
        id=d.id, disb_no=d.disb_no, disb_date=d.disb_date, chit_id=c.id, chit_no=c.chit_no,
        customer_name=c.customer_name, scheme_name=c.scheme_name, kind=c.kind, closure_type=d.closure_type,
        basis=d.basis, rate=d.rate, principal_cost=money(d.principal_cost), principal_grams=d.principal_grams,
        principal_open=unit(d, d.principal_open), bonus_open=unit(d, d.bonus_open), bonus_value=money(d.bonus_value),
        offer_amount=money(d.offer_amount), employee_name=d.employee_name or "", status=d.status,
        cancel_reason=d.cancel_reason or "") for d, c in rows]
    base = select(D).join(C, D.chit_id == C.id).where(*conds)
    s = func.coalesce
    n, cost, grams, bonus, offer, early = (await session.execute(base.with_only_columns(
        func.count(), s(func.sum(D.principal_cost), 0), s(func.sum(D.principal_grams), 0), s(func.sum(D.bonus_value), 0),
        s(func.sum(D.offer_amount), 0), s(func.sum(case((D.closure_type == CLOSE_EARLY, 1), else_=0)), 0))
        .where(D.status == DISB_ACTIVE))).one()
    cancelled = (await session.execute(base.with_only_columns(func.count()).where(D.status == DISB_CANCELLED))).scalar_one()
    return SchemePaged(total=total, items=items, summary={
        "closures": int(n), "maturity": int(n) - int(early), "early": int(early), "cancelled": int(cancelled),
        "principal_cost": str(money(cost)), "principal_grams": str(w3(grams)), "bonus_value": str(money(bonus)),
        "offer_amount": str(money(offer)), "benefits": str(money(Decimal(bonus) + Decimal(offer)))})


# ================================================================== 6. Disbursement Register
async def movements(session: AsyncSession, date_from: dt.date, date_to: dt.date, params: ListParams, *,
                    kind: str | None = None, source_type: str | None = None) -> SchemePaged:
    check_range(date_from, date_to)
    E, D, C = SchemeDisbursementEntry, SchemeDisbursement, SchemeChit
    conds = [await branches.shown(session, E.branch_id), E.entry_date >= date_from, E.entry_date <= date_to]
    if kind:
        conds.append(E.kind == kind)
    if source_type:
        conds.append(E.source_type == source_type)
    conds += _search(params, D.disb_no, C.chit_no, C.customer_name, E.reference)
    stmt = apply_list_query(
        select(E, D, C).join(D, E.disbursement_id == D.id).join(C, D.chit_id == C.id).where(*conds),
        {"entry_date": E.entry_date, "kind": E.kind, "disb_no": D.disb_no, "chit_no": C.chit_no,
         "customer_name": C.customer_name, "reference": E.reference, "amount": E.amount, "waiver": E.waiver,
         "rounding": E.rounding, "source_type": E.source_type},
        _nosearch(params), tiebreak=E.id, default_sort=E.entry_date)
    rows, total = await _page(session, stmt, params)
    ids = [e.id for e, _d, _c in rows]
    reversed_ids = set() if not ids else set((await session.execute(
        select(E.reverses_id).where(E.reverses_id.in_(ids)))).scalars())

    def unit(d, v):
        return money(v) if d.basis == BASIS_INR else w3(v)
    items = [MovementRow(
        id=e.id, entry_date=e.entry_date, kind=e.kind, disbursement_id=d.id, disb_no=d.disb_no, basis=d.basis,
        chit_id=c.id, chit_no=c.chit_no, customer_name=c.customer_name, source_type=e.source_type or "",
        source_id=e.source_id, reference=e.reference or "", amount=money(e.amount),
        grams=w3(e.bonus + e.principal) if d.basis == BASIS_WEIGHT else None, offer=money(e.offer),
        bonus=unit(d, e.bonus), principal=unit(d, e.principal), cost=money(e.cost), waiver=money(e.waiver),
        rounding=money(e.rounding), rate=e.rate, mode=e.mode or "", reversed=e.id in reversed_ids)
        for e, d, c in rows]
    s = func.coalesce
    agg = (await session.execute(
        select(E.kind, E.source_type, func.count(), s(func.sum(E.amount), 0), s(func.sum(E.waiver), 0),
               s(func.sum(E.rounding), 0)).join(D, E.disbursement_id == D.id).join(C, D.chit_id == C.id)
        .where(*conds).group_by(E.kind, E.source_type))).all()
    summary: dict = {}
    for k, src, n, a, w, r in agg:
        key = k if k == E_REFUND else f"{k}_{src or 'other'}"
        summary[f"{key}_count"] = summary.get(f"{key}_count", 0) + int(n)
        summary[f"{key}_amount"] = str(money(Decimal(summary.get(f"{key}_amount", "0")) + Decimal(a)))
        sign = -1 if k == E_REVERSAL else 1
        if k != E_REFUND:
            summary["waiver"] = str(money(Decimal(summary.get("waiver", "0")) + sign * Decimal(w)))
            summary["rounding"] = str(money(Decimal(summary.get("rounding", "0")) + sign * Decimal(r)))
    used = sum((Decimal(a) * (-1 if k == E_REVERSAL else 1) for k, _s, _n, a, _w, _r in agg if k != E_REFUND), _ZERO)
    summary["net_used"] = str(money(used))
    summary.setdefault("waiver", "0.00")
    summary.setdefault("rounding", "0.00")
    return SchemePaged(total=total, items=items, summary=summary)


# ================================================================== 7. Unused Disbursements
def _available(d: SchemeDisbursement) -> tuple[Decimal, Decimal]:
    """(₹, grams) still to be used: INR basis all in ₹; WEIGHT basis grams, plus the offer in ₹."""
    if d.basis == BASIS_INR:
        return money(d.offer_left + d.bonus_left + d.principal_left), Decimal("0.000")
    return money(d.offer_left), w3(d.bonus_left + d.principal_left)


async def unused(session: AsyncSession, params: ListParams, *, basis: str | None = None,
                 closure_type: str | None = None, min_age: int | None = None) -> SchemePaged:
    D, C = SchemeDisbursement, SchemeChit
    today = business_today()
    conds = [await branches.shown(session, C.branch_id), D.status == DISB_ACTIVE, (D.offer_left + D.bonus_left + D.principal_left) > 0]
    for col, v in ((D.basis, basis), (D.closure_type, closure_type)):
        if v:
            conds.append(col == v)
    if min_age:
        conds.append(D.disb_date <= today - dt.timedelta(days=min_age))
    conds += _search(params, D.disb_no, C.chit_no, C.customer_name, C.customer_mobile)
    stmt = apply_list_query(
        select(D, C).join(C, D.chit_id == C.id).where(*conds),
        {"disb_no": D.disb_no, "disb_date": D.disb_date, "age_days": D.disb_date, "chit_no": C.chit_no,
         "customer_name": C.customer_name, "basis": D.basis, "closure_type": D.closure_type,
         "cost_left": D.cost_left, "principal_left": D.principal_left},
        _nosearch(params), tiebreak=D.id, default_sort=D.disb_date)
    if params.sort_by == "age_days":    # older first = earlier date
        stmt = stmt.order_by(None).order_by(D.disb_date.desc() if params.sort_dir == "asc" else D.disb_date, D.id)
    rows, total = await _page(session, stmt, params)
    rate = await svc.base_rate(session, today)

    def row(d, c):
        inr, grams = _available(d)
        unit = (lambda v: money(v)) if d.basis == BASIS_INR else (lambda v: w3(v))
        return UnusedRow(
            id=d.id, disb_no=d.disb_no, disb_date=d.disb_date, age_days=(today - d.disb_date).days, chit_id=c.id,
            chit_no=c.chit_no, customer_id=c.customer_id, customer_name=c.customer_name,
            customer_mobile=c.customer_mobile or "", closure_type=d.closure_type, basis=d.basis,
            offer_left=money(d.offer_left), bonus_left=unit(d.bonus_left), principal_left=unit(d.principal_left),
            cost_left=money(d.cost_left), available_inr=inr, available_grams=grams if d.basis == BASIS_WEIGHT else None,
            value_today=money(grams * rate) if d.basis == BASIS_WEIGHT and rate else None)
    items = [row(d, c) for d, c in rows]
    all_d = list((await session.execute(select(D).join(C, D.chit_id == C.id).where(*conds))).scalars())
    inr = sum((_available(d)[0] for d in all_d), _ZERO)
    grams = sum((_available(d)[1] for d in all_d), _ZERO)
    cost = sum((d.cost_left for d in all_d if d.basis == BASIS_WEIGHT), _ZERO)
    return SchemePaged(total=total, items=items, summary={
        "disbursements": len(all_d), "available_inr": str(money(inr)), "available_grams": str(w3(grams)),
        "weight_cost": str(money(cost)), "rate_today": str(rate) if rate else None,
        "weight_value": str(money(grams * rate)) if rate else None})


# ================================================================== 8. Gift Register
async def gifts(session: AsyncSession, date_from: dt.date, date_to: dt.date, params: ListParams, *,
                status: str | None = None, source: str | None = None, can_cost: bool = False) -> SchemePaged:
    """Gifts of the Savings Scheme and of sale bills. ``source``: chit / sale."""
    check_range(date_from, date_to)
    G, C, S = SchemeGiftIssue, SchemeChit, Sale
    who = func.coalesce(C.customer_name, S.party_name)
    no = func.coalesce(C.chit_no, S.bill_no)
    conds = [await branches.shown(session, G.branch_id), G.issue_date >= date_from, G.issue_date <= date_to]
    if status:
        conds.append(G.status == status)
    if source:
        conds.append((G.chit_id if source == "chit" else G.sale_id).is_not(None))
    conds += _search(params, no, who, C.customer_mobile, S.party_mobile, G.item)

    def of(stmt):
        return stmt.select_from(G).outerjoin(C, G.chit_id == C.id).outerjoin(S, G.sale_id == S.id).where(*conds)

    stmt = apply_list_query(
        of(select(G, C, S.bill_no, S.party_name)),
        {"issue_date": G.issue_date, "chit_no": no, "customer_name": who, "item": G.item,
         "quantity": G.quantity, "employee_name": G.employee_name, "status": G.status},
        _nosearch(params), tiebreak=G.id, default_sort=G.issue_date)
    rows, total = await _page(session, stmt, params)
    items = [GiftRow(id=gi.id, issue_date=gi.issue_date, chit_id=gi.chit_id, chit_no=c.chit_no if c else "", sale_id=gi.sale_id,
                     bill_no=bill or "", customer_name=c.customer_name if c else party or "",
                     scheme_name=c.scheme_name if c else "", item=gi.item, hsn_code=gi.hsn_code or "",
                     tagged=gi.product_id is not None, unit_cost=gi.unit_cost if can_cost else None,
                     gst_cost=gi.gst_cost if can_cost else None,
                     gst_amount=gi.gst_amount if can_cost else None, quantity=gi.quantity,
                     employee_name=gi.employee_name or "", remarks=gi.remarks or "", status=gi.status)
             for gi, c, bill, party in rows]
    given = G.status == GIFT_ISSUED
    n, q = (await session.execute(of(select(func.count(), func.coalesce(func.sum(G.quantity), 0))).where(given))).one()
    cancelled = (await session.execute(of(select(func.count())).where(~given))).scalar_one()
    by_item = [{"item": i, "issues": int(c), "quantity": int(qq)} for i, c, qq in (await session.execute(
        of(select(G.item, func.count(), func.sum(G.quantity))).where(given).group_by(G.item).order_by(G.item))).all()]
    return SchemePaged(total=total, items=items, summary={"issues": int(n), "quantity": int(q),
                                                          "cancelled": int(cancelled), "by_item": by_item})


# ================================================================== 9. Employee Performance
async def employee_performance(session: AsyncSession, date_from: dt.date, date_to: dt.date) -> list[EmployeeRow]:
    """Enrolments by the chit's employee, collections by the receipt's agent (imported history left out:
    it was not collected here), closures by the closing employee. Cancelled chits, voided receipts and
    cancelled closures are not counted."""
    check_range(date_from, date_to)
    C, P, D = SchemeChit, SchemePayment, SchemeDisbursement
    acc: dict[str, dict] = {}

    def at(name: str | None) -> dict:
        key = (name or "").strip() or NOT_ASSIGNED
        return acc.setdefault(key, dict(employee=key, enrolments=0, enrolled_instalment=_ZERO, receipts=0,
                                        collected=_ZERO, grams=_ZERO, closures=0))
    for name, n, inst in (await session.execute(
            select(C.employee_name, func.count(), func.coalesce(func.sum(C.instalment), 0))
            .where(await branches.shown(session, C.branch_id), C.enrol_date >= date_from, C.enrol_date <= date_to, C.status != CHIT_CANCELLED)
            .group_by(C.employee_name))).all():
        r = at(name)
        r["enrolments"] += int(n)
        r["enrolled_instalment"] += Decimal(inst)
    for name, n, a, g in (await session.execute(
            select(P.agent_name, func.count(), func.coalesce(func.sum(P.amount), 0), func.coalesce(func.sum(P.grams), 0))
            .where(await branches.shown(session, P.branch_id), P.payment_date >= date_from, P.payment_date <= date_to, P.status == PAY_ACTIVE,
                   P.entry_kind != IMPORTED).group_by(P.agent_name))).all():
        r = at(name)
        r["receipts"] += int(n)
        r["collected"] += Decimal(a)
        r["grams"] += Decimal(g)
    for name, n in (await session.execute(
            select(D.employee_name, func.count()).where(await branches.shown(session, D.branch_id), D.disb_date >= date_from, D.disb_date <= date_to,
                                                        D.status == DISB_ACTIVE).group_by(D.employee_name))).all():
        at(name)["closures"] += int(n)
    rows = [EmployeeRow(**{**r, "enrolled_instalment": money(r["enrolled_instalment"]),
                           "collected": money(r["collected"]), "grams": w3(r["grams"])}) for r in acc.values()]
    return sorted(rows, key=lambda r: (r.employee == NOT_ASSIGNED, -r.collected, r.employee.casefold()))


# ================================================================== 10. Scheme Liability (as of a date)
def _as_of_payments(pays: list[SchemePayment], versions: dict[int, list[SchemePaymentVersion]], day: dt.date) -> list:
    """The receipts of a chit as the books stood at the end of ``day``: the version in force then (a receipt
    entered later, late or imported, counts with its first version), voids made by then left out, and only
    those paid on or before the day."""
    out = []
    for p in pays:
        if p.status == PAY_CANCELLED and (_bdate(p.cancelled_at) or day) <= day:
            continue
        vs = versions.get(p.id) or []
        known = [v for v in vs if (_bdate(v.created_at) or day) <= day]
        v = known[-1] if known else (vs[0] if vs else p)
        if v.payment_date <= day:
            out.append((p.id, v))
    out.sort(key=lambda t: (t[1].payment_date, t[0]))
    return out


def _bonus_as_of(chit: SchemeChit, pays: list, day: dt.date) -> Decimal:
    """The bonus earned by ``day`` (P11): every instalment paid, maturity reached, the lateness rule met."""
    paid = chit.due_offset + sum(v.instalments for _i, v in pays)
    if paid < chit.months or day < chit.maturity_date:
        return _ZERO
    n, rows = chit.due_offset, []
    for _i, v in pays:
        rows.append((v.payment_date, n + 1, n + v.instalments))
        n += v.instalments
    if rules.late_dues(chit.enrol_date, chit.late_days if chit.late_rule == "within_days" else None, rows):
        return _ZERO
    cost = money(sum((v.amount for _i, v in pays), _ZERO))
    grams = w3(sum((v.grams or _ZERO for _i, v in pays), _ZERO)) if chit.kind == WEIGHT else None
    return rules.bonus(chit.kind, chit.bonus_type, chit.bonus_value, chit.months, cost, grams, chit.instalment)


def _closed_figures(d: SchemeDisbursement, entries: list[SchemeDisbursementEntry]) -> dict:
    o, b, p, cost = Decimal(d.offer_amount), Decimal(d.bonus_open), Decimal(d.principal_open), Decimal(d.principal_cost)
    used = refunded = forfeited_o = forfeited_b = _ZERO
    for e in entries:
        sign = 1 if e.kind == E_REVERSAL else -1
        o += sign * e.offer
        b += sign * e.bonus
        p += sign * e.principal
        cost += sign * e.cost
        if e.kind == E_REFUND:
            o -= e.forfeited_offer
            b -= e.forfeited_bonus
            refunded += e.amount
            forfeited_o += e.forfeited_offer
            forfeited_b += e.forfeited_bonus
        else:
            used -= sign * e.amount
    return dict(offer=o, bonus=b, principal=p, cost=cost, used=used, refunded=refunded, forfeited_o=forfeited_o,
                forfeited_b=forfeited_b)


async def liability(session: AsyncSession, as_of: dt.date, params: ListParams, sort: SortParams | None = None, *,
                    kind: str | None = None, state: str | None = None, scheme_type_id: int | None = None,
                    settled: bool = False) -> SchemePaged:
    if as_of > business_today():
        raise ValidationError("The date cannot be after today.", details={"field": "as_of"})
    rows = await liability_rows(session, as_of, kind=kind, scheme_type_id=scheme_type_id, settled=settled, here=await branches.seen(session))
    if state:
        rows = [r for r in rows if r.state == state]
    if params.search and params.search.strip():
        q = params.search.strip().casefold()
        rows = [r for r in rows if q in r.chit_no.casefold() or q in r.customer_name.casefold()
                or q in r.scheme_name.casefold() or q in r.disb_no.casefold()]
    rate = await svc.base_rate(session, as_of)
    tot = lambda f: sum((getattr(r, f) or _ZERO for r in rows), _ZERO)   # noqa: E731
    summary = {
        "as_of": as_of.isoformat(), "rate": str(rate) if rate else None, "chits": len(rows),
        "open": sum(1 for r in rows if r.state == "open"), "matured": sum(1 for r in rows if r.state == "matured"),
        "closed": sum(1 for r in rows if r.state == "closed"),
        "principal_cost": str(money(tot("principal_cost"))), "bonus_unrecognised": str(money(tot("bonus_unrecognised"))),
        "offer": str(money(tot("offer"))), "used_inr": str(money(tot("used_inr"))),
        "refunded_inr": str(money(tot("refunded_inr"))), "forfeited_inr": str(money(tot("forfeited_inr"))),
        "available_inr": str(money(tot("available_inr"))), "available_grams": str(w3(tot("available_grams"))),
        "value_inr": str(money(tot("value_inr"))) if rate else None,
        "unrealised": str(money(tot("unrealised"))) if rate else None,
        "liability_inr": str(money(tot("available_inr") + tot("value_inr"))) if rate else None,
    }
    values = {k: (lambda r, k=k: getattr(r, k)) for k in LiabilityRow.model_fields}
    rows = sort_items(rows, sort, values)
    start = (params.page - 1) * params.page_size
    return SchemePaged(total=len(rows), items=rows[start:start + params.page_size], summary=summary)


async def liability_rows(session: AsyncSession, as_of: dt.date, *, kind: str | None = None,
                         scheme_type_id: int | None = None, customer_id: int | None = None,
                         settled: bool = False, here: tuple[int, ...] | None = None) -> list[LiabilityRow]:
    """``here``: the chits these branches enrolled; None: of the whole shop."""
    C, P, V, D, E = SchemeChit, SchemePayment, SchemePaymentVersion, SchemeDisbursement, SchemeDisbursementEntry
    stmt = select(C).where(C.enrol_date <= as_of)
    if here is not None:
        stmt = stmt.where(C.branch_id.in_(here))
    for col, v in ((C.kind, kind), (C.scheme_type_id, scheme_type_id), (C.customer_id, customer_id)):
        if v:
            stmt = stmt.where(col == v)
    chits = list((await session.execute(stmt.order_by(C.chit_no))).scalars())
    ids = [c.id for c in chits]
    if not ids:
        return []
    pays: dict[int, list[SchemePayment]] = {}
    for p in (await session.execute(select(P).where(P.chit_id.in_(ids)).order_by(P.id))).scalars():
        pays.setdefault(p.chit_id, []).append(p)
    versions: dict[int, list[SchemePaymentVersion]] = {}
    for v in (await session.execute(select(V).join(P, V.payment_id == P.id).where(P.chit_id.in_(ids))
                                    .order_by(V.payment_id, V.version))).scalars():
        versions.setdefault(v.payment_id, []).append(v)
    disb: dict[int, SchemeDisbursement] = {}
    for d in (await session.execute(select(D).where(D.chit_id.in_(ids), D.disb_date <= as_of).order_by(D.id))).scalars():
        if d.status == DISB_ACTIVE or (_bdate(d.cancelled_at) or as_of) > as_of:
            disb[d.chit_id] = d          # the closure in force at the end of the day
    entries: dict[int, list[SchemeDisbursementEntry]] = {}
    if disb:
        for e in (await session.execute(select(E).where(E.disbursement_id.in_([d.id for d in disb.values()]),
                                                        E.entry_date <= as_of).order_by(E.id))).scalars():
            entries.setdefault(e.disbursement_id, []).append(e)
    rate = await svc.base_rate(session, as_of)
    out = []
    for c in chits:
        d = disb.get(c.id)
        common = dict(chit_id=c.id, chit_no=c.chit_no, customer_id=c.customer_id, customer_name=c.customer_name,
                      scheme_name=c.scheme_name, kind=c.kind)
        if d is not None:
            f = _closed_figures(d, entries.get(d.id, []))
            inr_basis = d.basis == BASIS_INR
            avail_inr = money(f["offer"] + f["bonus"] + f["principal"]) if inr_basis else money(f["offer"])
            avail_g = Decimal("0.000") if inr_basis else w3(f["bonus"] + f["principal"])
            forfeited = f["forfeited_o"] + (f["forfeited_b"] if inr_basis else
                                            (money(d.bonus_value * f["forfeited_b"] / d.bonus_open) if d.bonus_open else _ZERO))
            row = LiabilityRow(
                **common, state="closed", state_label=f"Closed ({d.closure_type})", disb_no=d.disb_no,
                principal_cost=money(f["cost"]), principal_grams=None if inr_basis else w3(f["principal"]),
                bonus=money(f["bonus"]) if inr_basis else w3(f["bonus"]), bonus_unit="INR" if inr_basis else "g",
                bonus_unrecognised=Decimal("0.00"), offer=money(f["offer"]),
                opening_inr=money(d.principal_open + d.bonus_open + d.offer_amount) if inr_basis else money(d.offer_amount),
                used_inr=money(f["used"]), refunded_inr=money(f["refunded"]), forfeited_inr=money(forfeited),
                available_inr=avail_inr, available_grams=avail_g,
                value_inr=money(avail_g * rate) if rate and not inr_basis else (Decimal("0.00") if rate else None),
                unrealised=(money(w3(f["principal"]) * rate) - money(f["cost"])) if rate and not inr_basis
                else (Decimal("0.00") if rate else None))
        else:
            ps = _as_of_payments(pays.get(c.id, []), versions, as_of)
            if not ps and not settled:
                continue
            cost = money(sum((v.amount for _i, v in ps), _ZERO))
            grams = w3(sum((v.grams or _ZERO for _i, v in ps), _ZERO))
            bonus = _bonus_as_of(c, ps, as_of)
            matured = bool(ps) and as_of >= c.maturity_date and c.due_offset + sum(v.instalments for _i, v in ps) >= c.months
            weight = c.kind == WEIGHT
            bonus_inr = (money(bonus * rate) if rate else Decimal("0.00")) if weight else money(bonus)
            avail_g = w3(grams + bonus) if weight else Decimal("0.000")
            row = LiabilityRow(
                **common, state="matured" if matured else "open",
                state_label="Matured – not closed" if matured else "Active", disb_no="", principal_cost=cost,
                principal_grams=grams if weight else None, bonus=w3(bonus) if weight else money(bonus),
                bonus_unit="g" if weight else "INR", bonus_unrecognised=bonus_inr, offer=Decimal("0.00"),
                opening_inr=Decimal("0.00"), used_inr=Decimal("0.00"), refunded_inr=Decimal("0.00"),
                forfeited_inr=Decimal("0.00"), available_inr=Decimal("0.00") if weight else money(cost + bonus),
                available_grams=avail_g,
                value_inr=(money(avail_g * rate) if weight else Decimal("0.00")) if rate else None,
                unrealised=(money(grams * rate) - cost if weight else Decimal("0.00")) if rate else None)
        if settled or row.available_inr or row.available_grams:
            out.append(row)
    return out


# ================================================================== customer statement
async def customer_statement(session: AsyncSession, customer_id: int) -> CustomerStatement:
    """Every chit of the customer, and one chronological statement of what each chit holds: receipts,
    closures (bonus, offer, a Weight chit taken in ₹), uses on bills and orders, their reversals and refunds.
    ``cash`` is money really received or paid out; ``inr`` / ``grams`` change what the customer is owed.
    Never part of the general Customer Ledger."""
    C, P, D, E = SchemeChit, SchemePayment, SchemeDisbursement, SchemeDisbursementEntry
    chits_rows = await svc.chits_of_customer(session, customer_id)
    chits = {c.id: c for c in (await session.execute(select(C).where(C.customer_id == customer_id))).scalars()}
    ids = list(chits)
    events: list[tuple] = []    # (date, order, chit_id, document, description, cash, inr, grams, status)
    if ids:
        for p in (await session.execute(select(P).where(P.chit_id.in_(ids)).order_by(P.payment_date, P.id))).scalars():
            c = chits[p.chit_id]
            void = p.status == PAY_CANCELLED
            label = {"late": "Payment (entered later)", "imported": "Payment (imported history)"}.get(p.entry_kind, "Payment")
            desc = f"{label}, {p.instalments} instalment{'s' if p.instalments > 1 else ''}, {p.mode}"
            if c.kind == WEIGHT:
                desc += f" at ₹{money(p.rate)}/g"
            amt = _ZERO if void else money(p.amount)
            events.append((p.payment_date, 0, p.id, p.chit_id, p.receipt_no or p.source_ref or "—", desc,
                           _ZERO if p.entry_kind == IMPORTED else amt, _ZERO if c.kind == WEIGHT else amt,
                           _ZERO if void or c.kind == MONEY else w3(p.grams), "voided" if void else ""))
        disbs = list((await session.execute(select(D).where(D.chit_id.in_(ids)).order_by(D.id))).scalars())
        for d in disbs:
            c = chits[d.chit_id]
            if d.basis == BASIS_WEIGHT:
                inr, grams = money(d.offer_amount), w3(d.bonus_open)
            elif c.kind == WEIGHT:      # a Weight chit taken in rupees (maturity) or closed early
                inr, grams = money(d.principal_open + d.bonus_open + d.offer_amount), -w3(d.principal_grams or _ZERO)
            else:
                inr, grams = money(d.bonus_open + d.offer_amount), Decimal("0.000")
            desc = f"Closed ({d.closure_type}): Dis. ID {d.disb_no}"
            if d.bonus_open:
                desc += f", bonus {money(d.bonus_open) if d.basis == BASIS_INR else str(w3(d.bonus_open)) + ' g'}"
            if d.offer_amount:
                desc += f", offer ₹{money(d.offer_amount)}"
            events.append((d.disb_date, 1, d.id, d.chit_id, d.disb_no, desc, _ZERO, inr, grams,
                           "cancelled" if d.status == DISB_CANCELLED else ""))
            if d.status == DISB_CANCELLED:
                events.append((_bdate(d.cancelled_at) or d.disb_date, 2, d.id, d.chit_id, d.disb_no,
                               f"Closure cancelled: {d.cancel_reason}", _ZERO, -inr, -grams, ""))
        dmap = {d.id: d for d in disbs}
        if dmap:
            for e in (await session.execute(select(E).where(E.disbursement_id.in_(list(dmap))).order_by(E.id))).scalars():
                d = dmap[e.disbursement_id]
                sign = 1 if e.kind == E_REVERSAL else -1
                if d.basis == BASIS_INR:
                    inr, grams = sign * (e.offer + e.bonus + e.principal), _ZERO
                else:
                    inr, grams = sign * e.offer, sign * (e.bonus + e.principal)
                cash = _ZERO
                where = {"sale": "bill", "order": "order"}.get(e.source_type or "", "")
                if e.kind == E_REFUND:
                    inr -= e.forfeited_offer + (e.forfeited_bonus if d.basis == BASIS_INR else _ZERO)
                    grams -= e.forfeited_bonus if d.basis == BASIS_WEIGHT else _ZERO
                    cash = -money(e.amount)
                    desc = f"Refund ({e.mode}); bonus and offer left forfeited"
                elif e.kind == E_USE:
                    desc = f"Used on {where} {e.reference}".strip() + (f" (waiver ₹{money(e.waiver)})" if e.waiver else "")
                else:
                    desc = f"Returned from {where} {e.reference}".strip()
                events.append((e.entry_date, 3, e.id, d.chit_id, d.disb_no, desc, cash, money(inr), w3(grams), ""))
    events.sort(key=lambda t: (t[0], t[1], t[2]))
    bal: dict[int, list[Decimal]] = {}
    rows = []
    for day, _o, _i, chit_id, doc, desc, cash, inr, grams, status in events:
        b = bal.setdefault(chit_id, [_ZERO, _ZERO])
        b[0] += inr
        b[1] += grams
        rows.append(StatementRow(date=day, chit_id=chit_id, chit_no=chits[chit_id].chit_no, document=doc,
                                 description=desc, cash=money(cash) + 0, inr=money(inr) + 0, grams=w3(grams) + 0,
                                 balance_inr=money(b[0]) + 0, balance_grams=w3(b[1]) + 0, status=status))
    return CustomerStatement(
        customer_id=customer_id, chits=chits_rows, rows=rows,
        received=money(sum((r.cash for r in rows if r.cash > 0), _ZERO)),
        refunded=money(-sum((r.cash for r in rows if r.cash < 0), _ZERO)),
        available_inr=money(sum((b[0] for b in bal.values()), _ZERO)),
        available_grams=w3(sum((b[1] for b in bal.values()), _ZERO)))


# ================================================================== dashboard
async def dashboard(session: AsyncSession, date_from: dt.date, date_to: dt.date) -> SchemeDashboard:
    check_range(date_from, date_to)
    C, P, D, G = SchemeChit, SchemePayment, SchemeDisbursement, SchemeGiftIssue
    today = business_today()
    s = func.coalesce
    enrolled = await branches.shown(session, C.branch_id)
    by_kind = dict((await session.execute(select(C.kind, func.count()).where(enrolled, C.status == CHIT_ACTIVE)
                                          .group_by(C.kind))).all())

    async def took(d0, d1):
        n, a, g = (await session.execute(select(func.count(), s(func.sum(P.amount), 0), s(func.sum(P.grams), 0)).where(
            await branches.shown(session, P.branch_id), P.status == PAY_ACTIVE, P.posting_date >= d0, P.posting_date <= d1))).one()
        return int(n), money(a), w3(g)
    t_n, t_a, t_g = await took(today, today)
    p_n, p_a, p_g = await took(date_from, date_to)
    o_chits = o_dues = 0
    o_amt = _ZERO
    for c, paid in await _active_dues(session):
        n = svc._overdue(c, paid, today)
        if n:
            o_chits, o_dues, o_amt = o_chits + 1, o_dues + n, o_amt + c.instalment * n
    maturing = (await session.execute(select(func.count()).where(
        enrolled, C.status == CHIT_ACTIVE, C.maturity_date > today, C.maturity_date <= today + dt.timedelta(days=30)))).scalar_one()
    matured = (await session.execute(select(func.count()).where(enrolled, C.status == CHIT_ACTIVE,
                                                                C.maturity_date <= today))).scalar_one()
    ds = list((await session.execute(select(D).join(C, D.chit_id == C.id).where(enrolled, D.status == DISB_ACTIVE,
                                                     (D.offer_left + D.bonus_left + D.principal_left) > 0))).scalars())
    held = {k: (money(a), w3(g)) for k, a, g in (await session.execute(
        select(C.kind, s(func.sum(P.amount), 0), s(func.sum(P.grams), 0)).join(C, P.chit_id == C.id)
        .where(enrolled, C.status == CHIT_ACTIVE, P.status == PAY_ACTIVE).group_by(C.kind))).all()}
    issued = select(G.id).where(G.chit_id == C.id, G.status == GIFT_ISSUED).exists()
    pending_gifts = (await session.execute(select(func.count()).where(enrolled, C.status == CHIT_ACTIVE, ~issued))).scalar_one()
    rate = await svc.base_rate(session, today)
    w_cost, w_grams = held.get(WEIGHT, (Decimal("0.00"), Decimal("0.000")))
    return SchemeDashboard(
        date_from=date_from, date_to=date_to, active_chits=sum(by_kind.values()), active_money=by_kind.get(MONEY, 0),
        active_weight=by_kind.get(WEIGHT, 0), today_receipts=t_n, today_amount=t_a, today_grams=t_g,
        period_receipts=p_n, period_amount=p_a, period_grams=p_g, overdue_chits=o_chits, overdue_dues=o_dues,
        overdue_amount=money(o_amt), maturing_chits=int(maturing), matured_unclosed=int(matured),
        unused_disbursements=len(ds), unused_inr=money(sum((_available(d)[0] for d in ds), _ZERO)),
        unused_grams=w3(sum((_available(d)[1] for d in ds), _ZERO)),
        money_held=held.get(MONEY, (Decimal("0.00"),))[0], weight_held=w_grams, weight_cost=w_cost,
        weight_value=money(w_grams * rate) if rate else None, rate_today=rate, pending_gifts=int(pending_gifts))


# ================================================================== Profit & Loss lines (P7)
async def pl_lines(session: AsyncSession, date_from: dt.date, date_to: dt.date) -> dict:
    """The scheme's operational P&L in the period, each component apart (P7):

    * benefits: bonus + offer of the closures dated in the period, less those of closures cancelled in the
      period, less the part forfeited at a refund in the period;
    * rate difference (Weight disbursements): value of the principal grams used at the use's rate less the
      ₹ collected for them, at the use (a gain is negative); a reversal undoes it;
    * rounding: the stored rounding of each use (P6); a reversal undoes it.
    Principal is never revenue; waivers are Sales discounts already (never counted again here).
    ``by_month`` ("YYYY-MM" -> total) lets the monthly trend add up to the period."""
    D, E = SchemeDisbursement, SchemeDisbursementEntry
    parts: list[tuple[dt.date, str, Decimal]] = []
    inside = lambda day: day is not None and date_from <= day <= date_to   # noqa: E731
    for d in (await session.execute(select(D).where(await branches.shown(session, D.branch_id),
            or_(and_(D.disb_date >= date_from, D.disb_date <= date_to), D.status == DISB_CANCELLED)))).scalars():
        if inside(d.disb_date):
            parts.append((d.disb_date, "benefits", d.bonus_value + d.offer_amount))
        cd = _bdate(d.cancelled_at)
        if d.status == DISB_CANCELLED and inside(cd):
            parts.append((cd, "benefits", -(d.bonus_value + d.offer_amount)))
    # A use and its rounding are of the bill's branch; what a refund forfeits comes off the benefit, so off the branch that closed.
    of_branch = case((E.kind == E_REFUND, D.branch_id), else_=E.branch_id)
    for e, d in (await session.execute(select(E, D).join(D, E.disbursement_id == D.id).where(
            await branches.shown(session, of_branch), E.entry_date >= date_from, E.entry_date <= date_to))).all():
        if e.kind == E_REFUND:
            forfeit_bonus = (e.forfeited_bonus if d.basis == BASIS_INR else
                             (d.bonus_value * e.forfeited_bonus / d.bonus_open if d.bonus_open else _ZERO))
            parts.append((e.entry_date, "benefits", -(e.forfeited_offer + money(forfeit_bonus))))
            continue
        sign = -1 if e.kind == E_REVERSAL else 1
        parts.append((e.entry_date, "rounding", sign * e.rounding))
        if d.basis == BASIS_WEIGHT and e.rate and e.principal:
            parts.append((e.entry_date, "rate_difference", sign * (money(e.principal * e.rate) - e.cost)))
    out = {k: money(sum((a for _d, kk, a in parts if kk == k), _ZERO)) for k in ("benefits", "rate_difference", "rounding")}
    out["total"] = money(out["benefits"] + out["rate_difference"] + out["rounding"])
    months: dict[str, Decimal] = {}
    for day, _k, a in parts:
        months[day.strftime("%Y-%m")] = months.get(day.strftime("%Y-%m"), _ZERO) + a
    out["by_month"] = {m: money(v) for m, v in months.items()}
    return out
