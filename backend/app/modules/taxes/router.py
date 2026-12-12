"""Tax master endpoints (feeds the HSN code form's Tax dropdown)."""
from decimal import Decimal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import require_permission
from app.common.crud import soft_delete_row
from app.core.exceptions import NotFoundError
from app.core.database import get_session
from app.modules.taxes.models import Tax
from app.rbac.models import User

router = APIRouter(prefix="/taxes", tags=["product-meta"])
READ = require_permission("product_meta:read")
MANAGE = require_permission("product_meta:manage")


class TaxOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    label: str
    tax_type: str
    rate: Decimal
    purpose: str
    is_active: bool


class TaxIn(BaseModel):
    label: str = Field(min_length=1, max_length=120)
    tax_type: str = ""
    rate: Decimal = Decimal("0")
    purpose: str = ""
    is_active: bool = True


@router.get("", response_model=list[TaxOut])
async def list_taxes(session: AsyncSession = Depends(get_session), _=Depends(READ)):
    rows = (
        await session.execute(
            select(Tax).where(Tax.is_deleted.is_(False)).order_by(Tax.label)
        )
    ).scalars().all()
    return rows


@router.post("", response_model=TaxOut, status_code=201)
async def create_tax(
    body: TaxIn,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(MANAGE),
):
    row = Tax(**body.model_dump(), created_by=user.id, updated_by=user.id)
    session.add(row)
    await session.commit()
    await session.refresh(row)
    return row


@router.put("/{item_id}", response_model=TaxOut)
async def update_tax(
    item_id: int,
    body: TaxIn,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(MANAGE),
):
    row = (
        await session.execute(
            select(Tax).where(Tax.id == item_id, Tax.is_deleted.is_(False))
        )
    ).scalar_one_or_none()
    if row is None:
        raise NotFoundError("Tax not found")
    for k, v in body.model_dump().items():
        setattr(row, k, v)
    row.updated_by = user.id
    await session.commit()
    await session.refresh(row)
    return row


@router.delete("/{item_id}", status_code=204)
async def delete_tax(
    item_id: int, session: AsyncSession = Depends(get_session), _=Depends(MANAGE)
):
    await soft_delete_row(session, Tax, item_id)
