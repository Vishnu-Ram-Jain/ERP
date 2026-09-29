"""Reusable list-query engine.

Turns standard list parameters (search, per-column filters, sort, pagination) into
SQLAlchemy clauses. Every list page in the ERP (Employees, Customers, Dealers, …)
uses this so behaviour and query shape stay consistent.

Usage:
    columns = {"name": Employee.name, "mobile": Employee.contact_number, ...}
    stmt = apply_list_query(base_stmt, columns, params,
                            search_fields=["name", "mobile", "code"])
    rows, total = await paginate(session, stmt, params.page, params.page_size)
"""
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, Field
from sqlalchemy import asc, desc, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql import Select


class ListParams(BaseModel):
    """Query parameters shared by all list endpoints."""

    search: str | None = None
    sort_by: str | None = None
    sort_dir: str = Field(default="asc", pattern="^(asc|desc)$")
    page: int = Field(default=1, ge=1)
    page_size: int = Field(default=20, ge=1, le=200)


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
) -> Select:
    # Free-text search across the given fields.
    if params.search and search_fields:
        like = f"%{params.search.strip()}%"
        clauses = [columns[f].ilike(like) for f in search_fields if f in columns]
        if clauses:
            stmt = stmt.where(or_(*clauses))

    # Per-column filters (substring match).
    for key, value in (filters or {}).items():
        if key in columns and value not in (None, ""):
            stmt = stmt.where(columns[key].ilike(f"%{value}%"))

    # Sorting.
    if params.sort_by and params.sort_by in columns:
        col = columns[params.sort_by]
        stmt = stmt.order_by(desc(col) if params.sort_dir == "desc" else asc(col))
    elif default_sort is not None:
        stmt = stmt.order_by(default_sort)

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
