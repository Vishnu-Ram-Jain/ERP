"""Dashboard summary (Phase 3, item 12): one read-only aggregate. Nothing here writes, and
nothing is estimated except where the screen says "Estimate" (the rate trend line, which the
frontend draws from these points). Figures for which there is no data are returned as null
or counted separately, never filled in."""
import datetime as dt
from decimal import Decimal

from sqlalchemy import and_, case, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.dates import business_today
from app.common.money import money
from app.core.exceptions import ValidationError
from app.modules.dealer_transactions.guards import active_join as dt_active_join
from app.modules.dealer_transactions.models import SALE as DT_SALE
from app.modules.dealer_transactions.models import ACTIVE as DT_ACTIVE
from app.modules.dealer_transactions.models import MONEY as DT_MONEY
from app.modules.dealer_transactions.models import PAY as DT_PAY
from app.modules.dealer_transactions.models import RECEIVE as DT_RECEIVE
from app.modules.dealer_transactions.models import DealerTransaction
from app.modules.dealer_transactions.models import DealerTransactionExchange
from app.modules.dealer_transactions.models import DealerTransactionAllocation as DTA
from app.modules.dashboard.schemas import (
    DashboardSummary, ExchangeSummary, MarkupSummary, ModeRow, PaymentsByMode, ProductRow, PurchaseDay,
    ProcessRow, PurchaseGroup, PurchaseSummary, RatePoint, RateTrend, SalesSummary, ShopMetalSummary, StockSummary
)
from app.modules.branches import service as branches
from app.modules.metal_stock import service as metal_stock
from app.modules.metal_stock.models import ADJUSTMENT as ADJUSTMENT_SOURCE
from app.modules.metal_stock.models import DEALER_TRANSACTION as DT_SOURCE
from app.modules.metal_stock.models import MELTING as MELTING_SOURCE
from app.modules.metal_stock.models import OPENING as OPENING_SOURCE
from app.modules.metal_stock.models import TRANSFER_IN, TRANSFER_OUT
from app.modules.metal_stock.models import ShopMetalMovement
from app.modules.old_silver import service as old_silver
from app.modules.inventory.models import Product
from app.modules.inventory.service import STATUS_IN_STOCK, STATUS_REVERSED, STATUS_VOIDED, can_view_cost
from app.modules.metal_rates import service as rates
from app.modules.metal_rates.models import DailyRate
from app.modules.orders.models import K_ADVANCE, ProductOrderEvent, ProductOrderPayment
from app.modules.purchases.models import STATUS_POSTED, Purchase
from app.modules.purchases.pricing import CASH_AND_CARRY
from app.modules.purchases.pricing import PAYMENT_MODES as DT_PAYMENT_MODES
from app.modules.sales.models import (
    ACTIVE as SALE_ACTIVE, EXCESS_CASH, EXCESS_CREDIT, K_PAYMENT, K_REFUND, OS_IN_TRANSIT, OS_LOST, OS_PROCESSED, OS_PROCESSING, OS_RECEIVED,
    OS_RESTOCKED, OldSilverItem, Sale,
    SaleEvent, SaleItem, SalePayment,
)
from app.modules.sales.service import CUSTOMER_BALANCE, MONEY_MODES

MAX_PERIOD_DAYS = 366
TREND_DAYS = 30
_ZERO = Decimal("0")
_WT_Q = Decimal("0.001")


def _wt(v) -> Decimal:
    return Decimal(v or 0).quantize(_WT_Q)


def _has(codes: set[str], *wanted: str) -> bool:
    return "*" in codes or any(c in codes for c in wanted)


def check_period(date_from: dt.date, date_to: dt.date, today: dt.date) -> None:
    if date_from > date_to:
        raise ValidationError("From date must be on or before To date.", details={"field": "date_from"})
    if date_to > today:
        raise ValidationError("To date cannot be after today.", details={"field": "date_to"})
    if (date_to - date_from).days + 1 > MAX_PERIOD_DAYS:
        raise ValidationError(f"Choose a period of at most {MAX_PERIOD_DAYS} days.", details={"field": "date_from"})


async def _purchases(session: AsyncSession, date_from: dt.date, date_to: dt.date) -> PurchaseSummary:
    v2 = Purchase.calc_version == 2
    where = and_(Purchase.is_deleted.is_(False), await branches.shown(session, Purchase.branch_id), Purchase.status == STATUS_POSTED,
                 Purchase.transaction_date >= date_from, Purchase.transaction_date <= date_to)
    gross_value = func.coalesce(func.sum(case((v2, Purchase.gross_value), else_=0)), 0)
    net_payable = func.coalesce(func.sum(Purchase.pay_amount), 0)
    rows = (await session.execute(
        select(Purchase.business_model, func.count(Purchase.id), gross_value, net_payable,
               func.coalesce(func.sum(Purchase.gross_wt), 0), func.coalesce(func.sum(Purchase.pure_wt), 0),
               func.coalesce(func.sum(case((Purchase.calc_version.is_(None), 1), else_=0)), 0))
        .where(where).group_by(Purchase.business_model)
    )).all()
    groups = {m: PurchaseGroup(business_model=m, count=0, gross_value=_ZERO, net_payable=_ZERO,
                               gross_wt=_wt(0), pure_wt=_wt(0), earlier_calculation=0)
              for m in (CASH_AND_CARRY, "Credit")}
    for m, n, gv, np, gw, pw, old in rows:
        groups[m] = PurchaseGroup(business_model=m, count=n, gross_value=money(gv), net_payable=money(np),
                                  gross_wt=_wt(gw), pure_wt=_wt(pw), earlier_calculation=int(old))
    parts = list(groups.values())
    totals = PurchaseGroup(
        business_model="All", count=sum(g.count for g in parts),
        gross_value=money(sum((g.gross_value for g in parts), _ZERO)),
        net_payable=money(sum((g.net_payable for g in parts), _ZERO)),
        gross_wt=_wt(sum((g.gross_wt for g in parts), _ZERO)), pure_wt=_wt(sum((g.pure_wt for g in parts), _ZERO)),
        earlier_calculation=sum(g.earlier_calculation for g in parts),
    )
    daily = (await session.execute(
        select(Purchase.transaction_date, func.count(Purchase.id), gross_value, net_payable)
        .where(where).group_by(Purchase.transaction_date).order_by(Purchase.transaction_date)
    )).all()
    return PurchaseSummary(
        totals=totals, by_business_model=parts,
        daily=[PurchaseDay(date=d, count=n, gross_value=money(gv), net_payable=money(np)) for d, n, gv, np in daily],
    )


async def _stock(session: AsyncSession, date_from: dt.date, date_to: dt.date, today: dt.date
                 ) -> tuple[StockSummary, MarkupSummary]:
    here = await branches.shown(session, Product.branch_id)
    in_stock = and_(here, Product.is_deleted.is_(False), Product.status == STATUS_IN_STOCK)
    n, gw, pw = (await session.execute(
        select(func.count(Product.id), func.coalesce(func.sum(Product.gross_wt), 0),
               func.coalesce(func.sum(Product.pure_wt), 0)).where(in_stock)
    )).one()
    tagged = (await session.execute(
        select(func.count(Product.id)).where(
            await branches.shown(session, Product.tagged_branch_id),
            Product.is_deleted.is_(False), Product.status.notin_([STATUS_VOIDED, STATUS_REVERSED]),
            or_(Product.purchase_item_id.is_not(None), Product.order_item_id.is_not(None)),
            Product.inward_date >= date_from, Product.inward_date <= date_to)
    )).scalar_one()

    # Indicative metal value: each purity's net weight at TODAY's rate of that purity (the
    # rates the Silver Rate screen shows), so purity is respected. No earlier day's rate is used.
    today_rates = {r.purity_id: r.rate_per_gram for r in (await session.execute(
        select(DailyRate).where(DailyRate.rate_date == today))).scalars() if r.rate_per_gram is not None}
    value, valued, unrated, no_purity = _ZERO, 0, 0, 0
    for purity_id, count, net in (await session.execute(
        select(Product.purity_id, func.count(Product.id), func.coalesce(func.sum(Product.net_wt), 0))
        .where(in_stock).group_by(Product.purity_id)
    )).all():
        if purity_id is None:
            no_purity += count
        elif purity_id in today_rates:
            value += money(_wt(net) * today_rates[purity_id])
            valued += count
        else:
            unrated += count
    stock = StockSummary(
        pieces=n, gross_wt=_wt(gw), pure_wt=_wt(pw), tagged_in_period=tagged, rate_date=today,
        metal_value=money(value) if valued else None, valued_pieces=valued, unrated_pieces=unrated,
        no_purity_pieces=no_purity,
    )

    # Comparable amounts only: net Sale MC and net Purchase MC of the same piece. A Sale MC of
    # /gm or /pcs has an amount now; a "%" Sale MC (Sale MC Type, owner 2026-12-12) is a share
    # of the metal value at sale and has none before it, so those pieces are left out and
    # counted separately. Pieces bought at a
    # Piece Rate (transaction_type "piece") have no making charges and are not in scope.
    weight_piece = or_(Product.transaction_type.is_(None), Product.transaction_type != "piece")
    has_sale = and_(Product.sale_mc > 0, Product.sale_mc_type.in_(["/gm", "/pcs"]))
    percent = and_(Product.sale_mc > 0, Product.sale_mc_type == "%")
    markup, with_sale, pct, total = (await session.execute(
        select(func.coalesce(func.sum(case((has_sale, Product.net_sale_mc - Product.net_mc), else_=0)), 0),
               func.coalesce(func.sum(case((has_sale, 1), else_=0)), 0),
               func.coalesce(func.sum(case((percent, 1), else_=0)), 0),
               func.count()).where(in_stock, weight_piece)
    )).one()
    return stock, MarkupSummary(expected_markup=money(markup), pieces_with_sale_mc=int(with_sale),
                                pieces_without_sale_mc=int(total) - int(with_sale) - int(pct),
                                pieces_percent_mc=int(pct))


# Repair bills (owner 2026-12-22) have no items: their Amount Charged is one non-inventory revenue group, so
# category breakdowns still add up to the bills' revenue (also used by the reports).
REPAIR_GROUP = "Repair Services"


def _products(rows) -> list[ProductRow]:
    return [ProductRow(category=c or "", pieces=int(n), net_wt=_wt(w), value=money(v)) for c, n, w, v in rows]


async def _sales(session: AsyncSession, date_from: dt.date, date_to: dt.date) -> SalesSummary:
    """Grouped queries only (no per-bill query). A bill counts at its own branch, money at the branch that took or paid it."""
    bills = and_(Sale.is_deleted.is_(False), await branches.shown(session, Sale.branch_id), Sale.status == SALE_ACTIVE,
                 Sale.bill_date >= date_from, Sale.bill_date <= date_to)
    n, total, applied, net, credit, due = (await session.execute(select(
        func.count(Sale.id), func.coalesce(func.sum(Sale.bill_total), 0),
        func.coalesce(func.sum(Sale.bill_total - Sale.net_payable), 0), func.coalesce(func.sum(Sale.net_payable), 0),
        func.coalesce(func.sum(Sale.credit_used), 0), func.coalesce(func.sum(Sale.amount_due), 0)).where(bills))).one()
    active_items = and_(bills, SaleItem.is_active.is_(True))
    items, pending = (await session.execute(
        select(func.count(SaleItem.id), func.coalesce(func.sum(case((SaleItem.delivered.is_(False), 1), else_=0)), 0))
        .join(Sale, SaleItem.sale_id == Sale.id).where(active_items))).one()
    by_product = (await session.execute(
        select(SaleItem.category_name, func.count(SaleItem.id), func.coalesce(func.sum(SaleItem.net_wt), 0),
               func.coalesce(func.sum(SaleItem.line_value), 0))
        .join(Sale, SaleItem.sale_id == Sale.id).where(active_items)
        .group_by(SaleItem.category_name).order_by(SaleItem.category_name))).all()
    # Repair bills: no items; one non-inventory "Repair Services" row (owner 2026-12-22).
    rn, rv = (await session.execute(select(func.count(Sale.id), func.coalesce(func.sum(Sale.repair_charge), 0))
                                    .where(bills, Sale.repair_charge.is_not(None)))).one()
    if rn:
        by_product = [*by_product, (REPAIR_GROUP, 0, 0, rv)]
    # Money by event date, on any bill (a refund on a later-cancelled bill is counted when it
    # happens; money kept as credit stays received).
    received, refunded = (await session.execute(select(
        func.coalesce(func.sum(case((SalePayment.kind == K_PAYMENT, SalePayment.amount), else_=0)), 0),
        func.coalesce(func.sum(case((SalePayment.kind == K_REFUND, SalePayment.amount), else_=0)), 0))
        .join(SaleEvent, SalePayment.event_id == SaleEvent.id).join(Sale, SalePayment.sale_id == Sale.id)
        .where(Sale.is_deleted.is_(False), await branches.shown(session, SalePayment.branch_id), SalePayment.mode != CUSTOMER_BALANCE,
               SaleEvent.event_date >= date_from, SaleEvent.event_date <= date_to))).one()
    dealer_txn = await _dealer_sale_money(session, date_from, date_to)
    order_money = await _order_money(session, date_from, date_to)
    advances = money(sum((g for g, _p in order_money.values()), _ZERO))
    received = money(received) + dealer_txn + advances
    refunded = money(refunded) + money(sum((p for _g, p in order_money.values()), _ZERO))
    return SalesSummary(
        bills=int(n), items=int(items), bill_total=money(total), exchange_applied=money(applied),
        net_payable=money(net), credit_used=money(credit), outstanding=money(due), pending_delivery=int(pending),
        received=money(received), refunded=money(refunded), net_received=money(received - money(refunded)),
        dealer_txn_received=dealer_txn, order_advances=advances, by_product=_products(by_product))


async def _order_money(session: AsyncSession, date_from: dt.date, date_to: dt.date) -> dict[str, tuple[Decimal, Decimal]]:
    """{mode: (advances received, advances refunded)} on Product Orders, by the date the money moved.
    Counted here once; the delivery bill's payments never include the advance."""
    P = ProductOrderPayment
    rows = (await session.execute(
        select(P.mode, func.coalesce(func.sum(case((P.kind == K_ADVANCE, P.amount), else_=0)), 0),
               func.coalesce(func.sum(case((P.kind == K_ADVANCE, 0), else_=P.amount)), 0))
        .join(ProductOrderEvent, P.event_id == ProductOrderEvent.id)
        .where(await branches.shown(session, P.branch_id), ProductOrderEvent.event_date >= date_from, ProductOrderEvent.event_date <= date_to)
        .group_by(P.mode))).all()
    return {m: (money(g), money(p)) for m, g, p in rows}


async def _dealer_sale_money(session: AsyncSession, date_from: dt.date, date_to: dt.date) -> Decimal:
    """Money received through Dealer Transactions for dealer sale bills (Stage 5), by the
    transaction date: the "value settled with money" of each ACTIVE allocation (current
    version) against a sale bill. A bill owes no metal, so nothing of a sale allocation is
    metal bought with money; the value settled with metal is metal, not money. Every
    transaction's money rows equal the sum of its allocations' money parts (Dealer
    Transaction rule), so what is attributed to bills never exceeds the money received and
    each rupee is counted once. A cancelled transaction counts nothing; an edited one counts
    its current version on its current date."""
    v = (await session.execute(
        select(func.coalesce(func.sum(DTA.value_by_money), 0))
        .join(DealerTransaction, dt_active_join())
        .where(DTA.target == DT_SALE, await branches.shown(session, DealerTransaction.branch_id), DealerTransaction.txn_date >= date_from,
               DealerTransaction.txn_date <= date_to))).scalar_one()
    return money(v)


def _mode_rows(sums: dict[str, tuple], modes: tuple[str, ...]) -> tuple[list[ModeRow], ModeRow]:
    """One row per mode (the usual modes always, any other mode found after them) and a total."""
    rows = []
    for mode in [*modes, *sorted(set(sums) - set(modes))]:
        got, paid = (money(v) for v in sums.get(mode, (0, 0)))
        rows.append(ModeRow(mode=mode, received=got, paid=paid, net=money(got - paid)))
    got = money(sum((r.received for r in rows), _ZERO))
    paid = money(sum((r.paid for r in rows), _ZERO))
    return rows, ModeRow(mode="Total", received=got, paid=paid, net=money(got - paid))


async def _payments_by_mode(session: AsyncSession, date_from: dt.date, date_to: dt.date,
                            can_sales: bool, can_dealer: bool) -> PaymentsByMode | None:
    """Grouped queries only; see ``PaymentsByMode``."""
    out = PaymentsByMode()
    if can_sales:
        rows = (await session.execute(
            select(SalePayment.mode,
                   func.coalesce(func.sum(case((SalePayment.kind == K_PAYMENT, SalePayment.amount), else_=0)), 0),
                   func.coalesce(func.sum(case((SalePayment.kind == K_REFUND, SalePayment.amount), else_=0)), 0))
            .join(SaleEvent, SalePayment.event_id == SaleEvent.id).join(Sale, SalePayment.sale_id == Sale.id)
            .where(Sale.is_deleted.is_(False), await branches.shown(session, SalePayment.branch_id), SalePayment.mode != CUSTOMER_BALANCE,
                   SalePayment.kind.in_((K_PAYMENT, K_REFUND)),
                   SaleEvent.event_date >= date_from, SaleEvent.event_date <= date_to)
            .group_by(SalePayment.mode))).all()
        sums = {m: (money(g), money(p)) for m, g, p in rows}
        for m, (g, p) in (await _order_money(session, date_from, date_to)).items():
            have = sums.get(m, (_ZERO, _ZERO))
            sums[m] = (have[0] + g, have[1] + p)
        out.sales, out.sales_total = _mode_rows(sums, MONEY_MODES)
    if can_dealer:
        X = DealerTransactionExchange
        rows = (await session.execute(
            select(X.mode,
                   func.coalesce(func.sum(case((DealerTransaction.direction == DT_RECEIVE, X.amount), else_=0)), 0),
                   func.coalesce(func.sum(case((DealerTransaction.direction == DT_PAY, X.amount), else_=0)), 0))
            .join(DealerTransaction, and_(X.transaction_id == DealerTransaction.id,
                                          X.version == DealerTransaction.version))
            .where(X.kind == DT_MONEY, await branches.shown(session, DealerTransaction.branch_id), DealerTransaction.status == DT_ACTIVE,
                   DealerTransaction.is_deleted.is_(False),
                   DealerTransaction.txn_date >= date_from, DealerTransaction.txn_date <= date_to)
            .group_by(X.mode))).all()
        out.dealer_transactions, out.dealer_transactions_total = _mode_rows(
            {m: (g, p) for m, g, p in rows}, DT_PAYMENT_MODES)
    return out if (can_sales or can_dealer) else None


async def _exchange(session: AsyncSession, date_from: dt.date, date_to: dt.date) -> ExchangeSummary:
    bills = and_(Sale.is_deleted.is_(False), await branches.shown(session, Sale.branch_id), Sale.status == SALE_ACTIVE,
                 Sale.bill_date >= date_from, Sale.bill_date <= date_to)
    # ERP-DEV-087: old silver stays old silver taken in while it is processed (melted / retagged).
    rows = and_(bills, OldSilverItem.own_product.is_(False),
                OldSilverItem.status.in_((OS_RECEIVED, OS_PROCESSING, OS_PROCESSED, OS_IN_TRANSIT, OS_LOST)))
    nb, ne, gw, lw, nw, pw, value = (await session.execute(select(
        func.count(func.distinct(OldSilverItem.sale_id)), func.count(OldSilverItem.id),
        func.coalesce(func.sum(OldSilverItem.gross_wt), 0), func.coalesce(func.sum(OldSilverItem.less_wt), 0),
        func.coalesce(func.sum(OldSilverItem.net_wt), 0), func.coalesce(func.sum(OldSilverItem.pure_wt), 0),
        func.coalesce(func.sum(OldSilverItem.value), 0))
        .join(Sale, OldSilverItem.sale_id == Sale.id).where(rows))).one()
    own_n, own_value = (await session.execute(select(
        func.count(OldSilverItem.id), func.coalesce(func.sum(OldSilverItem.value), 0))
        .join(Sale, OldSilverItem.sale_id == Sale.id)
        .where(and_(bills, OldSilverItem.status == OS_RESTOCKED)))).one()
    with_exchange = and_(bills, Sale.exchange_value > 0)
    applied, credited, paid_out = (await session.execute(select(
        func.coalesce(func.sum(Sale.bill_total - Sale.net_payable), 0),
        func.coalesce(func.sum(case((Sale.excess_settlement == EXCESS_CREDIT, Sale.exchange_excess), else_=0)), 0),
        func.coalesce(func.sum(case((Sale.excess_settlement == EXCESS_CASH, Sale.exchange_excess), else_=0)), 0))
        .where(with_exchange))).one()
    by_product = (await session.execute(
        select(OldSilverItem.category_name, func.count(OldSilverItem.id),
               func.coalesce(func.sum(OldSilverItem.net_wt), 0), func.coalesce(func.sum(OldSilverItem.value), 0))
        .join(Sale, OldSilverItem.sale_id == Sale.id).where(rows)
        .group_by(OldSilverItem.category_name).order_by(OldSilverItem.category_name))).all()
    return ExchangeSummary(
        bills=int(nb), entries=int(ne), gross_wt=_wt(gw), less_wt=_wt(lw), net_wt=_wt(nw), pure_wt=_wt(pw),
        value=money(value), applied=money(applied), excess_credited=money(credited),
        excess_paid_out=money(paid_out), by_product=_products(by_product),
        own_product_entries=int(own_n), own_product_value=money(own_value),
        process=[ProcessRow(status=k, entries=n, gross_wt=_wt(g), pure_wt=_wt(p))
                 for k, (n, g, p, _v) in (await old_silver.process_summary(session, date_from, date_to)).items()])


async def _shop_metal(session: AsyncSession, date_from: dt.date, date_to: dt.date) -> ShopMetalSummary:
    M = ShopMetalMovement
    here = await branches.shown(session, M.branch_id)
    src = {k: _wt(v) for k, v in (await session.execute(
        select(M.source_type, func.coalesce(func.sum(M.pure_wt), 0))
        .where(here, M.movement_date >= date_from, M.movement_date <= date_to, M.source_type != DT_SOURCE)
        .group_by(M.source_type))).all()}
    received, paid = (await session.execute(select(
        func.coalesce(func.sum(case((M.pure_wt > 0, M.pure_wt), else_=0)), 0),
        func.coalesce(func.sum(case((M.pure_wt < 0, -M.pure_wt), else_=0)), 0))
        .where(here, M.movement_date >= date_from, M.movement_date <= date_to, M.source_type == DT_SOURCE))).one()
    balance = await metal_stock.balance(session)
    zero = _wt(0)
    return ShopMetalSummary(balance=_wt(balance), melting_in=src.get(MELTING_SOURCE, zero),
                            dealer_received=_wt(received), dealer_paid=_wt(paid),
                            transfers=_wt(src.get(TRANSFER_IN, zero) + src.get(TRANSFER_OUT, zero)),
                            adjustments=_wt(src.get(OPENING_SOURCE, zero) + src.get(ADJUSTMENT_SOURCE, zero)))


async def _rate_trend(session: AsyncSession, today: dt.date) -> RateTrend | None:
    base = next((p for p in await rates._active_purities(session) if rates.is_base_purity(p.value)), None)
    if base is None:
        return None
    on_base = and_(DailyRate.purity_id == base.id, DailyRate.rate_per_gram.is_not(None), DailyRate.rate_date <= today)
    points = (await session.execute(
        select(DailyRate.rate_date, DailyRate.rate_per_gram)
        .where(on_base, DailyRate.rate_date > today - dt.timedelta(days=TREND_DAYS))
        .order_by(DailyRate.rate_date)
    )).all()
    last_two = (await session.execute(
        select(DailyRate.rate_date, DailyRate.rate_per_gram).where(on_base)
        .order_by(DailyRate.rate_date.desc()).limit(2)
    )).all()
    latest = last_two[0] if last_two else None
    previous = last_two[1] if len(last_two) > 1 else None
    return RateTrend(
        purity_label=base.label, points=[RatePoint(date=d, rate=r) for d, r in points],
        latest_date=latest[0] if latest else None, latest_rate=latest[1] if latest else None,
        previous_date=previous[0] if previous else None, previous_rate=previous[1] if previous else None,
        today_set=bool(latest and latest[0] == today),
    )


async def get_summary(session: AsyncSession, codes: set[str], date_from: dt.date, date_to: dt.date
                      ) -> DashboardSummary:
    today = business_today()
    check_period(date_from, date_to, today)
    can_rates = _has(codes, "metal_rate:read", "metal_rate:manage")
    can_stock = _has(codes, "inventory:read")
    can_sales = _has(codes, "sale:read")
    stock = markup = None
    if can_stock:
        stock, markup = await _stock(session, date_from, date_to, today)
        # ERP-DEV-082: the expected markup compares Sale MC with Purchase MC (cost), so it is
        # sent only to holders of sale:view_cost, like Purchase Value and the sales markup.
        if not can_view_cost(codes):
            markup = None
    return DashboardSummary(
        date_from=date_from, date_to=date_to, today=today,
        rates_today=await rates.get_daily_rates(session, today) if can_rates else None,
        purchases=await _purchases(session, date_from, date_to) if _has(codes, "purchase:read") else None,
        stock=stock, markup=markup,
        rate_trend=await _rate_trend(session, today) if can_rates else None,
        sales=await _sales(session, date_from, date_to) if can_sales else None,
        exchange=await _exchange(session, date_from, date_to) if can_sales else None,
        payments_by_mode=await _payments_by_mode(session, date_from, date_to, can_sales,
                                                 _has(codes, "dealer_transaction:read")),
        shop_metal=await _shop_metal(session, date_from, date_to)
        if _has(codes, "shop_metal:read", "shop_metal:adjust") else None,
    )
