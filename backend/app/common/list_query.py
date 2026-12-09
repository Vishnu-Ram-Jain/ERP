"""Reusable list-query engine.

Turns standard list parameters (search, per-column filters, sort, pagination) into
SQLAlchemy clauses. Every list page in the ERP (Employees, Customers, Dealers, …)
uses this so behaviour and query shape stay consistent.

Usage:
    columns = {"name": Employee.name, "mobile": Employee.contact_number, ...}
    stmt = apply_list_query(base_stmt, columns, params,
                            search_fields=["name", "mobile", "code"])
    rows, total = await paginate(session, stmt, params.page, params.page_size)

Page sizes go up to ``MAX_PAGE_SIZE`` (2000, ERP-DEV-015). Every sort ends with the
``tiebreak`` column (the primary key) when one is given, so consecutive pages of the same
query never repeat or skip a row (needed by "Download All", which reads every page). The
user's text is matched literally: ``%`` and ``_`` are not wildcards.
"""
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, Field
from sqlalchemy import asc, desc, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql import Select


MAX_PAGE_SIZE = 2000
# Page sizes offered by the list screens (ERP-DEV-015); 50 is the default.
PAGE_SIZES = (50, 200, 500, 1000, 2000)


def contains(value: str) -> str:
    """An ILIKE pattern matching ``value`` anywhere, with LIKE wildcards escaped (use with
    ``escape="\\"``)."""
    v = value.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{v}%"


def ilike(column, value: str):
    """Case-insensitive "contains" match of the literal ``value``."""
    return column.ilike(contains(value), escape="\\")


class ListParams(BaseModel):
    """Query parameters shared by all list endpoints."""

    search: str | None = None
    sort_by: str | None = None
    sort_dir: str = Field(default="asc", pattern="^(asc|desc)$")
    page: int = Field(default=1, ge=1)
    page_size: int = Field(default=20, ge=1, le=MAX_PAGE_SIZE)


@dataclass
class PageResult:
    items: list[Any]
    total: int
    page: int
    page_size: int


ColumnMap = dict[str, Any]


def apply_list_query(
    stmt: Select,
    columns: ColumnMap,
    params: ListParams,
    *,
    search_fields: list[str] | None = None,
    filters: dict[str, str] | None = None,
    default_sort: Any | None = None,
    tiebreak: Any | None = None,
) -> Select:
    # Free-text search across the given fields.
    if params.search and params.search.strip() and search_fields:
        clauses = [ilike(columns[f], params.search) for f in search_fields if f in columns]
        if clauses:
            stmt = stmt.where(or_(*clauses))

    # Per-column filters (substring match).
    for key, value in (filters or {}).items():
        if key in columns and value not in (None, ""):
            stmt = stmt.where(ilike(columns[key], str(value)))

    # Sorting.
    direction = desc if params.sort_dir == "desc" else asc
    if params.sort_by and params.sort_by in columns:
        stmt = stmt.order_by(direction(columns[params.sort_by]))
    elif default_sort is not None:
        stmt = stmt.order_by(default_sort)
    if tiebreak is not None:
        stmt = stmt.order_by(direction(tiebreak))

    return stmt


async def paginate(
    session: AsyncSession, stmt: Select, page: int, page_size: int
) -> PageResult:
    total = (
        await session.execute(select(func.count()).select_from(stmt.subquery()))
    ).scalar_one()
    rows = (
        (await session.execute(stmt.limit(page_size).offset((page - 1) * page_size)))
        .scalars()
        .all()
    )
    return PageResult(items=list(rows), total=total, page=page, page_size=page_size)
