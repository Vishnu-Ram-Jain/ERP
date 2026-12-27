"""HSN Code endpoints (Products). The list is the one of Settings → GST, where a code is added with its rate. Changing a code
needs ``gst:settings``; the rules are in ``service`` and ``correct``."""
from decimal import Decimal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import require_permission
from app.core.database import get_session
from app.modules.gst.schemas import Reason
from app.modules.hsn_codes import correct, service
from app.rbac.models import User

router = APIRouter(prefix="/hsn-codes", tags=["product-meta"])
READ = require_permission("product_meta:read")
CHANGE = require_permission("gst:settings")


class HsnOut(BaseModel):
    id: int
    hsn_code: str
    hsn_name: str                              # the description in Settings → GST
    unit_code: str
    gst_rate: Decimal | None                   # today's
    categories: list[str]
    is_active: bool
    note: str


class SwitchIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    is_active: bool
    reason: Reason


@router.get("", response_model=list[HsnOut])
async def list_hsn(session: AsyncSession = Depends(get_session), _=Depends(READ)):
    return await service.listing(session)


@router.put("/{item_id}", response_model=list[HsnOut])
async def switch_hsn(item_id: int, body: SwitchIn, session: AsyncSession = Depends(get_session), user: User = Depends(CHANGE)):
    """Switch a code nothing uses off, or on again."""
    await service.set_active(session, item_id, body.is_active, body.reason, user.id)
    return await service.listing(session)


@router.post("/{item_id}/change-preview", response_model=correct.ChangeOut)
async def preview_change(item_id: int, body: correct.ChangeIn, session: AsyncSession = Depends(get_session), _: User = Depends(CHANGE)):
    """What another code would change, and what would stay. Nothing is saved."""
    return await correct.preview(session, item_id, body)


@router.post("/{item_id}/change", response_model=correct.ChangeOut)
async def change_code(item_id: int, body: correct.ChangeConfirm, session: AsyncSession = Depends(get_session),
                      user: User = Depends(CHANGE)):
    return await correct.change(session, item_id, body, user.id)
