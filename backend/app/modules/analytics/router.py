"""Business analytics endpoints (ERP-DEV-098): read-only. docs/ANALYTICS_MODULE.md."""
import datetime as dt

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import require_permission
from app.core.database import get_session
from app.modules.analytics import forecast, insights, trends
from app.modules.analytics.schemas import Forecast, Insights, Trends
from app.rbac.models import User

router = APIRouter(prefix="/analytics", tags=["analytics"])


@router.get("/trends", response_model=Trends)
async def get_trends(
    date_from: dt.date = Query(..., description="First day of the period"),
    date_to: dt.date = Query(..., description="Last day of the period, at most today"),
    basis: str = Query("custom", description="How the previous period is chosen: week, month, fy or custom"),
    refresh: bool = Query(False, description="Recalculate now instead of using figures up to 5 minutes old"),
    session: AsyncSession = Depends(get_session),
    user: User = Depends(require_permission("sale:read", "purchase:read", "inventory:read")),
):
    """Business Trends. Sections the user may not read are null. Nothing is written."""
    return await trends.get_trends(session, set(user.effective_permission_codes), date_from, date_to, basis, refresh)


@router.get("/forecast", response_model=Forecast)
async def get_forecast(
    refresh: bool = Query(False, description="Recalculate now instead of using figures up to 5 minutes old"),
    session: AsyncSession = Depends(get_session),
    user: User = Depends(require_permission("sale:read")),
):
    """Forecast & Suggestions, as of yesterday. The stock outlook needs inventory:read. Nothing is written."""
    return await forecast.get_forecast(session, set(user.effective_permission_codes), refresh)


@router.get("/insights", response_model=Insights)
async def get_insights(
    refresh: bool = Query(False),
    session: AsyncSession = Depends(get_session),
    user: User = Depends(require_permission("sale:read")),
) -> Insights:
    """Suggestions (Going well / Needs attention), ANALYTICS_MODULE §9. Each response holds only what the
    user's own permissions allow (filtered on the server from one shared result)."""
    return await insights.get_insights(session, set(user.effective_permission_codes), refresh)
