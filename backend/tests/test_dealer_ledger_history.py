"""Dealer Details -> Transactions: the dealer ledger history (read-only).

Running balances always come from the complete ledger (opening + every earlier entry), whatever
the type filter, search or page; the latest unfiltered closing equals ledger.balance()."""
import datetime as dt
from decimal import Decimal

from sqlalchemy import event, text, update

from app.common.dates import business_today
from app.core.database import engine
from app.modules.dealers.ledger import DealerLedgerEntry
from tests.test_dealer_ledger import _balance
from tests.test_dealer_transactions import _save
from tests.test_inventory_edit import _user
from tests.test_purchase_returns import _cancel, _one, _purchase, _setup, _tag_gm, tagged, untagged
from tests.test_purchase_transaction_type import gm_line
from tests.test_sales import bill, saved, weight_pieces

D = Decimal


async def _history(client, h, dealer, status=200, **params):
    r = await client.get(f"/api/dealers/{dealer}/ledger", headers=h, params={"page_size": 2000, **params})
    assert r.status_code == status, r.text
    return r.json()


def _signed(row):
    return D(row["value"]), D(row["metal"])


async def _scenario(client, admin_token):
    """Opening 500 Cr / 2 g; purchase 20 g line; return posted and cancelled; a second return
    with a Value agreement; a Dealer Transaction; a dealer sale bill."""
    h, c, dealer = await _setup(client, admin_token, credit_value="500", credit_metal="2")
    p = await _purchase(client, h, c, dealer, [gm_line(c, pcs=3)])
    a, _b = await _tag_gm(client, h, p, ["3", "3"])
    await _save(client, h, dealer, [{"target": "purchase", "purchase_id": p["id"], "value_by_money": "40"}],
                direction="pay", payments=[{"mode": "Cash", "amount": "40", "reference": ""}])
    r1 = await _one(client, h, dealer, [tagged(a)], method="pure")
    await _cancel(client, h, r1)
    await _one(client, h, dealer, [untagged(p["items"][0]["id"], 1, "4")], method="value")
    (piece,) = await weight_pieces(client, h, c)
    await saved(client, h, bill(dealer, [piece], party="dealer", payments=[{"mode": "Cash", "amount": "100"}]))
    return h, c, dealer, p


async def test_history_lists_every_movement_with_exact_running_balances(client, admin_token):
    h, _c, dealer, p = await _scenario(client, admin_token)
    out = await _history(client, h, dealer)
    rows = out["items"]
    assert (out["opening_value"], out["opening_metal"]) == ("500.00", "2.000")
    assert (out["brought_forward_value"], out["brought_forward_metal"]) == ("500.00", "2.000")
    assert {r["source_type"] for r in rows} == {"purchase", "purchase_return", "dealer_txn", "sale"}
    assert [r["id"] for r in rows] == sorted(r["id"] for r in rows)                 # posting order
    run_v, run_m = D("500"), D("2")
    for r in rows:                                                               # running = opening + Σ earlier
        v, m = _signed(r)
        run_v, run_m = run_v + v, run_m + m
        assert (D(r["running_value"]), D(r["running_metal"])) == (run_v, run_m), r
    current = await _balance(client, h, dealer)
    assert (out["closing_value"], out["closing_metal"]) == current == (out["current_value"], out["current_metal"])
    assert (rows[-1]["running_value"], rows[-1]["running_metal"]) == current
    # Totals: Dr and Cr of the rows shown, as positive numbers; b/f + Cr - Dr = closing.
    assert D(out["brought_forward_value"]) + D(out["credit_value"]) - D(out["debit_value"]) == D(out["closing_value"])
    assert D(out["brought_forward_metal"]) + D(out["credit_metal"]) - D(out["debit_metal"]) == D(out["closing_metal"])
    # Labels, links and reversals.
    labels = {(r["source_label"], r["operation_label"]) for r in rows}
    assert ("Purchase", "Purchase posted") in labels
    assert ("Purchase Return", "Return note posted") in labels
    assert ("Purchase Return", "Reversal (return note cancelled)") in labels
    assert ("Dealer Transaction", "Dealer Transaction posted") in labels
    assert any(src == "Sale" for src, _ in labels)
    reversals = [r for r in rows if r["operation"] == "pr_cancel_rev"]
    by_id = {r["id"]: r for r in rows}
    assert reversals and all(_signed(by_id[r["reverses_id"]]) == tuple(-x for x in _signed(r)) for r in reversals)
    assert next(r for r in rows if r["source_type"] == "purchase")["source_id"] == p["id"]
    assert all(r["actor_name"] for r in rows)
    assert all(r["posting_date"] == business_today().isoformat() for r in rows)


async def test_filters_and_pages_never_change_running_balances(client, admin_token):
    h, _c, dealer, p = await _scenario(client, admin_token)
    full = {r["id"]: r for r in (await _history(client, h, dealer))["items"]}
    only = await _history(client, h, dealer, source_type="purchase_return")
    assert only["items"] and all(r["source_type"] == "purchase_return" for r in only["items"])
    for r in only["items"]:                                       # the complete ledger's balances
        assert (r["running_value"], r["running_metal"]) == (full[r["id"]]["running_value"], full[r["id"]]["running_metal"])
    debit = sum((-D(r["value"]) for r in only["items"] if D(r["value"]) < 0), D(0))
    assert D(only["debit_value"]) == debit and only["total"] == len(only["items"])
    assert only["closing_value"] == only["current_value"]          # closing ignores the type filter
    # Pages of one row each give the same rows and balances, in the same order.
    paged = []
    for page in range(1, len(full) + 1):
        out = await _history(client, h, dealer, page=page, page_size=1)
        assert out["total"] == len(full)
        paged += out["items"]
    assert [(r["id"], r["running_value"], r["running_metal"]) for r in paged] == \
           [(r["id"], r["running_value"], r["running_metal"]) for r in full.values()]
    # Search: document number or narration.
    found = await _history(client, h, dealer, search=p["receipt_no"].lower())
    assert found["items"] and all(p["receipt_no"] in (r["source_ref"] + r["narration"]) for r in found["items"])


async def test_posting_date_period_brought_forward_and_historical_closing(client, admin_token):
    """Entries posted on earlier days give a brought-forward balance and a period closing that
    need not equal today's Current Balance; a transaction date differing from the posting date
    is reported as such."""
    h, _c, dealer, _p = await _scenario(client, admin_token)
    rows = (await _history(client, h, dealer))["items"]
    today = business_today()
    early, mid = rows[:2], rows[2:4]
    async with engine.begin() as conn:                 # as if posted 10 and 5 days ago (UTC noon)
        for group, days in ((early, 10), (mid, 5)):
            when = dt.datetime.combine(today - dt.timedelta(days=days), dt.time(6, 30))
            await conn.execute(update(DealerLedgerEntry).where(DealerLedgerEntry.id.in_([r["id"] for r in group]))
                               .values(created_at=when))
    frm, to = today - dt.timedelta(days=6), today - dt.timedelta(days=1)
    out = await _history(client, h, dealer, date_from=frm.isoformat(), date_to=to.isoformat())
    assert [r["id"] for r in out["items"]] == [r["id"] for r in mid]
    bf = (D("500") + sum((D(r["value"]) for r in early), D(0)), D("2") + sum((D(r["metal"]) for r in early), D(0)))
    assert (D(out["brought_forward_value"]), D(out["brought_forward_metal"])) == bf
    assert (out["closing_value"], out["closing_metal"]) == (mid[-1]["running_value"], mid[-1]["running_metal"])
    assert (out["current_value"], out["current_metal"]) == await _balance(client, h, dealer)
    assert all(r["posting_date"] == (today - dt.timedelta(days=5)).isoformat() for r in out["items"])
    assert all(r["transaction_date"] == today.isoformat() for r in out["items"])   # differs from posting
    assert (await _history(client, h, dealer, date_to=(today - dt.timedelta(days=20)).isoformat()))["items"] == []
    # A document type with the period: rows narrow, but brought forward, closing and the
    # running balances still count every entry of the complete ledger.
    for source in {r["source_type"] for r in mid}:
        typed = await _history(client, h, dealer, date_from=frm.isoformat(), date_to=to.isoformat(), source_type=source)
        assert [r["id"] for r in typed["items"]] == [r["id"] for r in mid if r["source_type"] == source]
        assert [(r["running_value"], r["running_metal"]) for r in typed["items"]] == \
               [(r["running_value"], r["running_metal"]) for r in mid if r["source_type"] == source]
        assert (typed["brought_forward_value"], typed["closing_value"], typed["closing_metal"]) == \
               (out["brought_forward_value"], out["closing_value"], out["closing_metal"])


async def test_refusals_and_permission(client, admin_token):
    h, _c, dealer = await _setup(client, admin_token)
    r = await _history(client, h, dealer, status=422, date_from="2026-12-10", date_to="2026-12-01")
    assert "after To date" in r["message"]
    assert (await _history(client, h, dealer, status=422, source_type="journal"))["code"] == "validation_error"
    assert (await _history(client, h, 999999, status=404))["code"] == "not_found"
    clerk = await _user(client, h, ["purchase:read"])
    assert (await _history(client, clerk, dealer, status=403))["code"] == "permission_denied"
    reader = await _user(client, h, ["dealer:read"])
    out = await _history(client, reader, dealer)
    assert (out["total"], out["closing_value"]) == (0, "0.00")


async def test_query_count_does_not_grow_with_the_ledger(client, admin_token):
    h, c, dealer = await _setup(client, admin_token)
    p = await _purchase(client, h, c, dealer)
    (a, b) = await _tag_gm(client, h, p, ["5", "5"])
    counts = []
    counting = [False]

    def count(*_args, **_kw):
        if counting[0]:
            counts[-1] += 1

    event.listen(engine.sync_engine, "before_cursor_execute", count)
    try:
        for more in (None, b):
            if more:
                await _one(client, h, dealer, [tagged(more)], method="pure")
                await _one(client, h, dealer, [tagged(a)], method="gross")
            counts.append(0)
            counting[0] = True
            await _history(client, h, dealer)
            counting[0] = False
    finally:
        event.remove(engine.sync_engine, "before_cursor_execute", count)
    assert counts[0] == counts[1], counts


async def test_purchases_with_no_ledger_posting_are_information_rows(client, admin_token):
    """Owner 2026-12-17: Cash and Carry, cancelled and historical purchases are listed with no
    balance effect: no ledger entry, no Dr / Cr, running balances, totals and closing unchanged."""
    from tests.test_purchase_transaction_type import _create_paid, _post, payload
    h, c, dealer = await _setup(client, admin_token, credit_value="500")
    credit = await _purchase(client, h, c, dealer)

    async def cash_and_carry():
        return await _post(client, h, (await _create_paid(client, h, payload(
            c, [gm_line(c)], dealer_id=dealer, business_model="Cash and Carry")))["id"])

    cc = await cash_and_carry()
    cancelled = await cash_and_carry()
    r = await client.post(f"/api/purchases/{cancelled['id']}/cancel", headers=h, json={"reason": "Entered twice"})
    assert r.status_code == 200, r.text
    old = await cash_and_carry()
    async with engine.begin() as conn:                      # as a purchase posted before the ledger
        await conn.execute(text("UPDATE purchase_payments SET is_deleted=true WHERE purchase_id=:i"), {"i": old["id"]})
        await conn.execute(text("UPDATE purchases SET calc_version=NULL, bill_value_by='Net Weight & Value', "
                                "business_model='Credit' WHERE id=:i"), {"i": old["id"]})
    out = await _history(client, h, dealer)
    rows = out["items"]
    info = {r["source_id"]: r for r in rows if r["kind"] == "info"}
    assert set(info) == {cc["id"], cancelled["id"], old["id"]}
    assert info[cc["id"]]["operation_label"] == "Cash and Carry purchase (paid at purchase)"
    assert info[cancelled["id"]]["operation_label"].startswith("Cancelled · Cash and Carry")
    assert info[old["id"]]["operation_label"].startswith("Historical purchase")
    assert D(info[cc["id"]]["info_paid"]) == D(info[cc["id"]]["info_amount"]) > 0
    assert info[old["id"]]["info_paid"] == "0.00"
    for r in info.values():
        assert (r["value"], r["metal"], r["id"], r["narration"]) == ("0.00", "0.000", None, "No balance effect")
        assert r["source_ref"] and r["key"] == f"P{r['source_id']}"
    # Each information row carries the running balance of the row before it.
    for prev, row in zip(rows, rows[1:]):
        if row["kind"] == "info":
            assert (row["running_value"], row["running_metal"]) == (prev["running_value"], prev["running_metal"])
    assert rows.index(next(r for r in rows if r["source_id"] == credit["id"] and r["kind"] == "ledger")) \
        < rows.index(info[cc["id"]])                                            # posting order
    ledger_rows = [r for r in rows if r["kind"] == "ledger"]
    assert D(out["credit_value"]) == sum((D(r["value"]) for r in ledger_rows if D(r["value"]) > 0), D(0))
    assert D(out["debit_value"]) == sum((-D(r["value"]) for r in ledger_rows if D(r["value"]) < 0), D(0))
    assert (out["closing_value"], out["closing_metal"]) == (out["current_value"], out["current_metal"]) \
        == await _balance(client, h, dealer)
    assert out["total"] == len(rows) == len(ledger_rows) + 3
    async with engine.connect() as conn:                    # nothing was posted for them
        n = (await conn.execute(text("SELECT count(*) FROM dealer_ledger_entries WHERE source_type='purchase' "
                                     "AND source_id IN (:a, :b, :c)"),
                                {"a": cc["id"], "b": cancelled["id"], "c": old["id"]})).scalar_one()
    assert n == 0
    # Filters: the Purchase type and a search on the Purchase ID include them; others do not.
    typed = await _history(client, h, dealer, source_type="purchase")
    assert {r["source_id"] for r in typed["items"] if r["kind"] == "info"} == set(info)
    assert all(r["kind"] == "ledger" for r in (await _history(client, h, dealer, source_type="dealer_txn"))["items"])
    found = await _history(client, h, dealer, search=cc["receipt_no"])
    assert [r["key"] for r in found["items"]] == [f"P{cc['id']}"]
    assert (found["debit_value"], found["credit_value"]) == ("0.00", "0.00")
