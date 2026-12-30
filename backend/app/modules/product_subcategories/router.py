from decimal import Decimal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import require_permission
from app.common.crud import soft_delete_row
from app.core.database import get_session
from app.core.exceptions import NotFoundError
from app.modules.product_subcategories.models import ProductSubcategory
from app.modules.product_types.schemas import ProductTypeRef
from app.rbac.models import User

router = APIRouter(prefix="/product-subcategories", tags=["product-meta"])
READ = require_permission("product_meta:read")
MANAGE = require_permission("product_meta:manage")


class Ref(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str


class SubcategoryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str
    category: Ref | None = None
    product_type: ProductTypeRef | None = None
    min_discount: Decimal
    max_discount: Decimal
    tag_prefix: str
    short_code: str
    description: str
    is_active: bool


@router.get("", response_model=list[SubcategoryOut])
async def list_subcategories(
    session: AsyncSession = Depends(get_session), _=Depends(READ)
):
    rows = (
        await session.execute(
            select(ProductSubcategory)
            .where(ProductSubcategory.is_deleted.is_(False))
            .order_by(ProductSubcategory.name, ProductSubcategory.id)
        )
    ).scalars().all()
    return rows


class SubcategoryIn(BaseModel):
    name: str = Field(min_length=1, max_length=150)
    category_id: int | None = None
    product_type_id: int | None = None
    min_discount: Decimal = Decimal("0")
    max_discount: Decimal = Decimal("0")
    tag_prefix: str = ""
    short_code: str = Field(default="", max_length=20)
    description: str = ""
    is_active: bool = True


@router.post("", response_model=SubcategoryOut, status_code=201)
async def create_subcategory(
    body: SubcategoryIn,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(MANAGE),
):
    row = ProductSubcategory(**body.model_dump(), created_by=user.id, updated_by=user.id)
    session.add(row)
    await session.commit()
    await session.refresh(row)
    return row


@router.put("/{item_id}", response_model=SubcategoryOut)
async def update_subcategory(
    item_id: int,
    body: SubcategoryIn,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(MANAGE),
):
    row = (
        await session.execute(
            select(ProductSubcategory).where(
                ProductSubcategory.id == item_id,
                ProductSubcategory.is_deleted.is_(False),
            )
        )
    ).scalar_one_or_none()
    if row is None:
        raise NotFoundError("Subcategory not found")
    # Tag Prefix is no longer on the screens (owner 2026-12-22): a body without it keeps the
    # stored value. It never takes part in Tag Number generation.
    keep = set() if "tag_prefix" in body.model_fields_set else {"tag_prefix"}
    for k, v in body.model_dump(exclude=keep).items():
        setattr(row, k, v)
    row.updated_by = user.id
    await session.commit()
    await session.refresh(row)
    return row


@router.delete("/{item_id}", status_code=204)
async def delete_subcategory(
    item_id: int, session: AsyncSession = Depends(get_session), _=Depends(MANAGE)
):
    await soft_delete_row(session, ProductSubcategory, item_id)
