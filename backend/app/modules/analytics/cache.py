"""Business analytics (ERP-DEV-098): the analytics caches, with single-flight (ANALYTICS_MODULE §6.2).

A result is kept for ``seconds`` (5 minutes). Identical requests that arrive while it is being computed
wait for that one computation instead of each starting their own. A Refresh always starts a new
computation (it never reuses one that started before it) and replaces the kept result; ordinary
requests that arrive meanwhile wait for the newest computation. A computation that fails is not kept:
every request waiting for it gets the same error. If the request computing it is cancelled (the browser
left), the requests waiting for it compute again.

PROCESS-LOCAL: the results and the single-flight live in the memory of one API process. Several API
processes would each compute and keep their own; a restart empties them. Nothing is shared across
processes. Plumbing only: what is computed is the caller's, unchanged."""
import asyncio
import time
from collections.abc import Awaitable, Callable, Hashable
from typing import Generic, TypeVar

T = TypeVar("T")
_now = time.monotonic          # the clock (a test replaces this, not time.monotonic, which asyncio uses)


class TTLCache(Generic[T]):
    def __init__(self, seconds: float, max_entries: int = 128) -> None:
        self.seconds = seconds
        self.max_entries = max_entries
        self._entries: dict[Hashable, tuple[float, int, T]] = {}     # key → (expires, computation number, value)
        self._flights: dict[Hashable, asyncio.Future] = {}           # key → the newest computation running
        self._seq = 0
        self.computations = 0                                        # how many computations ran (tests)

    def clear(self) -> None:
        self._entries.clear()

    def __len__(self) -> int:
        return len(self._entries)

    async def get(self, key: Hashable, compute: Callable[[], Awaitable[T]], refresh: bool = False) -> T:
        while True:
            if not refresh:
                hit = self._entries.get(key)
                if hit and hit[0] > _now():
                    return hit[2]
                running = self._flights.get(key)
                if running is not None:
                    try:
                        return await asyncio.shield(running)
                    except asyncio.CancelledError:
                        if running.cancelled():      # the computing request was cancelled, not this one
                            continue
                        raise
            return await self._run(key, compute)

    async def _run(self, key: Hashable, compute: Callable[[], Awaitable[T]]) -> T:
        self._seq += 1
        seq = self._seq
        flight = asyncio.get_running_loop().create_future()
        self._flights[key] = flight
        self.computations += 1
        try:
            value = await compute()
        except BaseException as exc:
            if self._flights.get(key) is flight:
                del self._flights[key]
            if isinstance(exc, Exception):
                flight.set_exception(exc)
                flight.exception()                   # retrieved here: no "never retrieved" warning without waiters
            else:
                flight.cancel()
            raise
        kept = self._entries.get(key)
        if kept is None or kept[1] < seq:            # an older computation never replaces a newer result
            if key not in self._entries and len(self._entries) >= self.max_entries:
                self._entries.pop(min(self._entries, key=lambda k: self._entries[k][0]))
            self._entries[key] = (_now() + self.seconds, seq, value)
        if self._flights.get(key) is flight:
            del self._flights[key]
        flight.set_result(value)
        return value
