"""Product Section endpoints (Meta Data)."""
from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import require_permission
from app.common.crud import soft_delete_row
from app.core.database import get_session
from app.core.exceptions import NotFoundError
from app.modules.product_sections.models import ProductSection
from app.rbac.models import User

router = APIRouter(prefix="/product-sections", tags=["product-meta"])
READ = require_permission("product_meta:read")
MANAGE = require_permission("product_meta:manage")


class FloorRef(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    label: str


class SectionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str
    floor_id: int | None = None
    floor: FloorRef | None = None
    is_active: bool


class SectionIn(BaseModel):
    name: str = Field(min_length=1, max_length=150)
    floor_id: int | None = None
    is_active: bool = True


@router.get("", response_model=list[SectionOut])
async def list_sections(session: AsyncSession = Depends(get_session), _=Depends(READ)):
    rows = (
        await session.execute(
            select(ProductSection)
            .where(ProductSection.is_deleted.is_(False))
            .order_by(ProductSection.name, ProductSection.id)
        )
    ).scalars().all()
    return rows


@router.post("", response_model=SectionOut, status_code=201)
async def create_section(
    body: SectionIn,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(MANAGE),
):
    row = ProductSection(**body.model_dump(), created_by=user.id, updated_by=user.id)
    session.add(row)
    await session.commit()
    await session.refresh(row)
    return row


@router.put("/{item_id}", response_model=SectionOut)
async def update_section(
    item_id: int,
    body: SectionIn,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(MANAGE),
):
    row = (
        await session.execute(
            select(ProductSection).where(
                ProductSection.id == item_id, ProductSection.is_deleted.is_(False)
            )
        )
    ).scalar_one_or_none()
    if row is None:
        raise NotFoundError("Section not found")
    # Floor is no longer on the screens (owner 2026-12-22): a body without it keeps the stored floor.
    keep = set() if "floor_id" in body.model_fields_set else {"floor_id"}
    for k, v in body.model_dump(exclude=keep).items():
        setattr(row, k, v)
    row.updated_by = user.id
    await session.commit()
    await session.refresh(row)
    return row


@router.delete("/{item_id}", status_code=204)
async def delete_section(
    item_id: int, session: AsyncSession = Depends(get_session), _=Depends(MANAGE)
):
    await soft_delete_row(session, ProductSection, item_id)
