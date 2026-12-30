"""Lookup (master-data) endpoints."""
from fastapi import APIRouter, Depends, Path
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import get_current_user, require_permission
from app.core.database import get_session
from app.core.exceptions import ConflictError, NotFoundError
from app.modules.lookups.models import LookupCategory, LookupItem
from app.modules.lookups.schemas import LookupItemCreate, LookupItemOut

router = APIRouter(prefix="/lookups", tags=["lookups"])


def _validate_category(category: str) -> None:
    if category not in LookupCategory.ALL:
        raise NotFoundError(f"Unknown lookup category '{category}'")


@router.get("/{category}", response_model=list[LookupItemOut])
async def list_items(
    category: str = Path(...),
    session: AsyncSession = Depends(get_session),
    _=Depends(get_current_user),
):
    _validate_category(category)
    rows = (
        await session.execute(
            select(LookupItem)
            .where(
                LookupItem.category == category,
                LookupItem.is_deleted.is_(False),
                LookupItem.is_active.is_(True),
            )
            .order_by(LookupItem.sort_order, LookupItem.label, LookupItem.id)
        )
    ).scalars().all()
    return rows


@router.post("/{category}", response_model=LookupItemOut, status_code=201)
async def create_item(
    body: LookupItemCreate,
    category: str = Path(...),
    session: AsyncSession = Depends(get_session),
    _=Depends(require_permission("lookup:manage")),
):
    _validate_category(category)
    label = body.label.strip()
    exists = (
        await session.execute(
            select(LookupItem).where(
                LookupItem.category == category,
                func.lower(LookupItem.label) == label.lower(),
                LookupItem.is_deleted.is_(False),
            )
        )
    ).scalar_one_or_none()
    if exists:
        raise ConflictError(f"'{label}' already exists in {category}")

    item = LookupItem(category=category, label=label, value=body.value.strip())
    session.add(item)
    await session.commit()
    await session.refresh(item)
    return item
