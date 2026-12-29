"""The load test (docs/SERVER.md §6): both instances at work at the same time, with three years of made-up records.

    python deploy/load/load.py base  <web address>              a few real records through the API, for fill.py
    python deploy/load/load.py bills <web address> <number>     some more bills, one after another
    python deploy/load/load.py work  <main> <second> [seconds]  counter work in both, then the measured limits; ends with an error
                                                                when one is missed

It uses the helpers of the backend tests, so it runs with PYTHONPATH=backend. DATABASE_URL names the database of the instance (base)."""
import asyncio
import json
import os
import ssl
import sys
import time
from collections import defaultdict

import httpx

PEOPLE, PAUSE = 5, 20                         # people at the counter of each instance; seconds between two bills of one person
REPORTS = ("/reports/sales", "/reports/purchases", "/reports/profit-loss", "/reports/day-book", "/reports/customer-outstanding",
           "/reports/stock", "/reports/employee-sales", "/dashboard/summary")
SEARCHES = ("/sales?page=1&page_size=50", "/sales?search=L1234&page=1&page_size=50", "/customers?search=L77&page=1&page_size=50",
            "/inventory?page=1&page_size=50", "/inventory?search=L2&page=1&page_size=50", "/purchases?page=1&page_size=50")
# What must be reached (owner's design of 2026-12-28): the 95th of 100, in seconds
LIMITS = {"bill": 1.0, "search": 1.0, "report": 10.0, "one pdf": 10.0, "3 pdfs": 10.0}


def new_names() -> None:
    """The helpers count their made-up names from 0; the names of an earlier run are taken."""
    from tests import _unique
    from itertools import count
    start = int(time.time()) % 900_000
    for length in range(3, 13):
        _unique._counters[length, _unique.HEX] = count(start % 16 ** length)


def browser(address: str) -> httpx.AsyncClient:
    ca = os.environ.get("LOAD_CA")
    return httpx.AsyncClient(base_url=address, timeout=60, headers={"origin": address},
                             verify=ssl.create_default_context(cafile=ca) if ca else True)


async def login(c: httpx.AsyncClient) -> dict:
    r = await c.post("/api/auth/login", data={"username": os.environ["LOAD_USER"], "password": os.environ["LOAD_PASSWORD"]})
    r.raise_for_status()
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


async def base(address: str) -> None:
    from tests import _employee, _metal_stock, _product_data
    from tests._branch_records import make
    await _product_data.ensure()                  # a new ERP has no product master data
    await _employee.ensure()
    await _metal_stock.ensure()
    async with browser(address) as c:
        h = await login(c)
        for n in range(6):
            await make(c, h)
            print("records", n + 1, flush=True)


class Times:
    def __init__(self) -> None:
        self.all: dict[tuple[str, str], list[float]] = defaultdict(list)
        self.errors: list[str] = []
        self.paths: dict[str, list[float]] = defaultdict(list)

    async def of(self, where: str, what: str, request) -> httpx.Response | None:
        began = time.perf_counter()
        try:
            r = await request
        except httpx.HTTPError as exc:
            self.errors.append(f"{where} {what}: {exc!r}")
            return None
        self.all[where, what].append(time.perf_counter() - began)
        self.paths[str(r.request.url.raw_path.decode()).removeprefix("/api").split("&date")[0].split("?date")[0]].append(time.perf_counter() - began)
        if what == "one pdf" and r.status_code < 400 and r.json()["state"] != "ok":
            self.errors.append(f"{where} pdf: {r.text[:300]}")
        if r.status_code >= 400:
            self.errors.append(f"{where} {what}: {r.status_code} {r.text[:200]}")
        return r


def at_95(values: list[float]) -> float:
    return sorted(values)[max(0, -(-len(values) * 95 // 100) - 1)]


async def pieces(c, h, url: str, n: int) -> tuple[int, list[int]]:
    """A customer and n pieces in stock, ready to be sold."""
    from tests.test_purchase_returns import _purchase, _tag_gm
    from tests.test_dealer_ledger import _dealer
    from tests.test_purchase_transaction_type import _ctx, gm_line
    ctx = await _ctx(c, h)
    p = await _purchase(c, h, ctx, await _dealer(c, h), [gm_line(ctx, pcs=n, gross=str(6 * n))])
    ids = await _tag_gm(c, h, p, [6] * n)
    customer = (await c.get("/api/customers", params={"page": 1, "page_size": 1}, headers=h)).json()["items"][0]["id"]
    return customer, ids


async def counter(t: Times, where: str, c, h, bodies: list[dict], until: float, first: float) -> None:
    from tests.test_sales import _key
    await asyncio.sleep(first)
    while time.time() < until and bodies:
        await t.of(where, "bill", c.post("/api/sales", headers={**h, "Idempotency-Key": _key()}, json=bodies.pop()))
        for path in SEARCHES[:2]:
            await t.of(where, "search", c.get(f"/api{path}", headers=h))
        await asyncio.sleep(PAUSE - 2)


async def look_up(t: Times, where: str, c, h, until: float) -> None:
    n = 0
    while time.time() < until:
        await t.of(where, "search", c.get(f"/api{SEARCHES[n % len(SEARCHES)]}", headers=h))
        n += 1
        await asyncio.sleep(1)


async def reports(t: Times, where: str, c, h, until: float) -> None:
    n = 0
    today = time.strftime("%Y-%m-%d")
    year = {"date_from": f"{int(today[:4]) - 1}{today[4:]}", "date_to": today}
    while time.time() < until:
        await t.of(where, "report", c.get(f"/api{REPORTS[n % len(REPORTS)]}", params=year, headers=h))
        n += 1
        await asyncio.sleep(1)


async def pdfs(t: Times, where: str, c, h, until: float) -> None:
    """Three invoices at once: the printer makes one at a time, so the third is ready when three in a row are. The time is of all three."""
    while time.time() < until:
        began = time.perf_counter()
        for _ in range(3):
            await t.of(where, "one pdf", c.post("/api/whatsapp/settings/pdf-check", headers=h))
        t.all[where, "3 pdfs"].append(time.perf_counter() - began)
        await asyncio.sleep(15)


async def instance(t: Times, where: str, address: str, seconds: int) -> None:
    from tests.test_sales import bill
    async with browser(address) as c:
        h = await login(c)
        need = PEOPLE * (seconds // (PAUSE - 2) + 2)
        customer, ids = await pieces(c, h, address, need)
        bodies = [bill(customer, [i], employee_id=int(os.environ.get("LOAD_EMPLOYEE", "1"))) for i in ids]
        until = time.time() + seconds
        await asyncio.gather(*(counter(t, where, c, h, bodies, until, n * PAUSE / PEOPLE) for n in range(PEOPLE)),
                             look_up(t, where, c, h, until), reports(t, where, c, h, until), pdfs(t, where, c, h, until))


async def bills(address: str, number: int) -> None:
    from tests.test_sales import _key, bill
    new_names()
    async with browser(address) as c:
        h = await login(c)
        customer, ids = await pieces(c, h, address, number)
        for i in ids:
            r = await c.post("/api/sales", headers={**h, "Idempotency-Key": _key()},
                             json=bill(customer, [i], employee_id=int(os.environ.get("LOAD_EMPLOYEE", "1"))))
            r.raise_for_status()
            print("bill", r.json()["bill_no"])


async def work(main: str, second: str, seconds: int) -> int:
    new_names()
    alone, both = Times(), Times()
    await instance(alone, "main alone", main, max(40, seconds // 3))
    await asyncio.gather(instance(both, "main", main, seconds), instance(both, "second", second, seconds))
    missed = alone.errors + both.errors
    print(f"{'':12}{'':8}{'count':>6}{'middle':>9}{'95 of 100':>11}{'limit':>7}")
    for (where, what), values in sorted({**alone.all, **both.all}.items()):
        worst = at_95(values)
        print(f"{where:12}{what:8}{len(values):>6}{sorted(values)[len(values) // 2]:>9.2f}{worst:>11.2f}{LIMITS[what]:>7.1f}")
        if where != "main alone" and worst > LIMITS[what]:
            missed.append(f"{where}, {what}: {worst:.2f} s instead of {LIMITS[what]}")
    print("The slowest requests while both work (middle, 95 of 100):")
    for path, values in sorted(both.paths.items(), key=lambda p: -at_95(p[1]))[:12]:
        print(f"  {sorted(values)[len(values) // 2]:6.2f}{at_95(values):7.2f}  {path}")
    for what in ("bill", "search"):
        a, b = (sum(v) / len(v) for v in (alone.all["main alone", what], both.all["main", what]))
        print(f"Main while Second is busy, {what}: {100 * (b / a - 1):+.0f} %")
    print(json.dumps({"errors": len(alone.errors) + len(both.errors)}))
    print("\n".join(missed[:20]) or "Every limit was kept.")
    return len(missed)


if __name__ == "__main__":
    if sys.argv[1] == "base":
        asyncio.run(base(sys.argv[2]))
    elif sys.argv[1] == "bills":
        asyncio.run(bills(sys.argv[2], int(sys.argv[3])))
    else:
        sys.exit(1 if asyncio.run(work(sys.argv[2], sys.argv[3], int(sys.argv[4]) if len(sys.argv) > 4 else 120)) else 0)
