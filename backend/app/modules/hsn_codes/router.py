"""HSN Code endpoints (Meta Data)."""
from decimal import Decimal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import require_permission
from app.common.crud import soft_delete_row
from app.core.database import get_session
from app.core.exceptions import NotFoundError
from app.modules.hsn_codes.models import HsnCode
from app.rbac.models import User

router = APIRouter(prefix="/hsn-codes", tags=["product-meta"])
READ = require_permission("product_meta:read")
MANAGE = require_permission("product_meta:manage")


class TypeRef(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    label: str


class TaxRef(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    label: str


class HsnOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    hsn_name: str
    hsn_code: str
    hsn_type: str
    tax_pct: Decimal
    product_type_id: int | None = None
    product_type: TypeRef | None = None
    tax_id: int | None = None
    tax: TaxRef | None = None
    is_active: bool


class HsnIn(BaseModel):
    product_type_id: int | None = None
    hsn_name: str = Field(min_length=1, max_length=150)
    hsn_code: str = Field(min_length=1, max_length=30)
    hsn_type: str = "Issue"
    tax_id: int | None = None
    tax_pct: Decimal = Decimal("0")
    is_active: bool = True


@router.get("", response_model=list[HsnOut])
async def list_hsn(
    product_type_id: int | None = None,
    session: AsyncSession = Depends(get_session),
    _=Depends(READ),
):
    stmt = select(HsnCode).where(HsnCode.is_deleted.is_(False))
    if product_type_id is not None:
        stmt = stmt.where(HsnCode.product_type_id == product_type_id)
    rows = (await session.execute(stmt.order_by(HsnCode.hsn_name))).scalars().all()
    return rows


@router.post("", response_model=HsnOut, status_code=201)
async def create_hsn(
    body: HsnIn,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(MANAGE),
):
    row = HsnCode(**body.model_dump(), created_by=user.id, updated_by=user.id)
    session.add(row)
    await session.commit()
    return await _get(session, row.id)


@router.put("/{item_id}", response_model=HsnOut)
async def update_hsn(
    item_id: int,
    body: HsnIn,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(MANAGE),
):
    row = await _get(session, item_id)
    for k, v in body.model_dump().items():
        setattr(row, k, v)
    row.updated_by = user.id
    await session.commit()
    return await _get(session, item_id)


@router.delete("/{item_id}", status_code=204)
async def delete_hsn(
    item_id: int, session: AsyncSession = Depends(get_session), _=Depends(MANAGE)
):
    await soft_delete_row(session, HsnCode, item_id)


async def _get(session: AsyncSession, item_id: int) -> HsnCode:
    row = (
        await session.execute(
            select(HsnCode).where(HsnCode.id == item_id, HsnCode.is_deleted.is_(False))
        )
    ).scalar_one_or_none()
    if row is None:
        raise NotFoundError("HSN code not found")
    return row
