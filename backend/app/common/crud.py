"""Small shared helpers for the standard list/detail CRUD conventions."""
import datetime as dt

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError


async def soft_delete_row(session: AsyncSession, model, obj_id: int) -> None:
    """Soft-delete a row (sets is_deleted). Raises if missing."""
    obj = (
        await session.execute(
            select(model).where(model.id == obj_id, model.is_deleted.is_(False))
        )
    ).scalar_one_or_none()
    if obj is None:
        raise NotFoundError(f"{model.__name__} not found")
    obj.is_deleted = True
    obj.deleted_at = dt.datetime.now(dt.timezone.utc)
    await session.commit()
