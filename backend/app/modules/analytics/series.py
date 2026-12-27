"""Business analytics (ERP-DEV-098): grouped queries for what no report gives. Aggregates only,
never bill rows. The bill filter is Reports' own (``details.sale_filters``), called, not copied."""
import datetime as dt
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.money import money
from app.modules.reports.details import sale_filters
from app.modules.sales.models import ACTIVE as SALE_ACTIVE
from app.modules.sales.models import CUSTOMER as SALE_CUSTOMER
from app.modules.sales.models import Sale


async def records_start(session: AsyncSession) -> dt.date | None:
    """D0: the bill date of the first active bill (ANALYTICS_MODULE §3.1); None with no bills."""
    return (await session.execute(select(func.min(Sale.bill_date)).where(
        Sale.is_deleted.is_(False), Sale.status == SALE_ACTIVE))).scalar_one()


async def customer_bills(session: AsyncSession, date_from: dt.date, date_to: dt.date) -> tuple[int, Decimal]:
    """(bills, Σ taxable value) of the active customer bills of the period: Reports → Sales with
    Party = Customer gives the same two figures."""
    n, taxable = (await session.execute(
        select(func.count(Sale.id), func.coalesce(func.sum(Sale.taxable_value), 0))
        .where(*sale_filters(date_from, date_to, {"party_type": SALE_CUSTOMER})))).one()
    return int(n), money(taxable)
