"""Product Type endpoints."""
from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import get_current_user, require_permission
from app.core.database import get_session
from app.modules.product_types import service
from app.modules.product_types.schemas import (
    ProductTypeCreate,
    ProductTypeOut,
    ProductTypeRef,
    ProductTypeUpdate,
)
from app.rbac.models import User

router = APIRouter(prefix="/product-types", tags=["product-types"])

CAN_READ = require_permission("product_meta:read")
CAN_MANAGE = require_permission("product_meta:manage")


@router.get("", response_model=list[ProductTypeOut])
async def list_product_types(
    active_only: bool = Query(False),
    session: AsyncSession = Depends(get_session),
    _: User = Depends(CAN_READ),
):
    return await service.list_product_types(session, active_only=active_only)


@router.get("/options", response_model=list[ProductTypeRef])
async def product_type_options(
    session: AsyncSession = Depends(get_session),
    _: User = Depends(get_current_user),
):
    """Lightweight {id,label} list for dropdowns (any authenticated user)."""
    return await service.list_product_types(session, active_only=True)


@router.post("", response_model=ProductTypeOut, status_code=201)
async def create_product_type(
    body: ProductTypeCreate,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(CAN_MANAGE),
):
    return await service.create_product_type(session, body, user.id)


@router.put("/{pt_id}", response_model=ProductTypeOut)
async def update_product_type(
    pt_id: int,
    body: ProductTypeUpdate,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(CAN_MANAGE),
):
    return await service.update_product_type(session, pt_id, body, user.id)


@router.delete("/{pt_id}", status_code=204)
async def delete_product_type(
    pt_id: int,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(CAN_MANAGE),
):
    await service.delete_product_type(session, pt_id, user.id)
