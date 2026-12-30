from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import require_permission
from app.common.crud import soft_delete_row
from app.core.database import get_session
from app.core.exceptions import NotFoundError
from app.modules.product_specifications import service
from app.modules.product_specifications.models import ProductSpecification
from app.modules.product_types.schemas import ProductTypeRef
from app.rbac.models import User

router = APIRouter(prefix="/product-specifications", tags=["product-meta"])
READ = require_permission("product_meta:read")
MANAGE = require_permission("product_meta:manage")


class Ref(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str


class SpecificationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    product_type: ProductTypeRef | None = None
    category: Ref | None = None
    subcategory: Ref | None = None
    name: str
    value: str
    is_active: bool


@router.get("", response_model=list[SpecificationOut])
async def list_specifications(
    session: AsyncSession = Depends(get_session), _=Depends(READ)
):
    rows = (
        await session.execute(
            select(ProductSpecification)
            .where(ProductSpecification.is_deleted.is_(False))
            .order_by(ProductSpecification.name, ProductSpecification.id)
        )
    ).scalars().all()
    return rows


class SpecificationChoice(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str
    value: str


@router.get("/options", response_model=list[SpecificationChoice])
async def specification_options(
    product_type_id: int | None = None, category_id: int | None = None, subcategory_id: int | None = None,
    session: AsyncSession = Depends(get_session), _=Depends(require_permission("product_meta:read", "inventory:update")),
):
    """What a piece of this type, category and subcategory can be given."""
    return await service.fitting(session, product_type_id, category_id, subcategory_id)


class SpecificationIn(BaseModel):
    product_type_id: int | None = None
    category_id: int | None = None
    subcategory_id: int | None = None
    name: str = Field(min_length=1, max_length=120)
    value: str = Field(default="", max_length=120)
    is_active: bool = True


@router.post("", response_model=SpecificationOut, status_code=201)
async def create_specification(
    body: SpecificationIn,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(MANAGE),
):
    row = ProductSpecification(**body.model_dump(), created_by=user.id, updated_by=user.id)
    session.add(row)
    await session.commit()
    await session.refresh(row)
    return row


@router.put("/{item_id}", response_model=SpecificationOut)
async def update_specification(
    item_id: int,
    body: SpecificationIn,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(MANAGE),
):
    row = (
        await session.execute(
            select(ProductSpecification).where(
                ProductSpecification.id == item_id,
                ProductSpecification.is_deleted.is_(False),
            )
        )
    ).scalar_one_or_none()
    if row is None:
        raise NotFoundError("Specification not found")
    for k, v in body.model_dump().items():
        setattr(row, k, v)
    row.updated_by = user.id
    await session.commit()
    await session.refresh(row)
    return row


@router.delete("/{item_id}", status_code=204)
async def delete_specification(
    item_id: int, session: AsyncSession = Depends(get_session), _=Depends(MANAGE)
):
    await soft_delete_row(session, ProductSpecification, item_id)
