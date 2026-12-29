"""Business analytics (ERP-DEV-098): the ONLY place analytics reads figures that Reports already
calculate (docs/ANALYTICS_MODULE.md §6.1). Only public Reports functions are called, never their
private helpers, and their values are passed through unchanged: analytics never recalculates a
money figure that a report produces, so the Dashboard tabs and Reports always agree, including
after the GST work changes those reports."""
import datetime as dt
import logging
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.dates import business_today
from app.modules.analytics import series
from app.modules.analytics.cache import TTLCache
from app.modules.metal_rates import service as metal_rates
from app.modules.metal_rates.models import DailyRate
from app.modules.metal_rates.schemas import DailyRateRow
from app.modules.reports import details, outstanding, stock
from app.modules.reports import service as reports
from app.modules.reports.schemas import (
    CustomerOutstanding, DealerOutstandingReport, ProfitLoss, PurchaseReport, SaleBillTotals, SalesReport, StockReport,
)
from app.modules.sales.models import CUSTOMER as SALE_CUSTOMER

log = logging.getLogger(__name__)


async def sales(session: AsyncSession, date_from: dt.date, date_to: dt.date) -> SalesReport:
    """Reports → Sales for the period, by day, with no filter (active bills by bill date)."""
    return await reports.sales_report(session, date_from, date_to, "day", {})


RECEIVABLE_SECONDS = 300
_receivable: TTLCache[CustomerOutstanding] = TTLCache(RECEIVABLE_SECONDS, max_entries=4)


def clear_cache() -> None:
    _receivable.clear()


async def customer_receivable(session: AsyncSession, refresh: bool = False) -> CustomerOutstanding:
    """Reports → Customer Outstanding totals (current position). Only its totals and ageing are used.
    Business Trends and the insights share one result for 5 minutes (process-local, ``cache``); the
    report is called with the same arguments as before, so the figures are the report's, unchanged.
    Refresh calls the report again."""
    return await _receivable.get(business_today(),
                                 lambda: outstanding.customer_outstanding(session, page=1, page_size=1), refresh)


async def purchases(session: AsyncSession, date_from: dt.date, date_to: dt.date) -> PurchaseReport:
    """Reports → Purchase for the period, every dealer (P1, P2). Returns are a separate report."""
    return await reports.purchase_report(session, date_from, date_to, with_returns=False)


async def purchases_and_returns(session: AsyncSession, date_from: dt.date, date_to: dt.date) -> PurchaseReport:
    """Reports → Purchase for the period with its returns section (NA8): returns by return date, as the
    Purchase report gives them to holders of purchase_return:read. Its totals are passed through."""
    return await reports.purchase_report(session, date_from, date_to, with_returns=True)


async def dealer_owed(session: AsyncSession) -> DealerOutstandingReport:
    """Reports → Dealer Outstanding totals (current position, P4). Only its totals are used."""
    return await outstanding.dealer_outstanding(session)


async def stock_now(session: AsyncSession, codes: set[str]) -> StockReport:
    """Reports → Stock, unfiltered (K1, K2). The report itself leaves cost out without sale:view_cost."""
    return await stock.stock_report(session, codes, {}, page=1, page_size=1)


async def rates_on(session: AsyncSession, day: dt.date) -> list[DailyRateRow]:
    """Silver Rate: every active purity's rate on a day (None where none was set)."""
    return await metal_rates.get_daily_rates(session, day)


async def profit(session: AsyncSession, date_from: dt.date, date_to: dt.date) -> ProfitLoss:
    """Reports → Profit & Loss for the period (G1–G7). Its figures are passed through, never recalculated."""
    return await reports.profit_loss(session, date_from, date_to)


async def rate_history(session: AsyncSession, purity_id: int, date_from: dt.date, date_to: dt.date
                       ) -> list[DailyRate]:
    """Silver Rate history of one purity (newest first), as the Silver Rate screen lists it."""
    return await metal_rates.get_history(session, purity_id, date_from, date_to)


# ------------------------------------------------------------------ report totals and checked breakdowns
# A figure a report gives is read from it. A breakdown no report gives (by month, by day) comes from
# ``series`` and is shown only when it adds up exactly to the report's own total for the same dates:
# otherwise it is withheld (fail-closed) and a warning is logged (ANALYTICS_MODULE §6.3).
NOT_RECONCILED = "not_reconciled"     # the error reason the Forecast tab recognises


def _adds_up(name: str, breakdown_total, report_total) -> bool:
    if breakdown_total == report_total:
        return True
    log.warning("analytics: %s adds up to %s, but the report gives %s; it is not shown",
                name, breakdown_total, report_total)
    return False


async def sale_totals(session: AsyncSession, date_from: dt.date, date_to: dt.date,
                      filters: dict | None = None) -> SaleBillTotals:
    """Reports → Sales → Bills: the totals row of the bills matching ``filters`` (only the totals are used)."""
    return (await details.sale_bills(session, date_from, date_to, filters or {}, cost=False, page_size=1)).totals


async def customer_bills(session: AsyncSession, date_from: dt.date, date_to: dt.date) -> tuple[int, Decimal]:
    """S5 (average bill): (bills, net sales) of the active customer bills: Sales → Bills with Party = Customer."""
    t = await sale_totals(session, date_from, date_to, {"party_type": SALE_CUSTOMER})
    return t.bills, t.taxable


async def pieces_sold(session: AsyncSession, date_from: dt.date, date_to: dt.date) -> int:
    """K3 (sell-through): the active items of the period's bills, Sales → Bills ``items``."""
    return (await sale_totals(session, date_from, date_to)).items


async def bought_by_month(session: AsyncSession, date_from: dt.date, date_to: dt.date,
                          report_gross_wt: Decimal) -> dict[str, Decimal] | None:
    """P3: gross weight bought by month, or None when the months do not add up to ``report_gross_wt``:
    the Purchase Report's ``totals.gross_wt`` for the same dates (Trends already holds it for P1)."""
    months = await series.bought_by_month(session, date_from, date_to)
    return months if _adds_up("bought weight by month", sum(months.values(), Decimal(0)), report_gross_wt) else None


async def sold_by_month(session: AsyncSession, date_from: dt.date, date_to: dt.date) -> dict[str, Decimal] | None:
    """P3: gross weight sold by month, or None when the months do not add up to Sales → Bills ``gross_wt``."""
    months = await series.sold_by_month(session, date_from, date_to)
    total = (await sale_totals(session, date_from, date_to)).gross_wt
    return months if _adds_up("sold weight by month", sum(months.values(), Decimal(0)), total) else None


async def daily_sales(session: AsyncSession, date_from: dt.date, date_to: dt.date
                      ) -> dict[dt.date, tuple[int, Decimal]] | None:
    """(bills, net sales) by bill date, or None when the days do not add up to Sales → Bills ``bills`` and
    ``taxable`` for the same dates (one call: that report has no period limit)."""
    days = await series.daily_sales(session, date_from, date_to)
    t = await sale_totals(session, date_from, date_to)
    mine = (sum(n for n, _ in days.values()), sum((v for _, v in days.values()), Decimal(0)))
    return days if _adds_up("daily sales", mine, (t.bills, t.taxable)) else None
