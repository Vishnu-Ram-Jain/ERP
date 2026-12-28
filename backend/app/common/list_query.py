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

Sorting (owner 2026-12-20: every list column sorts on a header click): ``sort_by`` is looked up in
``columns``, then in ``sorts`` (sort-only expressions: a linked name, a count or a balance, often a
correlated sub-query; never searched or filtered), then among the real columns of ``model`` (the
list's own table). An unknown key keeps the default order.

Server-side sorting is the standard for every paged table (owner 2026-12-20): filter, then sort, then
page, so a sorted page and "Download All" cover every matching row. ``sort_clauses`` gives the ORDER BY:
empty values (NULL, and "" for text) last in either direction, text without regard to case, then the
tie-break columns so pages never repeat or skip a row. Reports pass ``SortParams`` and a key -> expression
map to ``order_for``; a list computed in Python (balances that need the whole ledger) uses ``sort_items``.
Sorting only orders rows: totals and running balances are computed apart from it.
"""
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, Field
from sqlalchemy import String, asc, desc, func, inspect, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased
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
    sorts: ColumnMap | None = None,
    model: Any | None = None,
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
    sort = sort_expression(params.sort_by, columns, sorts, model)
    if sort is not None:
        return stmt.order_by(*sort_clauses(sort, params.sort_dir, [tiebreak] if tiebreak is not None else []))
    if default_sort is not None:
        stmt = stmt.order_by(default_sort)
    if tiebreak is not None:
        stmt = stmt.order_by(desc(tiebreak) if params.sort_dir == "desc" else asc(tiebreak))
    return stmt


class SortParams(BaseModel):
    """A paged report's header sort (``sort_by`` = the screen's column key)."""

    sort_by: str | None = Field(default=None, max_length=40)
    sort_dir: str = Field(default="asc", pattern="^(asc|desc)$")


def sort_clauses(expr, sort_dir: str, tiebreak=()) -> list:
    """ORDER BY for one sorted column: empties last both ways, text case-insensitive, then ``tiebreak``."""
    direction = desc if sort_dir == "desc" else asc
    if isinstance(expr, Reversed):          # e.g. Age (days): oldest inward date first when ascending
        expr, direction = expr.expr, (asc if direction is desc else desc)
    if isinstance(getattr(expr, "type", None), String):
        empty, key = or_(expr.is_(None), expr == ""), func.lower(expr)
    else:
        empty, key = expr.is_(None), expr
    return [empty, direction(key), *(direction(t) for t in tiebreak)]


def order_for(sort: SortParams | None, sorts: ColumnMap, default: list, tiebreak: list) -> list:
    """A report's ORDER BY: the sorted column (``sorts`` maps the screen keys; None = refused, e.g. a cost
    column without cost access) or, unsorted or unknown, its default order. Always ends with ``tiebreak``."""
    expr = sort_expression(sort.sort_by, {}, sorts) if sort else None
    if expr is None:
        return [*default, *tiebreak]
    return sort_clauses(expr, sort.sort_dir, tiebreak)


def sort_items(items: list, sort: SortParams | None, values: dict) -> list:
    """Sorts a list built in Python (filtering done, before paging). ``values`` maps a screen key to the
    row's sort value (None = refused). Empties (None, "") last both ways; text case-insensitive; ties keep
    the incoming order, which is the default order, so pages are stable."""
    get = sort_expression(sort.sort_by, {}, values) if sort else None
    if get is None:
        return items
    keyed = [(get(i), n, i) for n, i in enumerate(items)]
    present = [k for k in keyed if k[0] is not None and k[0] != ""]
    empty = [k[2] for k in keyed if k[0] is None or k[0] == ""]
    norm = (lambda v: v.casefold() if isinstance(v, str) else v)
    present.sort(key=lambda k: norm(k[0]), reverse=sort.sort_dir == "desc")   # stable: ties keep their order
    return [k[2] for k in present] + empty


@dataclass
class Reversed:
    """A sort-only key that orders the other way round from ``expr`` (Age (days) = inward date, reversed)."""
    expr: Any


def sort_expression(key: str | None, columns: ColumnMap, sorts: ColumnMap | None = None, model: Any | None = None):
    """The expression a list sorts by for ``key`` (None: not sortable, keep the default order)."""
    if not key:
        return None
    if key in columns:
        return columns[key]
    if sorts and key in sorts:
        return sorts[key]               # None: refused (a cost column for a user without cost access)
    if model is not None and key in model.__table__.c:
        return getattr(model, key)
    return None


def name_of(model, label: str, fk):
    """Sort-only: the linked row's ``label`` attribute (a lookup, a category, a user) as a correlated
    sub-query. The linked table is aliased, so a link to the list's own table (a referrer) works too."""
    a = aliased(model)
    return select(getattr(a, label)).where(a.id == fk).correlate_except(a).scalar_subquery()


def user_name_of(fk):
    """Sort-only: the name of the user ``fk`` points to (full name, else user name)."""
    from app.rbac.models import User   # no import cycle
    u = aliased(User)
    return (select(func.coalesce(func.nullif(u.full_name, ""), u.username)).where(u.id == fk)
            .correlate_except(u).scalar_subquery())


def only_keys(stmt: Select) -> Select:
    """``stmt`` (a select of one entity) reading only the keys of its rows: the same joins, filters and order."""
    entity = stmt.column_descriptions[0]["entity"]
    keys = [getattr(entity, inspect(entity).mapper.get_property_by_column(k).key) for k in inspect(entity).mapper.primary_key]
    return stmt.with_only_columns(*keys, maintain_column_froms=True)


def count_of(stmt: Select) -> Select:
    """How many rows ``stmt`` (a select of one entity) gives: only their keys are read, in no order."""
    return select(func.count()).select_from(only_keys(stmt).order_by(None).subquery())


async def paginate(
    session: AsyncSession, stmt: Select, page: int, page_size: int
) -> PageResult:
    """One page of ``stmt``. The database sorts the keys of all rows and then reads whole records only for this page."""
    total = (await session.execute(count_of(stmt))).scalar_one()
    page_keys = only_keys(stmt).limit(page_size).offset((page - 1) * page_size)
    ids = list((await session.execute(page_keys)).scalars())
    key = next(iter(page_keys.selected_columns))
    rows = (await session.execute(stmt.where(key.in_(ids)))).scalars().all() if ids else []
    return PageResult(items=list(rows), total=total, page=page, page_size=page_size)
