from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import require_permission
from app.common.crud import soft_delete_row
from app.core.database import get_session
from app.core.exceptions import NotFoundError
from app.modules.product_categories.models import ProductCategory
from app.modules.product_types.schemas import ProductTypeRef
from app.rbac.models import User

router = APIRouter(prefix="/product-categories", tags=["product-meta"])
READ = require_permission("product_meta:read")
MANAGE = require_permission("product_meta:manage")


class CategoryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str
    product_type: ProductTypeRef | None = None
    section: str
    floor: str
    description: str
    visibility_mode: str
    order_no: int
    is_active: bool


class CategoryCreate(BaseModel):
    name: str = Field(min_length=1, max_length=150)
    product_type_id: int | None = None
    section: str = ""
    floor: str = ""
    description: str = ""
    visibility_mode: str = "WEB"
    template: str = "NA"
    order_no: int = 0
    is_active: bool = True


@router.get("", response_model=list[CategoryOut])
async def list_categories(
    session: AsyncSession = Depends(get_session), _=Depends(READ)
):
    rows = (
        await session.execute(
            select(ProductCategory)
            .where(ProductCategory.is_deleted.is_(False))
            .order_by(ProductCategory.name)
        )
    ).scalars().all()
    return rows


@router.post("", response_model=CategoryOut, status_code=201)
async def create_category(
    body: CategoryCreate,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(MANAGE),
):
    cat = ProductCategory(
        **body.model_dump(), created_by=user.id, updated_by=user.id
    )
    session.add(cat)
    await session.commit()
    await session.refresh(cat)
    return cat


@router.put("/{item_id}", response_model=CategoryOut)
async def update_category(
    item_id: int,
    body: CategoryCreate,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(MANAGE),
):
    cat = (
        await session.execute(
            select(ProductCategory).where(
                ProductCategory.id == item_id, ProductCategory.is_deleted.is_(False)
            )
        )
    ).scalar_one_or_none()
    if cat is None:
        raise NotFoundError("Category not found")
    # Floor is no longer on the screens (owner 2026-12-22): a body without it keeps the stored floor.
    keep = set() if "floor" in body.model_fields_set else {"floor"}
    for key, value in body.model_dump(exclude=keep).items():
        setattr(cat, key, value)
    cat.updated_by = user.id
    await session.commit()
    await session.refresh(cat)
    return cat


@router.delete("/{item_id}", status_code=204)
async def delete_category(
    item_id: int, session: AsyncSession = Depends(get_session), _=Depends(MANAGE)
):
    await soft_delete_row(session, ProductCategory, item_id)
