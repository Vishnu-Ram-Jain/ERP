"""Business analytics (ERP-DEV-098): the ONLY place analytics reads figures that Reports already
calculate (docs/ANALYTICS_MODULE.md §6.1). Only public Reports functions are called, never their
private helpers, and their values are passed through unchanged: analytics never recalculates a
money figure that a report produces, so the Dashboard tabs and Reports always agree, including
after the GST work changes those reports."""
import datetime as dt

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.metal_rates import service as metal_rates
from app.modules.metal_rates.models import DailyRate
from app.modules.metal_rates.schemas import DailyRateRow
from app.modules.reports import outstanding, stock
from app.modules.reports import service as reports
from app.modules.reports.schemas import (
    CustomerOutstanding, DealerOutstandingReport, ProfitLoss, PurchaseReport, SalesReport, StockReport,
)


async def sales(session: AsyncSession, date_from: dt.date, date_to: dt.date) -> SalesReport:
    """Reports → Sales for the period, by day, with no filter (active bills by bill date)."""
    return await reports.sales_report(session, date_from, date_to, "day", {})


async def customer_receivable(session: AsyncSession) -> CustomerOutstanding:
    """Reports → Customer Outstanding totals (current position). Only its totals are used."""
    return await outstanding.customer_outstanding(session, page=1, page_size=1)


async def purchases(session: AsyncSession, date_from: dt.date, date_to: dt.date) -> PurchaseReport:
    """Reports → Purchase for the period, every dealer (P1, P2). Returns are a separate report."""
    return await reports.purchase_report(session, date_from, date_to, with_returns=False)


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
