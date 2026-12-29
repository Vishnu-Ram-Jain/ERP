"""GST months: which month a day belongs to, and the lock every save that issues a tax document takes on it.

A month ends by the date in India, so nobody can forget to close it. The lock order is ... -> branch -> dealer or
customer -> shop metal stock -> month -> number series.
"""
import datetime as dt

from sqlalchemy import select
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.dates import business_today
from app.common.locking import lock_row
from app.core.exceptions import ConflictError
from app.modules.gst.document_models import OPEN, GstPeriod


def month_of(day: dt.date) -> str:
    return f"{day:%Y-%m}"


def ended(period: str, today: dt.date | None = None) -> bool:
    return period < month_of(today or business_today())


def last_day_for_notes(original: dt.date) -> dt.date:
    """The last day a credit note still lowers the tax of a supply made on ``original``: 30 November after its
    financial year (CGST Act s.34(2))."""
    return dt.date(original.year if original.month <= 3 else original.year + 1, 11, 30)


async def insert_missing(session: AsyncSession, model, **values) -> None:
    """Insert a row unless one with the same unique key exists, also when two saves do it at the same time."""
    dialect = postgresql if session.get_bind().dialect.name == "postgresql" else sqlite
    await session.execute(dialect.insert(model).values(**values).on_conflict_do_nothing())


async def lock(session: AsyncSession, period: str) -> GstPeriod:
    """The month's row, locked until the transaction ends (created on first use)."""
    find = select(GstPeriod).where(GstPeriod.period == period).execution_options(populate_existing=True)
    row = (await session.execute(find)).scalar_one_or_none()
    if row is None:
        await insert_missing(session, GstPeriod, period=period)
        row = (await session.execute(find)).scalar_one()
    await lock_row(session, GstPeriod, row.id)
    return (await session.execute(find)).scalar_one()


async def lock_open(session: AsyncSession, period: str) -> GstPeriod:
    """Lock the month a document is issued in; refused once it was reviewed or filed."""
    row = await lock(session, period)
    if row.status != OPEN:
        raise ConflictError(f"The GST month {period} is already {'reviewed' if row.status == 'reviewed' else 'filed'}, so "
                            "no tax document can be issued in it. Nothing was saved.")
    return row
