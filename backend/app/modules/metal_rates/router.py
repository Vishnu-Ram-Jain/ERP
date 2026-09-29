"""Silver rate endpoints."""
import datetime as dt

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import require_permission
from app.common.crud import soft_delete_row
from app.core.database import get_session
from app.modules.metal_rates import service
from app.modules.metal_rates.models import Purity
from app.modules.metal_rates.schemas import (
    DailyRateRow,
    PurityIn,
    PurityListOut,
    RateGroupOut,
    RateHistoryRow,
    SetDailyRatesIn,
)
from app.rbac.models import User

router = APIRouter(prefix="/metal-rates", tags=["metal-rates"])

READ = require_permission("metal_rate:read", "metal_rate:manage")
MANAGE = require_permission("metal_rate:manage")
META_READ = require_permission("product_meta:read", "metal_rate:read")
META_MANAGE = require_permission("product_meta:manage")


@router.get("/groups", response_model=list[RateGroupOut])
async def get_groups(
    session: AsyncSession = Depends(get_session), _: User = Depends(READ)
):
    return await service.get_purities_grouped(session)


@router.get("/daily", response_model=list[DailyRateRow])
async def get_daily(
    date: dt.date | None = Query(default=None, description="Defaults to today"),
    session: AsyncSession = Depends(get_session),
    _: User = Depends(READ),
):
    return await service.get_daily_rates(session, date or dt.date.today())


@router.get("/live", response_model=list[DailyRateRow])
async def get_live(
    session: AsyncSession = Depends(get_session), _: User = Depends(READ)
):
    """Today's rates, for the dashboard live widget."""
    return await service.get_daily_rates(session, dt.date.today())


@router.put("/daily", response_model=list[DailyRateRow])
async def set_daily(
    body: SetDailyRatesIn,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(MANAGE),
):
    return await service.set_daily_rates(session, body.rate_date, body.rates, user.id)


@router.get("/purities", response_model=list[PurityListOut])
async def list_purities(
    session: AsyncSession = Depends(get_session), _: User = Depends(META_READ)
):
    return await service.list_purities(session)


@router.post("/purities", response_model=PurityListOut, status_code=201)
async def create_purity(
    body: PurityIn,
    session: AsyncSession = Depends(get_session),
    _: User = Depends(META_MANAGE),
):
    return await service.create_purity(
        session, body.product_type_id, body.value, body.label
    )


@router.put("/purities/{purity_id}", response_model=PurityListOut)
async def update_purity(
    purity_id: int,
    body: PurityIn,
    session: AsyncSession = Depends(get_session),
    _: User = Depends(META_MANAGE),
):
    return await service.update_purity(
        session, purity_id, body.product_type_id, body.value, body.label, body.is_active
    )


@router.delete("/purities/{purity_id}", status_code=204)
async def delete_purity(
    purity_id: int,
    session: AsyncSession = Depends(get_session),
    _: User = Depends(META_MANAGE),
):
    await soft_delete_row(session, Purity, purity_id)


@router.get("/history", response_model=list[RateHistoryRow])
async def get_history(
    purity_id: int = Query(...),
    date_from: dt.date | None = Query(default=None),
    date_to: dt.date | None = Query(default=None),
    session: AsyncSession = Depends(get_session),
    _: User = Depends(READ),
):
    return await service.get_history(session, purity_id, date_from, date_to)
