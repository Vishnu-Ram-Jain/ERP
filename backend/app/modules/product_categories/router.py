from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import require_permission
from app.audit.service import record_audit
from app.common.crud import soft_delete_row
from app.core.database import get_session
from app.core.exceptions import ConflictError, NotFoundError, PermissionDeniedError, ValidationError
from app.modules.hsn_codes.models import HsnCode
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
    hsn_id: int | None = None
    hsn_code: str = ""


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
    hsn_id: int | None = None      # required for a new category (gst:settings); later it changes only with Change code


async def _check_hsn(session: AsyncSession, hsn_id: int | None, user: User) -> None:
    """The first code of a category: the GST permission, and an active code of the list."""
    codes = user.effective_permission_codes
    if "*" not in codes and "gst:settings" not in codes:
        raise PermissionDeniedError("Every category needs an HSN code, and choosing it needs the GST settings permission.")
    row = await session.get(HsnCode, hsn_id) if hsn_id is not None else None
    if row is None or row.is_deleted or not row.is_active:
        raise ValidationError("Choose the HSN code of this category.", details={"field_errors": {"hsn_id": "choose an active code"}})


async def _shown(session: AsyncSession, cats: list[ProductCategory]) -> list[CategoryOut]:
    ids = {c.hsn_id for c in cats if c.hsn_id}
    codes = dict((await session.execute(select(HsnCode.id, HsnCode.hsn_code).where(HsnCode.id.in_(ids)))).all()) if ids else {}
    return [CategoryOut.model_validate(c).model_copy(update={"hsn_code": codes.get(c.hsn_id, "")}) for c in cats]


@router.get("", response_model=list[CategoryOut])
async def list_categories(
    session: AsyncSession = Depends(get_session), _=Depends(READ)
):
    rows = (
        await session.execute(
            select(ProductCategory)
            .where(ProductCategory.is_deleted.is_(False))
            .order_by(ProductCategory.name, ProductCategory.id)
        )
    ).scalars().all()
    return await _shown(session, rows)


@router.post("", response_model=CategoryOut, status_code=201)
async def create_category(
    body: CategoryCreate,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(MANAGE),
):
    await _check_hsn(session, body.hsn_id, user)
    cat = ProductCategory(
        **body.model_dump(), created_by=user.id, updated_by=user.id
    )
    session.add(cat)
    await session.flush()
    await record_audit(session, actor_user_id=user.id, action="create", entity_type="product_category",
                       entity_id=cat.id, after={"name": cat.name, "hsn_id": cat.hsn_id})
    await session.commit()
    await session.refresh(cat)
    return (await _shown(session, [cat]))[0]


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
    # A body without the HSN code keeps it too (GST Phase 1A).
    keep = {"floor", "hsn_id"} - body.model_fields_set
    if "hsn_id" not in keep and body.hsn_id != cat.hsn_id:
        if cat.hsn_id is not None:
            raise ConflictError("Use Change code for the HSN code of a category: it also corrects the purchases and bills.",
                                details={"field_errors": {"hsn_id": "use Change code"}})
        await _check_hsn(session, body.hsn_id, user)
        await record_audit(session, actor_user_id=user.id, action="update", entity_type="product_category",
                           entity_id=cat.id, before={"name": cat.name, "hsn_id": cat.hsn_id}, after={"hsn_id": body.hsn_id})
    for key, value in body.model_dump(exclude=keep).items():
        setattr(cat, key, value)
    cat.updated_by = user.id
    await session.commit()
    await session.refresh(cat)
    return (await _shown(session, [cat]))[0]


@router.delete("/{item_id}", status_code=204)
async def delete_category(
    item_id: int, session: AsyncSession = Depends(get_session), _=Depends(MANAGE)
):
    await soft_delete_row(session, ProductCategory, item_id)
