"""Old Silver Process, Melting and Shop Metal Stock (ERP-DEV-087, owner-approved 2026-12-17).

* Exchange old silver: Awaiting Processing -> Processing Pending -> Processed; a cancelled entry
  releases its items; one active process per item.
* Melting: the confirmed recovered pure weight (Gross basis) enters the Shop Metal Stock; a
  cancellation after Process reverses it only while the stock stays non-negative.
* Old Silver Receipt: retagging with the exact allocation of the exchange value, partial tagging,
  closing remainder; cancellation only while nothing is tagged; never a Purchase Return.
* Shop Metal Stock: opening once, audited adjustments, never negative; Dealer Transactions move
  the metal physically paid / received (post-activation only), atomically with the ledger.

The test database's stock starts with a seeded adjustment (``tests/_metal_stock.py``); every
check reads the balance and compares differences.
"""
import uuid
from decimal import Decimal

import pytest
from sqlalchemy import text

from app.modules.inventory.numbering import is_valid_tag_number
from app.core.database import engine
from app.modules.inventory.costing import allocate
from tests.test_dealer_ledger import _dealer
from tests.test_dealer_transactions import URL as DT_URL
from tests.test_dealer_transactions import _save, cash, metal, opening
from tests.test_inventory_edit import _user
from tests.test_purchase_transaction_type import _ctx, _h
from tests.test_sales import bill, cancel, customer, exchange_row, saved, weight_pieces
from tests.test_sales_stage4 import summary

pytestmark = pytest.mark.asyncio
D = Decimal
OS = "/api/old-silver"
METAL = "/api/shop-metal"


def _key(p="os"):
    return f"{p}-{uuid.uuid4().hex}"


async def _balance(client, h) -> Decimal:
    r = await client.get(METAL, headers=h)
    assert r.status_code == 200, r.text
    return D(r.json()["balance"])


async def _movements(source_type, source_id):
    async with engine.connect() as conn:
        rows = (await conn.execute(text(
            "SELECT id, pure_wt, reverses_id, balance_after FROM shop_metal_movements "
            "WHERE source_type=:t AND source_id=:i ORDER BY id"), {"t": source_type, "i": source_id})).all()
    return [(D(str(r.pure_wt)).quantize(D("0.001")), r.reverses_id) for r in rows]


async def _count(table):
    async with engine.connect() as conn:
        return (await conn.execute(text(f"SELECT COUNT(*) FROM {table}"))).scalar_one()


async def _exchange_bill(client, h, c, rows):
    """A bill whose exchange rows ``rows`` are old silver to process; returns (bill, item ids)."""
    [piece] = await weight_pieces(client, h, c, 1)
    b = await saved(client, h, bill(await customer(client, h), [piece], exchange=rows))
    async with engine.connect() as conn:
        ids = [r[0] for r in (await conn.execute(text(
            "SELECT id FROM old_silver_items WHERE sale_id=:s ORDER BY line_no"), {"s": b["id"]})).all()]
    return b, ids


async def _items(client, h, ids):
    r = await client.get(f"{OS}/items", headers=h, params={"page_size": 200, "search": ""})
    assert r.status_code == 200, r.text
    rows = {x["id"]: x for x in r.json()["items"]}
    return [rows.get(i) for i in ids]


async def _entry(client, h, kind, ids, status=201, key=None):
    r = await client.post(f"{OS}/{kind}", headers={**h, "Idempotency-Key": key or _key()}, json={"item_ids": ids})
    assert r.status_code == status, r.text
    return r.json()


async def _tag(client, h, c, batch, line, weights, status=201):
    items = [{"gross_wt": str(w), "sale_mc": "10", "category_id": c["cat"], "subcategory_id": c["sub"],
              "section_id": c["section"]} for w in weights]
    r = await client.post(f"{OS}/receipts/{batch['id']}/lines/{line['id']}/tag",
                          headers={**h, "Idempotency-Key": _key("tag")}, json={"items": items})
    assert r.status_code == status, r.text
    return r.json()


async def _detail(client, h, batch_id):
    r = await client.get(f"{OS}/batches/{batch_id}", headers=h)
    assert r.status_code == 200, r.text
    return r.json()


async def _cancel(client, h, batch_id, status=200):
    r = await client.post(f"{OS}/batches/{batch_id}/cancel", headers=h, json={"reason": "Entered by mistake"})
    assert r.status_code == status, r.text
    return r.json()


# ------------------------------------------------------------------ statuses and uniqueness
async def test_statuses_uniqueness_release_and_bill_guard(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    b, (x1, x2) = await _exchange_bill(client, h, c, [exchange_row(), exchange_row(gross_wt="5", less_wt="0")])
    assert [i["process_status"] for i in await _items(client, h, [x1, x2])] == ["awaiting", "awaiting"]
    m = await _entry(client, h, "melting", [x1])
    assert m["status"] == "pending" and m["batch_no"].startswith("ML")
    assert [i["process_status"] for i in await _items(client, h, [x1, x2])] == ["pending", "awaiting"]
    # One active process per item: neither a second melting nor a receipt may take it.
    r = await _entry(client, h, "receipts", [x1, x2], status=422)
    assert "already being processed" in r["message"]
    # The bill cannot be cancelled while its old silver is being processed (existing safeguard).
    r = await cancel(client, h, b["id"], settlement="refund", items_returned=True, old_silver_returned=True)
    assert r.status_code in (409, 422), r.text
    # Cancelling the entry releases the item: it can be processed again; history is kept.
    await _cancel(client, h, m["id"])
    assert [i["process_status"] for i in await _items(client, h, [x1, x2])] == ["awaiting", "awaiting"]
    again = await _entry(client, h, "receipts", [x1, x2])
    assert again["status"] == "open" and again["batch_no"].startswith("OS")
    assert (await _detail(client, h, m["id"]))["lines"][0]["is_active"] is False


async def test_create_is_idempotent(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    _b, [x] = await _exchange_bill(client, h, c, [exchange_row()])
    key = _key()
    one = await _entry(client, h, "melting", [x], key=key)
    r = await client.post(f"{OS}/melting", headers={**h, "Idempotency-Key": key}, json={"item_ids": [x]})
    assert r.status_code == 200 and r.json()["id"] == one["id"]


# ------------------------------------------------------------------ melting
async def test_melting_adds_recovered_pure_and_cancel_reverses_it(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    _b, (x1, x2) = await _exchange_bill(client, h, c, [exchange_row(), exchange_row(gross_wt="5", less_wt="0")])
    m = await _entry(client, h, "melting", [x1, x2])
    assert m["gross_wt"] == "15.000"
    before = await _balance(client, h)
    r = await client.post(f"{OS}/melting/{m['id']}/process", headers=h, json={"melting_pct": "77.5"})
    assert r.status_code == 200, r.text
    done = r.json()
    # Gross basis: 15 x 77.5 % = 11.625 g pure; loss shown in grams.
    assert (done["status"], done["recovered_pure_wt"], done["melting_pct"], done["loss_wt"]) == \
        ("processed", "11.625", "77.500", "3.375")
    assert await _balance(client, h) == before + D("11.625")
    assert [i["process_status"] for i in await _items(client, h, [x1, x2])] == ["processed", "processed"]
    r = await client.post(f"{OS}/melting/{m['id']}/process", headers=h, json={"melting_pct": "70"})
    assert r.status_code == 409
    # Cancel after Process: the stock reversal is allowed (it stays non-negative); items released.
    await _cancel(client, h, m["id"])
    assert await _balance(client, h) == before
    assert await _movements("melting", m["id"]) == [(D("11.625"), None), (D("-11.625"), (await _first("melting", m["id"])))]
    assert [i["process_status"] for i in await _items(client, h, [x1, x2])] == ["awaiting", "awaiting"]


async def _first(source, sid):
    async with engine.connect() as conn:
        return (await conn.execute(text("SELECT MIN(id) FROM shop_metal_movements WHERE source_type=:t "
                                        "AND source_id=:i"), {"t": source, "i": sid})).scalar_one()


async def test_recovered_pure_is_authoritative_and_cancel_refused_when_stock_used(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    _b, [x] = await _exchange_bill(client, h, c, [exchange_row(gross_wt="12", less_wt="0")])
    m = await _entry(client, h, "melting", [x])
    r = await client.post(f"{OS}/melting/{m['id']}/process", headers=h, json={"recovered_pure_wt": "12.001"})
    assert r.status_code == 422 and "cannot be more than the Gross Wt" in r.json()["message"]
    r = await client.post(f"{OS}/melting/{m['id']}/process", headers=h,
                          json={"recovered_pure_wt": "9.250", "melting_pct": "10"})
    done = r.json()
    assert (done["recovered_pure_wt"], done["melting_pct"], done["loss_wt"]) == ("9.250", "77.083", "2.750")
    # The recovered metal is used (stock reduced below it): the cancellation is refused, nothing changes.
    bal = await _balance(client, h)
    r = await client.post(f"{METAL}/adjustments", headers=h, json={
        "direction": "reduce", "pure_wt": str(bal - D("5")), "reason": "Test: metal sent for refining"})
    assert r.status_code == 201, r.text
    n = await _count("shop_metal_movements")
    r = await client.post(f"{OS}/batches/{m['id']}/cancel", headers=h, json={"reason": "Entered by mistake"})
    assert r.status_code == 409 and "already left the Shop Metal Stock" in r.json()["message"]
    assert await _count("shop_metal_movements") == n and (await _detail(client, h, m["id"]))["status"] == "processed"
    r = await client.post(f"{METAL}/adjustments", headers=h, json={
        "direction": "add", "pure_wt": str(bal - D("5")), "reason": "Test: restore the stock"})
    assert r.status_code == 201, r.text


# ------------------------------------------------------------------ Old Silver Receipt
async def test_receipt_tagging_uses_exact_allocation_and_blocks_cancel_and_return(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    _b, [x] = await _exchange_bill(client, h, c, [exchange_row(less_wt="0")])
    rc = await _entry(client, h, "receipts", [x])
    value = D(rc["value"])
    [line] = rc["lines"]
    assert line["gross_wt"] == "10.000"
    first = await _tag(client, h, c, rc, line, ["3.333"])
    assert first["line"]["pending_wt"] == "6.667" and first["batch_status"] == "open"
    assert [i["process_status"] for i in await _items(client, h, [x])] == ["pending"]
    r = await _tag(client, h, c, rc, line, ["6.668"], status=409)
    assert "Only 6.667 g" in r["message"]
    second = await _tag(client, h, c, rc, line, ["6.667"])
    assert second["batch_status"] == "completed"
    values = [D(p["purchase_value"]) for p in second["line"]["pieces"]]
    assert values == allocate(value, D("10"), [D("3.333"), D("6.667")]) and sum(values) == value
    assert [i["process_status"] for i in await _items(client, h, [x])] == ["processed"]
    # The pieces have no purchase and no dealer; their receipt is the Old Silver Receipt.
    tags = [p["tag_number"] for p in second["line"]["pieces"]]
    assert len(set(tags)) == 2 and all(is_valid_tag_number(t) for t in tags)     # the shop-wide 8-digit counter
    tag = tags[0]
    piece = (await client.get(f"/api/inventory/{second['line']['pieces'][0]['id']}", headers=h)).json()
    assert piece["receipt_number"] == rc["batch_no"] and piece.get("dealer_id") is None
    # The screens show "Exchange" in place of the dealer (owner 2026-12-20).
    assert piece["dealer"] is None and piece["old_silver_line_id"] == line["id"]
    stock = (await client.get("/api/reports/stock", headers=h, params={"search": tag})).json()
    assert [r["dealer"] for r in stock["rows"]] == ["Exchange"]
    assert [g["label"] for g in stock["groups"]["dealer"]] == ["Exchange"]
    # Never a Purchase Return.
    r = await client.get("/api/purchase-returns/piece", headers=h, params={"tag": tag})
    assert r.status_code == 422 and "exchange old silver" in r.json()["message"]
    # Tagged: the receipt cannot be cancelled.
    r = await client.post(f"{OS}/batches/{rc['id']}/cancel", headers=h, json={"reason": "Entered by mistake"})
    assert r.status_code == 409 and "tagged piece" in r.json()["message"]


async def test_receipt_close_shares_the_exact_remainder_and_void_reopens(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    _b, [x] = await _exchange_bill(client, h, c, [exchange_row(less_wt="0")])
    rc = await _entry(client, h, "receipts", [x])
    value = D(rc["value"])
    [line] = rc["lines"]
    r = await client.post(f"{OS}/receipts/{rc['id']}/lines/{line['id']}/close", headers=h,
                          json={"reason": "Polishing loss"})
    assert r.status_code == 422      # nothing tagged yet
    tagged = await _tag(client, h, c, rc, line, ["4.1", "2.9"])
    partial = [D(p["purchase_value"]) for p in tagged["line"]["pieces"]]
    assert partial == allocate(value, D("10"), [D("4.1"), D("2.9")]) and sum(partial) < value
    r = await client.post(f"{OS}/receipts/{rc['id']}/lines/{line['id']}/close", headers=h,
                          json={"reason": "Polishing loss"})
    assert r.status_code == 200, r.text
    closed = r.json()
    [ln] = closed["lines"]
    assert closed["status"] == "completed" and ln["closed"] and ln["pending_wt"] == "0"
    assert sum(D(p["purchase_value"]) for p in ln["pieces"]) == value
    # Voiding a piece of a closed line: the other piece takes the whole value; still completed.
    r = await client.delete(f"/api/inventory/{ln['pieces'][0]['id']}", headers=h,
                            params={"reason": "Wrong weight entered"})
    assert r.status_code in (200, 204), r.text
    after = await _detail(client, h, rc["id"])
    assert [D(p["purchase_value"]) for p in after["lines"][0]["pieces"]] == [value]


async def test_void_on_an_open_line_reopens_the_receipt(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    _b, [x] = await _exchange_bill(client, h, c, [exchange_row(less_wt="0")])
    rc = await _entry(client, h, "receipts", [x])
    [line] = rc["lines"]
    done = await _tag(client, h, c, rc, line, ["10"])
    assert done["batch_status"] == "completed"
    r = await client.delete(f"/api/inventory/{done['created'][0]['id']}", headers=h,
                            params={"reason": "Tagged by mistake"})
    assert r.status_code in (200, 204), r.text
    again = await _detail(client, h, rc["id"])
    assert again["status"] == "open" and again["lines"][0]["pending_wt"] == "10.000"
    assert [i["process_status"] for i in await _items(client, h, [x])] == ["pending"]
    # Nothing live is tagged: the receipt can now be cancelled and the item processed again.
    await _cancel(client, h, rc["id"])
    assert [i["process_status"] for i in await _items(client, h, [x])] == ["awaiting"]


# ------------------------------------------------------------------ Shop Metal Stock and dealers
async def test_dealer_metal_moves_the_stock_atomically(client, admin_token):
    h = _h(admin_token)
    dealer = await _dealer(client, h, credit_metal="10", debit_metal="0")
    start = await _balance(client, h)
    t = await _save(client, h, dealer, [opening(metal_by_metal="2")], metals=[metal("2.002", "99.9")])
    # 2.002 g at 99.9 % = 2.000 g pure paid out.
    assert await _balance(client, h) == start - D("2.000")
    # Remark only: no metal movement.
    r = await client.put(f"{DT_URL}/{t['id']}", headers=h, json={
        "version": 1, "allocations": [opening(metal_by_metal="2")], "payments": [],
        "metals": [metal("2.002", "99.9")], "remark": "note", "reason": "Add a remark"})
    assert r.status_code == 200, r.text
    assert await _movements("dealer_transaction", t["id"]) == [(D("-2.000"), None)]
    # Metal changed: reversal + the new row.
    r = await client.put(f"{DT_URL}/{t['id']}", headers=h, json={
        "version": 2, "allocations": [opening(metal_by_metal="3")], "payments": [],
        "metals": [metal("3", "100")], "remark": "note", "reason": "Weighed again"})
    assert r.status_code == 200, r.text
    assert await _balance(client, h) == start - D("3.000")
    assert [m[0] for m in await _movements("dealer_transaction", t["id"])] == [D("-2.000"), D("2.000"), D("-3.000")]
    r = await client.post(f"{DT_URL}/{t['id']}/cancel", headers=h, json={"version": 3, "reason": "Paid in error"})
    assert r.status_code == 200, r.text
    assert await _balance(client, h) == start


async def test_pay_needing_more_than_the_stock_is_refused_and_writes_nothing(client, admin_token):
    h = _h(admin_token)
    bal = await _balance(client, h)
    dealer = await _dealer(client, h, credit_metal=str(bal + 10))
    n_mov, n_txn = await _count("shop_metal_movements"), await _count("dealer_transactions")
    over = bal + 1
    r = await _save(client, h, dealer, [opening(metal_by_metal=over)], metals=[metal(over, "100")], status=409)
    assert "Not enough metal" in r["message"]
    assert (await _count("shop_metal_movements"), await _count("dealer_transactions")) == (n_mov, n_txn)


async def test_unsafe_receive_cancel_is_refused(client, admin_token):
    h = _h(admin_token)
    dealer = await _dealer(client, h, debit_metal="5")
    t = await _save(client, h, dealer, [opening(metal_by_metal="5")], direction="receive", metals=[metal("5", "100")])
    bal = await _balance(client, h)
    r = await client.post(f"{METAL}/adjustments", headers=h, json={
        "direction": "reduce", "pure_wt": str(bal - D("1")), "reason": "Test: used for making"})
    assert r.status_code == 201, r.text
    r = await client.post(f"{DT_URL}/{t['id']}/cancel", headers=h, json={"version": 1, "reason": "Wrong dealer"})
    assert r.status_code == 409 and "already left the Shop Metal Stock" in r.json()["message"]
    assert (await client.get(f"{DT_URL}/{t['id']}", headers=h)).json()["status"] == "active"
    await client.post(f"{METAL}/adjustments", headers=h, json={
        "direction": "add", "pure_wt": str(bal - D("1")), "reason": "Test: restore the stock"})


async def test_historical_transaction_never_moves_metal(client, admin_token):
    h = _h(admin_token)
    dealer = await _dealer(client, h, credit_metal="10")
    t = await _save(client, h, dealer, [opening(metal_by_metal="1")], metals=[metal("1", "100")])
    # Make it a transaction created before tracking started.
    async with engine.begin() as conn:
        await conn.execute(text("DELETE FROM shop_metal_movements WHERE source_type='dealer_transaction' "
                                "AND source_id=:i"), {"i": t["id"]})
        await conn.execute(text("UPDATE shop_metal_stock SET balance = balance + 1"))
        await conn.execute(text("UPDATE dealer_transactions SET created_at='2026-01-01 00:00:00' WHERE id=:i"),
                           {"i": t["id"]})
    bal = await _balance(client, h)
    r = await client.put(f"{DT_URL}/{t['id']}", headers=h, json={
        "version": 1, "allocations": [opening(metal_by_metal="2")], "payments": [],
        "metals": [metal("2", "100")], "remark": "", "reason": "Weighed again"})
    assert r.status_code == 200, r.text
    r = await client.post(f"{DT_URL}/{t['id']}/cancel", headers=h, json={"version": 2, "reason": "Paid in error"})
    assert r.status_code == 200, r.text
    assert await _movements("dealer_transaction", t["id"]) == [] and await _balance(client, h) == bal


async def test_opening_once_adjustments_and_permissions(client, admin_token):
    h = _h(admin_token)
    r = await client.post(f"{METAL}/opening", headers=h, json={"pure_wt": "10", "reason": "x"})
    assert r.status_code == 422                     # reason required
    bal = await _balance(client, h)
    r = await client.post(f"{METAL}/opening", headers=h,
                          json={"gross_wt": "10", "purity_pct": "92.5", "reason": "Counted at activation"})
    assert r.status_code == 201, r.text
    assert (r.json()["pure_wt"], r.json()["gross_wt"]) == ("9.250", "10.000")
    assert await _balance(client, h) == bal + D("9.250")
    r = await client.post(f"{METAL}/opening", headers=h, json={"pure_wt": "1", "reason": "Counted again"})
    assert r.status_code == 409
    r = await client.post(f"{METAL}/adjustments", headers=h, json={
        "direction": "reduce", "pure_wt": str(bal + D("9.251")), "reason": "Too much"})
    assert r.status_code == 409 and await _balance(client, h) == bal + D("9.250")
    reader = await _user(client, h, ["shop_metal:read", "old_silver:read"])
    assert (await client.get(METAL, headers=reader)).status_code == 200
    r = await client.post(f"{METAL}/adjustments", headers=reader,
                          json={"direction": "add", "pure_wt": "1", "reason": "Not allowed"})
    assert r.status_code == 403
    assert (await client.post(f"{OS}/melting", headers={**reader, "Idempotency-Key": _key()},
                              json={"item_ids": [1]})).status_code == 403
    nobody = await _user(client, h, ["sale:read"])
    assert (await client.get(METAL, headers=nobody)).status_code == 403
    assert (await client.get(f"{OS}/items", headers=nobody)).status_code == 403
    # Exchange values are cost information.
    items = (await client.get(f"{OS}/items", headers=reader)).json()
    assert all(x["value"] is None for x in items["items"])


async def test_dashboard_shows_process_status_and_shop_metal(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    before = await summary(client, h)
    _b, (x1, x2) = await _exchange_bill(client, h, c, [exchange_row(), exchange_row(gross_wt="5", less_wt="0")])
    m = await _entry(client, h, "melting", [x1])
    await client.post(f"{OS}/melting/{m['id']}/process", headers=h, json={"recovered_pure_wt": "7"})
    after = await summary(client, h)
    rows = {r["status"]: r for r in after["exchange"]["process"]}
    old = {r["status"]: r for r in before["exchange"]["process"]}
    assert rows["processed"]["entries"] - old["processed"]["entries"] == 1
    assert rows["awaiting"]["entries"] - old["awaiting"]["entries"] == 1
    # Processing does not take the old silver out of the exchange taken in.
    assert after["exchange"]["entries"] - before["exchange"]["entries"] == 2
    assert D(after["shop_metal"]["melting_in"]) - D(before["shop_metal"]["melting_in"]) == D("7.000")
    assert D(after["shop_metal"]["balance"]) == await _balance(client, h)
    staff = await _user(client, h, ["sale:read"])
    assert (await summary(client, staff))["shop_metal"] is None
