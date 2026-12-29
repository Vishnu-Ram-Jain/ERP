from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import require_permission
from app.common.crud import soft_delete_row
from app.core.database import get_session
from app.core.exceptions import NotFoundError
from app.modules.product_labels.models import ProductLabel
from app.rbac.models import User

router = APIRouter(prefix="/product-labels", tags=["product-meta"])
READ = require_permission("product_meta:read")
MANAGE = require_permission("product_meta:manage")


class ProductLabelOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str
    display_name: str
    position: str
    template: str
    is_active: bool


class ProductLabelIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    display_name: str = ""
    position: str = ""
    template: str = "NA"
    is_active: bool = True


@router.get("", response_model=list[ProductLabelOut])
async def list_labels(
    session: AsyncSession = Depends(get_session), _=Depends(READ)
):
    rows = (
        await session.execute(
            select(ProductLabel)
            .where(ProductLabel.is_deleted.is_(False))
            .order_by(ProductLabel.name, ProductLabel.id)
        )
    ).scalars().all()
    return rows


@router.post("", response_model=ProductLabelOut, status_code=201)
async def create_label(
    body: ProductLabelIn,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(MANAGE),
):
    row = ProductLabel(**body.model_dump(), created_by=user.id, updated_by=user.id)
    session.add(row)
    await session.commit()
    await session.refresh(row)
    return row


@router.put("/{item_id}", response_model=ProductLabelOut)
async def update_label(
    item_id: int,
    body: ProductLabelIn,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(MANAGE),
):
    row = (
        await session.execute(
            select(ProductLabel).where(
                ProductLabel.id == item_id, ProductLabel.is_deleted.is_(False)
            )
        )
    ).scalar_one_or_none()
    if row is None:
        raise NotFoundError("Product label not found")
    for k, v in body.model_dump().items():
        setattr(row, k, v)
    row.updated_by = user.id
    await session.commit()
    await session.refresh(row)
    return row


@router.delete("/{item_id}", status_code=204)
async def delete_label(
    item_id: int, session: AsyncSession = Depends(get_session), _=Depends(MANAGE)
):
    await soft_delete_row(session, ProductLabel, item_id)
