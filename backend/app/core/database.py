"""Async SQLAlchemy engine, session factory and declarative Base."""
import re
from collections.abc import AsyncGenerator

from sqlalchemy import MetaData, event
from sqlalchemy.ext.asyncio import (
    AsyncAttrs,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase

from app.core.config import settings

# Consistent constraint names so migrations can always drop/alter them
# (SQLite in particular cannot drop unnamed constraints).
NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}

engine = create_async_engine(settings.database_url, echo=False, future=True)

# SQLite does not enforce foreign keys unless explicitly enabled per connection.
if settings.is_sqlite:

    @event.listens_for(engine.sync_engine, "connect")
    def _enable_sqlite_fk(dbapi_connection, _record):  # pragma: no cover - infra
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()


# PostgreSQL takes at most 32,767 values with one statement. A report over some years names more records than that.
MOST_VALUES = 32_000
_VALUE = re.compile(r"\$(\d+)((?:::\w+)?)")


def with_numbers_inside(statement: str, values: tuple) -> tuple[str, tuple]:
    """The same statement with its whole numbers written into the text; texts, dates and amounts stay values."""
    kept: dict[int, int] = {}

    def place(m: re.Match) -> str:
        n = int(m[1])
        if type(values[n - 1]) is int:
            return f"({values[n - 1]}){m[2]}" if values[n - 1] < 0 else f"{values[n - 1]}{m[2]}"
        return f"${kept.setdefault(n, len(kept) + 1)}{m[2]}"
    statement = _VALUE.sub(place, statement)
    return statement, tuple(values[n - 1] for n in kept)


if engine.dialect.name == "postgresql":

    @event.listens_for(engine.sync_engine, "before_cursor_execute", retval=True)
    def _long_lists(_conn, _cursor, statement, parameters, _context, executemany):
        if not executemany and len(parameters) > MOST_VALUES:
            return with_numbers_inside(statement, tuple(parameters))
        return statement, parameters


AsyncSessionLocal = async_sessionmaker(
    engine, expire_on_commit=False, class_=AsyncSession
)


class Base(AsyncAttrs, DeclarativeBase):
    """Declarative base shared by every model."""

    metadata = MetaData(naming_convention=NAMING_CONVENTION)


async def get_session() -> AsyncGenerator[AsyncSession, None]:
    async with AsyncSessionLocal() as session:
        yield session
