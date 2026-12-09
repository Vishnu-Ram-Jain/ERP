"""Dashboard endpoint (Phase 3, item 12): read-only."""
import datetime as dt

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import get_current_user
from app.core.database import get_session
from app.modules.dashboard import service
from app.modules.dashboard.schemas import DashboardSummary
from app.rbac.models import User

router = APIRouter(prefix="/dashboard", tags=["dashboard"])


@router.get("/summary", response_model=DashboardSummary)
async def get_summary(
    date_from: dt.date = Query(..., description="First day of the period (purchase date / inward date)"),
    date_to: dt.date = Query(..., description="Last day of the period, at most today"),
    session: AsyncSession = Depends(get_session),
    user: User = Depends(get_current_user),
):
    """Sections the user may not read are null. Nothing is written."""
    return await service.get_summary(session, set(user.effective_permission_codes), date_from, date_to)
