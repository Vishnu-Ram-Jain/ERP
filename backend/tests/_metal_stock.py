"""Shop Metal Stock of the throw-away test database (ERP-DEV-087). The upgrade inserts the stock
row on a real database, the setup with a new branch; ``conftest._prepare_db`` fills it once per session,
with an adjustment of ``SEED_G`` pure grams so that tests paying metal to
dealers (which a Pay with insufficient stock refuses) keep their own scenarios. The opening stock
is left unset for the Shop Metal Stock tests. Tests read the balance and check differences."""
import datetime as dt
from decimal import Decimal

from sqlalchemy import select

from tests import _clock

SEED_G = Decimal("100000.000")


async def ensure() -> None:
    from app.common.dates import business_today
    from app.core.database import AsyncSessionLocal
    from app.modules.metal_stock.models import ADJUSTMENT, ShopMetalMovement, ShopMetalStock
    async with AsyncSessionLocal() as s:
        now = _clock.now().replace(microsecond=0) - dt.timedelta(seconds=1)
        row = (await s.execute(select(ShopMetalStock))).scalar_one()                  # made by the setup with its branch
        row.activated_at, row.balance = now, SEED_G
        s.add(ShopMetalMovement(movement_date=business_today(), source_type=ADJUSTMENT, reference="Test seed",
                                pure_wt=SEED_G, balance_after=SEED_G, reason="Test database metal stock"))
        await s.commit()
