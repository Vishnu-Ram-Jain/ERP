"""``lock_row`` on PostgreSQL is a real row lock: the same row waits, another row does not.

The race tests of each module prove that its operations take the lock. This file proves what the lock
itself does. On SQLite the same call locks the whole database, so these tests run on PostgreSQL only.
"""
import asyncio

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError

from app.common.locking import lock_row
from app.core.database import AsyncSessionLocal, engine
from app.modules.dealers.models import Dealer
from app.modules.inventory.models import Product
from app.modules.purchases.models import Purchase
from tests.test_purchase_lifecycle import _h, _posted, _tag

pytestmark = [
    pytest.mark.asyncio,
    pytest.mark.skipif(engine.dialect.name != "postgresql", reason="needs PostgreSQL row locks: set TEST_POSTGRES_URL"),
]


async def _two_rows(client, h, model) -> tuple[int, int]:
    if model in (Purchase, Product):
        for _ in range(2):
            await _tag(client, h, await _posted(client, h), 0, 1)
    async with AsyncSessionLocal() as s:
        a, b = (await s.execute(select(model.id).order_by(model.id.desc()).limit(2))).scalars()
    return a, b


@pytest.mark.parametrize("model", [Purchase, Product, Dealer])
async def test_the_same_row_waits_and_another_row_does_not(client, admin_token, model):
    a, b = await _two_rows(client, _h(admin_token), model)
    async with AsyncSessionLocal() as first, AsyncSessionLocal() as second:
        await lock_row(first, model, a)
        await second.execute(text("SET LOCAL lock_timeout = '300ms'"))
        await lock_row(second, model, b)                          # another row: at once
        with pytest.raises(DBAPIError, match="lock timeout"):
            await lock_row(second, model, a)
        await second.rollback()
        await first.commit()
        await second.execute(text("SET LOCAL lock_timeout = '300ms'"))
        await lock_row(second, model, a)                          # free again after the commit
        await second.rollback()


async def test_a_waiting_request_reads_what_the_first_one_committed(client, admin_token):
    """The reason for locking before reading: the second transaction sees the first one's change."""
    a, _ = await _two_rows(client, _h(admin_token), Dealer)
    async with AsyncSessionLocal() as first, AsyncSessionLocal() as second:
        before = (await first.execute(select(Dealer.name).where(Dealer.id == a))).scalar_one()
        await lock_row(first, Dealer, a)
        await first.execute(text("UPDATE dealers SET name = :n WHERE id = :i"), {"n": before + " changed", "i": a})

        async def lock_then_read():
            await lock_row(second, Dealer, a)
            return (await second.execute(select(Dealer.name).where(Dealer.id == a))).scalar_one()

        waiting = asyncio.create_task(lock_then_read())
        await asyncio.sleep(0.4)
        assert not waiting.done()
        async with AsyncSessionLocal() as watch:                  # PostgreSQL itself reports the wait
            assert (await watch.execute(text(
                "SELECT count(*) FROM pg_stat_activity WHERE datname = current_database() "
                "AND wait_event_type = 'Lock'"))).scalar_one() == 1
        await first.commit()
        assert await asyncio.wait_for(waiting, 10) == before + " changed"
        await second.execute(text("UPDATE dealers SET name = :n WHERE id = :i"), {"n": before, "i": a})
        await second.commit()
