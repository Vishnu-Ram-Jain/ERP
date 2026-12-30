from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import require_permission
from app.common.crud import soft_delete_row
from app.core.database import get_session
from app.core.exceptions import NotFoundError
from app.modules.metal_standards.models import MetalStandard
from app.modules.product_types.schemas import ProductTypeRef
from app.rbac.models import User

router = APIRouter(prefix="/metal-standards", tags=["product-meta"])
READ = require_permission("product_meta:read")
MANAGE = require_permission("product_meta:manage")


class MetalStandardOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str
    product_type: ProductTypeRef | None = None
    is_active: bool


class MetalStandardIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    product_type_id: int | None = None
    is_active: bool = True


@router.get("", response_model=list[MetalStandardOut])
async def list_metal_standards(
    session: AsyncSession = Depends(get_session), _=Depends(READ)
):
    rows = (
        await session.execute(
            select(MetalStandard)
            .where(MetalStandard.is_deleted.is_(False))
            .order_by(MetalStandard.name, MetalStandard.id)
        )
    ).scalars().all()
    return rows


@router.post("", response_model=MetalStandardOut, status_code=201)
async def create_metal_standard(
    body: MetalStandardIn,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(MANAGE),
):
    row = MetalStandard(**body.model_dump(), created_by=user.id, updated_by=user.id)
    session.add(row)
    await session.commit()
    await session.refresh(row)
    return row


@router.put("/{item_id}", response_model=MetalStandardOut)
async def update_metal_standard(
    item_id: int,
    body: MetalStandardIn,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(MANAGE),
):
    row = (
        await session.execute(
            select(MetalStandard).where(
                MetalStandard.id == item_id, MetalStandard.is_deleted.is_(False)
            )
        )
    ).scalar_one_or_none()
    if row is None:
        raise NotFoundError("Metal standard not found")
    for k, v in body.model_dump().items():
        setattr(row, k, v)
    row.updated_by = user.id
    await session.commit()
    await session.refresh(row)
    return row


@router.delete("/{item_id}", status_code=204)
async def delete_metal_standard(
    item_id: int, session: AsyncSession = Depends(get_session), _=Depends(MANAGE)
):
    await soft_delete_row(session, MetalStandard, item_id)
