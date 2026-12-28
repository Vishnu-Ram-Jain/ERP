"""Business analytics (ERP-DEV-098): grouped queries for what no report gives. Aggregates only,
never bill rows. The bill filter is Reports' own (``details.sale_filters``), called, not copied."""
import datetime as dt
from decimal import Decimal

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.money import money
from app.modules.customers.models import Customer
from app.modules.inventory.models import Product
from app.modules.inventory.service import STATUS_IN_STOCK, STATUS_REVERSED, STATUS_VOIDED
from app.modules.metal_rates.models import DailyRate
from app.modules.purchases.models import Purchase
from app.modules.purchases.pricing import PIECE
from app.modules.branches import service as branches
from app.modules.branches.models import Branch
from app.modules.reports.details import purchase_filters, sale_filters
from app.modules.sales.models import ACTIVE as SALE_ACTIVE
from app.modules.sales.models import CUSTOMER as SALE_CUSTOMER
from app.modules.sales.models import Sale, SaleItem

_W3 = Decimal("0.001")


async def records_start(session: AsyncSession) -> dt.date | None:
    """D0: the bill date of the first active bill (ANALYTICS_MODULE §3.1); None with no bills."""
    return (await session.execute(select(func.min(Sale.bill_date)).where(
        await branches.shown(session, Sale.branch_id), Sale.is_deleted.is_(False), Sale.status == SALE_ACTIVE))).scalar_one()


async def customer_bills(session: AsyncSession, date_from: dt.date, date_to: dt.date) -> tuple[int, Decimal]:
    """(bills, Σ taxable value) of the active customer bills of the period: Reports → Sales with
    Party = Customer gives the same two figures."""
    n, taxable = (await session.execute(
        select(func.count(Sale.id), func.coalesce(func.sum(Sale.taxable_value), 0))
        .where(*sale_filters(date_from, date_to, {"party_type": SALE_CUSTOMER}, await branches.seen(session))))).one()
    return int(n), money(taxable)


# ------------------------------------------------------------------ Phase 2 (ANALYTICS_MODULE §3.2)
_EARLIEST = dt.date(1900, 1, 1)


def _w3(v) -> Decimal:
    return Decimal(v or 0).quantize(_W3)


def _month(d: dt.date) -> str:
    return d.strftime("%Y-%m")


async def bought_by_month(session: AsyncSession, date_from: dt.date, date_to: dt.date) -> dict[str, Decimal]:
    """P3: Σ gross weight of the posted purchases by month of transaction date (Reports' purchase
    filter, so the months add up to the Purchase Report's gross weight)."""
    out: dict[str, Decimal] = {}
    for d, gw in (await session.execute(
            select(Purchase.transaction_date, func.coalesce(func.sum(Purchase.gross_wt), 0))
            .where(*purchase_filters(date_from, date_to, {}, await branches.seen(session))).group_by(Purchase.transaction_date))).all():
        out[_month(d)] = out.get(_month(d), Decimal(0)) + Decimal(gw or 0)
    return {k: _w3(v) for k, v in out.items()}


async def sold_by_month(session: AsyncSession, date_from: dt.date, date_to: dt.date) -> dict[str, Decimal]:
    """P3: Σ gross weight of the active items of the period's bills, by month of bill date."""
    out: dict[str, Decimal] = {}
    for d, gw in (await session.execute(
            select(Sale.bill_date, func.coalesce(func.sum(SaleItem.gross_wt), 0))
            .join(Sale, SaleItem.sale_id == Sale.id)
            .where(*sale_filters(date_from, date_to, {}, await branches.seen(session)), SaleItem.is_active.is_(True))
            .group_by(Sale.bill_date))).all():
        out[_month(d)] = out.get(_month(d), Decimal(0)) + Decimal(gw or 0)
    return {k: _w3(v) for k, v in out.items()}


async def pieces_sold(session: AsyncSession, date_from: dt.date, date_to: dt.date) -> int:
    """Active items of the period's bills: Reports → Sales ``extra.pieces`` for the same dates."""
    return int((await session.execute(
        select(func.count(SaleItem.id)).join(Sale, SaleItem.sale_id == Sale.id)
        .where(*sale_filters(date_from, date_to, {}, await branches.seen(session)), SaleItem.is_active.is_(True)))).scalar_one())


def _tagged():
    """A tagged piece, as the Summary's "Tagged in period" counts it (receipt or order tagging)."""
    return [Product.is_deleted.is_(False), Product.status.notin_([STATUS_VOIDED, STATUS_REVERSED]),
            or_(Product.purchase_item_id.is_not(None), Product.order_item_id.is_not(None))]


async def pieces_by_day(session: AsyncSession, date_from: dt.date, date_to: dt.date
                        ) -> tuple[dict[dt.date, int], dict[dt.date, int]]:
    """K6: (pieces tagged by inward date, pieces sold by bill date) over the period."""
    tagged = dict((await session.execute(
        select(Product.inward_date, func.count(Product.id))
        .where(*_tagged(), await branches.shown(session, Product.tagged_branch_id), Product.inward_date >= date_from, Product.inward_date <= date_to)
        .group_by(Product.inward_date))).all())
    sold = dict((await session.execute(
        select(Sale.bill_date, func.count(SaleItem.id)).join(Sale, SaleItem.sale_id == Sale.id)
        .where(*sale_filters(date_from, date_to, {}, await branches.seen(session)), SaleItem.is_active.is_(True))
        .group_by(Sale.bill_date))).all())
    return {d: int(n) for d, n in tagged.items()}, {d: int(n) for d, n in sold.items()}


async def _in_stock(session: AsyncSession) -> list:
    return [Product.is_deleted.is_(False), Product.status == STATUS_IN_STOCK, await branches.shown(session, Product.branch_id)]


async def stock_pieces(session: AsyncSession) -> int:
    """In-stock pieces now (the Stock Report's piece count)."""
    return int((await session.execute(select(func.count(Product.id)).where(*await _in_stock(session)))).scalar_one())


async def tagged_by(session: AsyncSession, day: dt.date) -> int:
    """K2 note (owner 2026-12-27): in-stock pieces whose Inward Date is on or before ``day`` (D0). Their
    age counts from the day they were tagged, not from when the shop received them."""
    return int((await session.execute(select(func.count(Product.id)).where(
        *await _in_stock(session), Product.inward_date <= day))).scalar_one())


async def stock_weight_by_purity(session: AsyncSession) -> list[tuple[int | None, int, Decimal]]:
    """K5: (purity id, pieces, Σ net weight) of the in-stock weight-priced pieces (not Piece Rate)."""
    weight_priced = or_(Product.transaction_type.is_(None), Product.transaction_type != PIECE)
    return [(p, int(n), _w3(w)) for p, n, w in (await session.execute(
        select(Product.purity_id, func.count(Product.id), func.coalesce(func.sum(Product.net_wt), 0))
        .where(*await _in_stock(session), weight_priced).group_by(Product.purity_id))).all()]


async def customer_totals(session: AsyncSession, date_from: dt.date, date_to: dt.date
                          ) -> list[tuple[int, str, str, int, Decimal, dt.date]]:
    """C1–C3: per customer of the period's customer bills: (id, name, code, bills, Σ taxable value,
    date of their first active bill in Silvix), largest Σ taxable first."""
    rows = (await session.execute(
        select(Sale.customer_id, func.count(Sale.id), func.coalesce(func.sum(Sale.taxable_value), 0))
        .where(*sale_filters(date_from, date_to, {"party_type": SALE_CUSTOMER}, await branches.seen(session)))
        .group_by(Sale.customer_id))).all()
    if not rows:
        return []
    ids = [r[0] for r in rows]
    everywhere = (await session.execute(select(Branch.id))).scalars().all()     # a customer of another branch is not new to the shop
    first = dict((await session.execute(
        select(Sale.customer_id, func.min(Sale.bill_date))
        .where(*sale_filters(_EARLIEST, date_to, {"party_type": SALE_CUSTOMER}, everywhere), Sale.customer_id.in_(ids))
        .group_by(Sale.customer_id))).all())
    names = {i: (n, c) for i, n, c in (await session.execute(
        select(Customer.id, Customer.name, Customer.code).where(Customer.id.in_(ids)))).all()}
    out = [(cid, names.get(cid, ("", ""))[0], names.get(cid, ("", ""))[1], int(n), money(tx), first[cid])
           for cid, n, tx in rows]
    return sorted(out, key=lambda r: (-r[4], -r[3], r[0]))


async def first_rate_date(session: AsyncSession) -> dt.date | None:
    """K5: the first day any purity has a rate (when "30 days earlier" can first have one)."""
    return (await session.execute(select(func.min(DailyRate.rate_date)).where(
        DailyRate.rate_per_gram.is_not(None)))).scalar_one()
