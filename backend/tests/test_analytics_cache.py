"""Business analytics: the process-local analytics cache with single-flight (ERP-DEV-098 Phase 5;
docs/ANALYTICS_MODULE.md §6.2). No database."""
import asyncio

import pytest

from app.modules.analytics import cache as cache_module
from app.modules.analytics.cache import TTLCache


def _slow(value, gate: asyncio.Event | None = None, calls: list | None = None):
    async def compute():
        if calls is not None:
            calls.append(value)
        if gate is not None:
            await gate.wait()
        else:
            await asyncio.sleep(0.02)
        return value
    return compute


async def test_identical_simultaneous_requests_share_one_computation():
    c = TTLCache(300)
    calls = []
    out = await asyncio.gather(*(c.get("k", _slow("v", calls=calls)) for _ in range(5)))
    assert out == ["v"] * 5 and calls == ["v"] and c.computations == 1


async def test_a_result_is_reused_until_it_expires(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(cache_module, "_now", lambda: now[0])
    c = TTLCache(300)
    assert await c.get("k", _slow(1)) == 1
    now[0] += 299
    assert await c.get("k", _slow(2)) == 1                   # within 5 minutes: reused
    now[0] += 2
    assert await c.get("k", _slow(3)) == 3                   # expired: computed again
    assert c.computations == 2


async def test_different_keys_are_separate():
    c = TTLCache(300)
    assert (await c.get("a", _slow(1)), await c.get("b", _slow(2))) == (1, 2)


async def test_refresh_computes_again_and_replaces_the_result():
    c = TTLCache(300)
    await c.get("k", _slow("old"))
    assert await c.get("k", _slow("new"), refresh=True) == "new"
    assert await c.get("k", _slow("unused")) == "new" and c.computations == 2


async def test_refresh_never_reuses_a_computation_that_started_before_it():
    c = TTLCache(300)
    gate = asyncio.Event()
    older = asyncio.create_task(c.get("k", _slow("older", gate)))
    await asyncio.sleep(0)
    fresh = await c.get("k", _slow("fresh"), refresh=True)  # does not wait for the older computation
    assert fresh == "fresh" and not older.done()
    gate.set()
    assert await older == "older"
    # The older computation finished last but does not replace the newer result.
    assert await c.get("k", _slow("unused")) == "fresh" and c.computations == 2


async def test_ordinary_requests_during_a_refresh_wait_for_it():
    c = TTLCache(300)
    await c.get("k", _slow("old"))
    gate = asyncio.Event()
    refresh = asyncio.create_task(c.get("k", _slow("new", gate), refresh=True))
    await asyncio.sleep(0)
    assert await c.get("k", _slow("unused")) == "old"        # a kept result is still served meanwhile
    c.clear()
    waiter = asyncio.create_task(c.get("k", _slow("unused")))
    await asyncio.sleep(0)
    gate.set()
    assert (await refresh, await waiter) == ("new", "new") and c.computations == 2


async def test_a_failure_is_shared_and_not_kept():
    c = TTLCache(300)
    gate = asyncio.Event()

    async def fail():
        await gate.wait()
        raise ValueError("not reconciled")

    a = asyncio.create_task(c.get("k", fail))
    await asyncio.sleep(0)
    b = asyncio.create_task(c.get("k", _slow("unused")))
    await asyncio.sleep(0)
    gate.set()
    for t in (a, b):
        with pytest.raises(ValueError):
            await t
    assert c.computations == 1 and len(c) == 0
    assert await c.get("k", _slow("ok")) == "ok"             # the next request computes again


async def test_when_the_computing_request_is_cancelled_a_waiting_request_computes_itself():
    c = TTLCache(300)
    gate = asyncio.Event()
    first = asyncio.create_task(c.get("k", _slow("first", gate)))
    await asyncio.sleep(0)
    second = asyncio.create_task(c.get("k", _slow("second")))
    await asyncio.sleep(0)
    first.cancel()
    assert await second == "second"
    with pytest.raises(asyncio.CancelledError):
        await first
    assert c.computations == 2


async def test_a_cancelled_waiter_does_not_stop_the_computation():
    c = TTLCache(300)
    gate = asyncio.Event()
    first = asyncio.create_task(c.get("k", _slow("v", gate)))
    await asyncio.sleep(0)
    waiter = asyncio.create_task(c.get("k", _slow("unused")))
    await asyncio.sleep(0)
    waiter.cancel()
    gate.set()
    assert await first == "v" and c.computations == 1


async def test_the_oldest_entry_is_dropped_at_the_limit():
    c = TTLCache(300, max_entries=2)
    for k in "abc":
        await c.get(k, _slow(k))
    assert len(c) == 2
    assert await c.get("a", _slow("again")) == "again"       # "a" was dropped
