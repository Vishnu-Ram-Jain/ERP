"""Geo endpoints: pincode -> state/district lookup."""
from fastapi import APIRouter, Depends, Path
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import get_current_user
from app.common.gst_states import STATES, code_of
from app.core.database import get_session
from app.modules.geo import service

router = APIRouter(prefix="/geo", tags=["geo"])


class PincodeResult(BaseModel):
    pincode: str
    state: str
    district: str
    areas: list[str] = []


@router.get("/pincode/{pincode}", response_model=PincodeResult)
async def pincode_lookup(
    pincode: str = Path(..., min_length=6, max_length=6),
    session: AsyncSession = Depends(get_session),
    _=Depends(get_current_user),
):
    entry = await service.lookup_pincode(session, pincode)
    return PincodeResult(
        pincode=entry.pincode,
        state=STATES.get(code_of(entry.state) or "", entry.state),      # as the drop-down of States writes it
        district=entry.district,
        areas=entry.areas or [],
    )
