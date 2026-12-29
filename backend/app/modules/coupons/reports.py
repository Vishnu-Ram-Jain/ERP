"""Finding coupons, the Coupon Report and the redemption history (phase 12, docs/COUPON_MODULE.md §6). Read only.

A coupon has one status (``lots.coupon_status``), so the columns of the report always add up to the quantity generated.
"""
import datetime as dt
from collections import Counter
from decimal import Decimal

from sqlalchemy import and_, case, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.dates import business_today, business_tz
from app.common.list_query import SortParams, ilike, order_for, sort_items, user_name_of
from app.common.money import money
from app.modules.branches import service as branches
from app.modules.coupons import codes
from app.modules.coupons.lots import coupon_status, lot_filters, on_days
from app.modules.coupons.models import PRINTED, Coupon, CouponLot, CouponLotTerms, CouponRedemption
from app.modules.coupons.schemas import (
    CouponReport, FoundCoupon, FoundList, RedemptionList, RedemptionOut, ReportFigures, ReportRow,
)
from app.modules.dashboard.service import check_period
from app.modules.sales.models import Sale
from app.modules.sales.service import user_names

OPEN = CouponRedemption.reversed_at.is_(None)


# ================================================================= uses
async def _uses(session: AsyncSession, stmt, *, full_codes: bool) -> list[RedemptionOut]:
    """The uses ``stmt`` selects by id, in its order, with their bill and people."""
    order = list((await session.execute(stmt)).scalars())
    rows = {r[0].id: r for r in (await session.execute(
        select(CouponRedemption, Coupon.serial, Coupon.code, CouponLot.id.label("lot_id"), CouponLot.lot_no, Sale.bill_no,
               Sale.party_name, Sale.employee_name)
        .join(Coupon, Coupon.id == CouponRedemption.coupon_id).join(CouponLot, CouponLot.id == Coupon.lot_id)
        .join(Sale, Sale.id == CouponRedemption.sale_id).where(CouponRedemption.id.in_(order)))).all()} if order else {}
    names = await user_names(session, {u for r in rows.values() for u in (r[0].redeemed_by, r[0].reversed_by)})
    out = []
    for i in order:
        u, serial, code, lot_id, lot_no, bill_no, customer, employee = rows[i]
        out.append(RedemptionOut(
            id=u.id, coupon_id=u.coupon_id, lot_id=lot_id, lot_no=lot_no, serial=serial,
            code=code if full_codes else codes.masked(code), sale_id=u.sale_id, bill_no=bill_no, customer=customer,
            employee=employee, amount=money(u.amount), eligible_amount=money(u.eligible_amount), redeemed_at=u.redeemed_at,
            redeemed_by_name=names.get(u.redeemed_by, ""), reversed_at=u.reversed_at,
            reversed_by_name=names.get(u.reversed_by, ""), reversal_reason=u.reversal_reason))
    return out


async def redemptions(session: AsyncSession, *, date_from: dt.date, date_to: dt.date, state: str | None, search: str | None,
                      full_codes: bool, page: int, page_size: int, sort: SortParams) -> RedemptionList:
    """Every use of a coupon by the day it was used, given back or not. Totals cover every matching row."""
    check_period(date_from, date_to, business_today())
    where = [*on_days(CouponRedemption.redeemed_at, date_from, date_to), await branches.shown(session, Sale.branch_id)]
    if state:
        where.append(OPEN if state == "used" else ~OPEN)
    if search and search.strip():
        where.append(or_(ilike(Sale.bill_no, search), ilike(Sale.party_name, search), ilike(Sale.employee_name, search),
                         ilike(CouponLot.lot_no, search), Coupon.code_key == codes.key_of(search)))

    def joined(*columns):
        return (select(*columns).select_from(CouponRedemption).join(Coupon, Coupon.id == CouponRedemption.coupon_id)
                .join(CouponLot, CouponLot.id == Coupon.lot_id).join(Sale, Sale.id == CouponRedemption.sale_id).where(*where))
    total, used, given = (await session.execute(joined(
        func.count(), func.coalesce(func.sum(case((OPEN, 1), else_=0)), 0),
        func.coalesce(func.sum(case((OPEN, CouponRedemption.amount), else_=0)), 0)))).one()
    order = order_for(sort, {
        "redeemed_at": CouponRedemption.redeemed_at, "lot_no": CouponLot.id, "serial": Coupon.serial, "bill_no": Sale.id,
        "customer": Sale.party_name, "employee": Sale.employee_name, "amount": CouponRedemption.amount,
        "eligible_amount": CouponRedemption.eligible_amount, "redeemed_by_name": user_name_of(CouponRedemption.redeemed_by),
        "reversed_at": CouponRedemption.reversed_at, "reversal_reason": CouponRedemption.reversal_reason,
    }, [CouponRedemption.redeemed_at.desc()], [CouponRedemption.id])
    items = await _uses(session, joined(CouponRedemption.id).order_by(*order).limit(page_size).offset((page - 1) * page_size),
                        full_codes=full_codes)
    return RedemptionList(items=items, total=total, page=page, page_size=page_size, used=int(used), reversed=total - int(used),
                          discount=money(Decimal(str(given))))


# ================================================================= finding a coupon
async def find(session: AsyncSession, search: str, *, full_codes: bool, details: bool, page: int, page_size: int,
               sort: SortParams) -> FoundList:
    """The coupon with exactly this code, or the coupons of the lot with this number. Part of a code finds nothing: it
    would let someone who may not see codes work them out. ``details``: may see bills and customers."""
    where = [or_(Coupon.code_key == codes.key_of(search), func.lower(CouponLot.lot_no) == search.strip().lower())]
    total = (await session.execute(select(func.count(Coupon.id)).join(CouponLot, CouponLot.id == Coupon.lot_id)
                                   .where(*where))).scalar_one()
    in_use = select(CouponRedemption.id).where(CouponRedemption.coupon_id == Coupon.id, OPEN).correlate(Coupon).exists()
    order = order_for(sort, {
        "lot_no": CouponLot.id, "serial": Coupon.serial, "code": Coupon.code if full_codes else None,
        "amount": CouponLotTerms.amount, "valid_until": CouponLotTerms.valid_until, "generated_at": CouponLot.created_at,
        "printed_at": Coupon.printed_at, "cancelled_at": Coupon.cancelled_at}, [CouponLot.id], [Coupon.serial, Coupon.id])
    rows = (await session.execute(
        select(Coupon, CouponLotTerms, CouponLot, in_use).join(CouponLotTerms, CouponLotTerms.id == Coupon.terms_id)
        .join(CouponLot, CouponLot.id == Coupon.lot_id).where(*where).order_by(*order)
        .limit(page_size).offset((page - 1) * page_size))).all()
    last: dict[int, RedemptionOut] = {}
    if details and rows:                     # the latest use wins
        last = {u.coupon_id: u for u in await _uses(session, select(CouponRedemption.id).where(
            CouponRedemption.coupon_id.in_([c.id for c, *_ in rows])).order_by(CouponRedemption.id), full_codes=full_codes)}
    names = await user_names(session, {lot.created_by for _, _, lot, _ in rows})
    today = business_today()
    return FoundList(total=total, page=page, page_size=page_size, details_hidden=not details, items=[FoundCoupon(
        id=c.id, lot_id=lot.id, lot_no=lot.lot_no, serial=c.serial, code=c.code if full_codes else codes.masked(c.code),
        amount=money(t.amount), min_bill=t.min_bill, valid_from=t.valid_from, valid_until=t.valid_until,
        description=t.description, status=coupon_status(c, t, today, used), generated_at=lot.created_at,
        generated_by_name=names.get(lot.created_by, ""), printed_at=c.printed_at, cancelled_at=c.cancelled_at,
        cancel_reason=c.cancel_reason, last_use=last.get(c.id)) for c, t, lot, used in rows])


# ================================================================= the report
_COLUMN = {"unprinted": "unprinted", "waiting": "waiting", "valid": "unused", "not_started": "unused",
           "redeemed": "redeemed", "expired": "expired", "cancelled": "cancelled"}


def _add(into: ReportFigures, n: ReportFigures) -> None:
    for f in ReportFigures.model_fields:
        setattr(into, f, getattr(into, f) + getattr(n, f))


async def report(session: AsyncSession, *, date_from: dt.date, date_to: dt.date, by: str, search: str | None, page: int,
                 page_size: int, sort: SortParams) -> CouponReport:
    """The coupons of the lots generated in the period, as they stand today: a row per lot, or per day of generation."""
    today = business_today()
    check_period(date_from, date_to, today)
    lots = list((await session.execute(select(CouponLot).where(
        *lot_filters(search), *on_days(CouponLot.created_at, date_from, date_to))
        .order_by(CouponLot.id.desc()))).scalars())
    ids = select(CouponLot.id).where(*lot_filters(search), *on_days(CouponLot.created_at, date_from, date_to))
    gone, used = Coupon.cancelled_at.is_not(None).label("cancelled_at"), CouponRedemption.id.is_not(None).label("used")
    groups = (await session.execute(
        select(Coupon.lot_id, Coupon.print_state, CouponLotTerms.valid_from, CouponLotTerms.valid_until, gone, used,
               func.count().label("n"), func.coalesce(func.sum(CouponRedemption.amount), 0).label("given"))
        .join(CouponLotTerms, CouponLotTerms.id == Coupon.terms_id)
        .outerjoin(CouponRedemption, and_(CouponRedemption.coupon_id == Coupon.id, OPEN))
        .where(Coupon.lot_id.in_(ids))
        .group_by(Coupon.lot_id, Coupon.print_state, CouponLotTerms.valid_from, CouponLotTerms.valid_until, gone, used)
    )).all()
    figures = {x.id: ReportFigures(generated=x.quantity) for x in lots}
    for r in groups:
        f, column = figures[r.lot_id], _COLUMN[coupon_status(r, r, today, r.used)]
        setattr(f, column, getattr(f, column) + r.n)
        f.printed += r.n if r.print_state == PRINTED else 0
        f.discount += money(Decimal(str(r.given)))
    total = ReportFigures()
    for f in figures.values():
        _add(total, f)

    def day(x: CouponLot) -> dt.date:
        return x.created_at.astimezone(business_tz()).date()
    if by == "day":
        days: dict[dt.date, ReportFigures] = {}
        count = Counter(day(x) for x in lots)
        for x in lots:
            _add(days.setdefault(day(x), ReportFigures()), figures[x.id])
        rows = [ReportRow(key=d.isoformat(), day=d, lots=count[d], **f.model_dump())
                for d, f in sorted(days.items(), reverse=True)]
    else:
        offers = dict((await session.execute(select(CouponLotTerms.lot_id, CouponLotTerms.description).where(
            CouponLotTerms.lot_id.in_(ids)).order_by(CouponLotTerms.version))).tuples().all())           # the newest wins
        rows = [ReportRow(key=str(x.id), day=day(x), lots=1, lot_id=x.id, lot_no=x.lot_no, description=offers.get(x.id, ""),
                          **figures[x.id].model_dump()) for x in lots]
    keys = ["day", "lots", "description", *ReportFigures.model_fields]
    rows = sort_items(rows, sort, {"lot_no": lambda r: r.lot_id, **{k: (lambda r, k=k: getattr(r, k)) for k in keys}})
    return CouponReport(items=rows[(page - 1) * page_size:page * page_size], total=len(rows), page=page, page_size=page_size,
                        lots=len(lots), totals=total)
