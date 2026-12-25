"""Settings → GST: registration, code and rate reference, missing details, imported documents (GST Phase 1A)."""
import datetime as dt

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import get_current_user, require_permission
from app.common.dates import business_today
from app.common.gst_states import STATES
from app.core.database import get_session
from app.modules.gst import imports, service
from app.modules.gst.models import GstRate, ImportRecord
from app.modules.gst.schemas import (
    ComparisonRow,
    ImportOut,
    ImportStatusIn,
    MissingOut,
    RateEdit,
    RateIn,
    RateOut,
    RegistrationIn,
    RegistrationOut,
)
from app.rbac.models import User

router = APIRouter(prefix="/gst", tags=["gst"])
READ = require_permission("gst:read")
CHANGE = require_permission("gst:settings")


@router.get("/states", response_model=dict[str, str])
async def states(_: User = Depends(get_current_user)):
    return STATES


@router.get("/registrations", response_model=list[RegistrationOut])
async def list_registrations(session: AsyncSession = Depends(get_session), _: User = Depends(READ)):
    return await service.registrations(session)


@router.post("/registrations", response_model=list[RegistrationOut], status_code=201)
async def add_registration(body: RegistrationIn, session: AsyncSession = Depends(get_session), user: User = Depends(CHANGE)):
    await service.add_registration(session, body, user.id)
    return await service.registrations(session)


@router.put("/registrations/{row_id}", response_model=list[RegistrationOut])
async def correct_registration(row_id: int, body: RegistrationIn, session: AsyncSession = Depends(get_session),
                               user: User = Depends(CHANGE)):
    await service.correct_registration(session, row_id, body, user.id)
    return await service.registrations(session)


@router.get("/rates", response_model=list[RateOut])
async def list_rates(session: AsyncSession = Depends(get_session), _: User = Depends(require_permission("product_meta:read"))) -> list[GstRate]:
    return await service.rates(session)


@router.post("/rates", response_model=RateOut, status_code=201)
async def add_rate(body: RateIn, session: AsyncSession = Depends(get_session), user: User = Depends(CHANGE)) -> GstRate:
    return await service.add_rate(session, body, user.id)


@router.put("/rates/{row_id}", response_model=RateOut)
async def edit_rate(row_id: int, body: RateEdit, session: AsyncSession = Depends(get_session), user: User = Depends(CHANGE)) -> GstRate:
    return await service.edit_rate(session, row_id, body, user.id)


@router.get("/comparison", response_model=list[ComparisonRow])
async def comparison(on: dt.date | None = None, session: AsyncSession = Depends(get_session), _: User = Depends(READ)):
    return await service.comparison(session, on or business_today())


@router.get("/missing", response_model=MissingOut)
async def missing(session: AsyncSession = Depends(get_session), _: User = Depends(READ)):
    return await service.missing(session)


@router.get("/imports", response_model=list[ImportOut])
async def list_imports(status: str | None = None, session: AsyncSession = Depends(get_session), _: User = Depends(READ)) -> list[ImportRecord]:
    return await imports.listing(session, status)


@router.put("/imports/{record_id}", response_model=ImportOut)
async def set_import_status(record_id: int, body: ImportStatusIn, session: AsyncSession = Depends(get_session),
                            user: User = Depends(CHANGE)) -> ImportRecord:
    return await imports.set_status(session, record_id, body.gst_status, body.reason, user.id)
