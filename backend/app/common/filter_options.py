"""Search-as-you-type options for the list filters (owner 2026-12-22, item 13 and the final review).

A filter needs only a record's id and a name to show, so these options carry no balance, address,
GSTIN, contact or opening figures. Each endpoint that uses this is open to the users of the screens
that have the filter, without granting the module's own read permission.
"""
from pydantic import BaseModel
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.list_query import ilike

LIMIT = 20


class FilterOption(BaseModel):
    id: int
    name: str
    extra: str = ""          # a short code that tells two records of the same name apart


async def filter_options(session: AsyncSession, model, *, extra, search: str | None, record_id: int | None,
                         search_also=()) -> list[FilterOption]:
    """Up to ``LIMIT`` non-deleted records by name (``record_id``: that one record, e.g. after a reload).
    ``search_also``: more columns the typed text matches; they are never returned."""
    stmt = select(model.id, model.name, extra).where(model.is_deleted.is_(False))
    if record_id is not None:
        stmt = stmt.where(model.id == record_id)
    elif search and search.strip():
        term = search.strip()
        stmt = stmt.where(or_(*(ilike(c, term) for c in (model.name, extra, *search_also))))
    rows = (await session.execute(stmt.order_by(model.name, model.id).limit(LIMIT))).all()
    return [FilterOption(id=i, name=n, extra=e or "") for i, n, e in rows]
