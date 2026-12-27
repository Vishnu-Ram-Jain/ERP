"""Business analytics (ERP-DEV-098): the ONLY place analytics reads figures that Reports already
calculate (docs/ANALYTICS_MODULE.md §6.1). Only public Reports functions are called, never their
private helpers, and their values are passed through unchanged: analytics never recalculates a
money figure that a report produces, so the Dashboard tabs and Reports always agree, including
after the GST work changes those reports."""
import datetime as dt

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.reports import outstanding
from app.modules.reports import service as reports
from app.modules.reports.schemas import CustomerOutstanding, SalesReport


async def sales(session: AsyncSession, date_from: dt.date, date_to: dt.date) -> SalesReport:
    """Reports → Sales for the period, by day, with no filter (active bills by bill date)."""
    return await reports.sales_report(session, date_from, date_to, "day", {})


async def customer_receivable(session: AsyncSession) -> CustomerOutstanding:
    """Reports → Customer Outstanding totals (current position). Only its totals are used."""
    return await outstanding.customer_outstanding(session, page=1, page_size=1)
