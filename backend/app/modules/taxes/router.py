"""Tax master endpoints. Changing it needs ``gst:settings`` (GST Phase 1A); the rules are in ``service``."""
import datetime as dt
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import require_permission
from app.core.database import get_session
from app.modules.gst.schemas import Reason
from app.modules.taxes import service
from app.rbac.models import User

router = APIRouter(prefix="/taxes", tags=["product-meta"])
READ = require_permission("product_meta:read")
CHANGE = require_permission("gst:settings")


class TaxOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    label: str
    tax_type: str
    rate: Decimal
    purpose: str
    is_active: bool
    valid_from: dt.date | None = None
    valid_to: dt.date | None = None
    note: str = ""


class TaxIn(BaseModel):
    label: str = Field(min_length=1, max_length=120)
    tax_type: Literal["CGST", "SGST", "IGST"]
    rate: Decimal = Field(default=Decimal("0"), ge=0, le=100, max_digits=6, decimal_places=3)
    purpose: str = Field(default="", max_length=80)
    is_active: bool = True
    valid_from: dt.date | None = None
    valid_to: dt.date | None = None
    note: str = Field(default="", max_length=200)


class NewRateIn(BaseModel):
    purpose: Literal["Sale", "Sale_Others", "Repair", "Repair_Others", "Purchase"]
    rate: Decimal = Field(ge=0, le=100, max_digits=6, decimal_places=3)      # the total GST %
    valid_from: dt.date
    reason: Reason


@router.get("", response_model=list[TaxOut])
async def list_taxes(session: AsyncSession = Depends(get_session), _=Depends(READ)):
    return await service.listing(session)


@router.post("", response_model=TaxOut, status_code=201)
async def create_tax(body: TaxIn, session: AsyncSession = Depends(get_session), user: User = Depends(CHANGE)):
    return await service.create(session, body.model_dump(), user.id)


@router.post("/new-rate", response_model=list[TaxOut], status_code=201)
async def new_rate(body: NewRateIn, session: AsyncSession = Depends(get_session), user: User = Depends(CHANGE)):
    return await service.new_rate(session, body.purpose, body.rate, body.valid_from, body.reason, user.id)


@router.put("/{item_id}", response_model=TaxOut)
async def update_tax(item_id: int, body: TaxIn, session: AsyncSession = Depends(get_session), user: User = Depends(CHANGE)):
    return await service.update(session, item_id, body.model_dump(exclude_unset=True), user.id)


@router.delete("/{item_id}", status_code=204)
async def delete_tax(item_id: int, session: AsyncSession = Depends(get_session), user: User = Depends(CHANGE)):
    await service.delete(session, item_id, user.id)
