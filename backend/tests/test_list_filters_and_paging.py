"""List filters, page sizes and complete paging (owner decisions 2026-12-09, ERP-DEV-012 and
ERP-DEV-015).

* Filters run on the backend; every filter given must match (AND); text matches
  case-insensitively anywhere (``%`` and ``_`` are literal); a To date includes that whole
  day; From after To is refused (422).
* Summary totals cover every row matching the search and filters, not only the page.
* Page sizes 50 / 200 / 500 / 1000 / 2000 (2001 is refused). Every list sorts with the id as
  the last key, so reading page after page (Download All) returns each matching row exactly
  once, also beyond 2000 rows.
"""
import uuid

import pytest
from sqlalchemy import text

from app.core.database import engine
from tests.test_dealer_ledger import _dealer
from tests.test_purchase_transaction_type import _create, _ctx, _h, _post, gm_line, payload, piece_line

pytestmark = pytest.mark.asyncio


async def _purchases(client, h, **params):
    r = await client.get("/api/purchases", headers=h, params={"page_size": 2000, **params})
    assert r.status_code == 200, r.text
    return r.json()


async def _set_dealer(dealer_id, **cols):
    sets = ", ".join(f"{k}=:{k}" for k in cols)
    async with engine.begin() as conn:
        await conn.execute(text(f"UPDATE dealers SET {sets} WHERE id=:i"), {**cols, "i": dealer_id})


# ------------------------------------------------------------------ Purchase List filters
async def test_purchase_filters_combine_with_and(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    tag = uuid.uuid4().hex[:6].upper()
    d1, d2 = await _dealer(client, h), await _dealer(client, h)
    await _set_dealer(d1, name=f"Filter Alpha {tag}", short_code=f"FA{tag}", contact_number=f"98{tag}11")
    await _set_dealer(d2, name=f"Filter Beta {tag}", short_code=f"FB{tag}", contact_number=f"98{tag}22")
    inv = f"INV-{tag}"
    a = await _post(client, h, (await _create(client, h, payload(
        c, [gm_line(c)], dealer_id=d1, invoice_no=f"{inv}-1", transaction_date="2026-06-10")))["id"])
    b = await _create(client, h, payload(c, [gm_line(c)], dealer_id=d1, invoice_no=f"{inv}-2",
                                         transaction_date="2026-06-11"))                # a draft
    e = await _post(client, h, (await _create(client, h, payload(
        c, [piece_line(c)], txn_adjust_type="Bill Value", dealer_id=d2, invoice_no=f"{inv}-3",
        transaction_date="2026-06-12")))["id"])

    ids = lambda body: sorted(x["id"] for x in body["items"])  # noqa: E731
    assert ids(await _purchases(client, h, invoice_no=inv.lower())) == sorted([a["id"], b["id"], e["id"]])
    assert ids(await _purchases(client, h, invoice_no=inv, dealer_name=f"alpha {tag}".lower())) == sorted([a["id"], b["id"]])
    assert ids(await _purchases(client, h, invoice_no=inv, short_code=f"fb{tag}".lower())) == [e["id"]]
    assert ids(await _purchases(client, h, invoice_no=inv, contact_number=f"{tag}22")) == [e["id"]]
    assert ids(await _purchases(client, h, invoice_no=inv, status="draft")) == [b["id"]]
    assert ids(await _purchases(client, h, receipt_no=a["receipt_no"].lower())) == [a["id"]]
    assert ids(await _purchases(client, h, invoice_no=inv, product_type_id=c["silver"])) == sorted([a["id"], b["id"], e["id"]])
    # AND: dealer Alpha AND Bill Value's dealer contact -> nothing.
    empty = await _purchases(client, h, invoice_no=inv, dealer_name=f"Alpha {tag}", contact_number=f"{tag}22")
    assert (empty["items"], empty["total"], empty["summary"]["count"]) == ([], 0, 0)
    # The old parameter names still work.
    assert ids(await _purchases(client, h, f_invoice_no=inv, f_status="posted")) == sorted([a["id"], e["id"]])
    # The searchable Dealer filter (owner 2026-12-22) filters by the dealer's id.
    assert ids(await _purchases(client, h, invoice_no=inv, dealer_id=d2)) == [e["id"]]
    assert ids(await _purchases(client, h, invoice_no=inv, dealer_id=d1)) == sorted([a["id"], b["id"]])
    dl = (await client.get("/api/dealers", headers=h, params={"dealer_id": d1, "page_size": 50})).json()
    assert [x["id"] for x in dl["items"]] == [d1] and dl["total"] == 1


async def test_purchase_date_range_is_inclusive_and_validated(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    inv = f"DATE-{uuid.uuid4().hex[:6]}"
    rows = [await _create(client, h, payload(c, [gm_line(c)], invoice_no=f"{inv}-{d}", transaction_date=d))
            for d in ("2026-07-01", "2026-07-02", "2026-07-03")]
    body = await _purchases(client, h, invoice_no=inv, date_from="2026-07-02", date_to="2026-07-03")
    assert sorted(x["id"] for x in body["items"]) == [rows[1]["id"], rows[2]["id"]]   # the To day is included
    one_day = await _purchases(client, h, invoice_no=inv, date_from="2026-07-02", date_to="2026-07-02")
    assert [x["id"] for x in one_day["items"]] == [rows[1]["id"]]
    r = await client.get("/api/purchases", headers=h, params={"date_from": "2026-07-03", "date_to": "2026-07-01"})
    assert r.status_code == 422 and r.json()["code"] == "validation_error" and "after To date" in r.json()["message"]
    r = await client.get("/api/purchases", headers=h, params={"date_from": "07/01/2026"})
    assert r.status_code == 422


async def test_wildcards_are_matched_literally(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    tag = uuid.uuid4().hex[:6]
    pct = await _create(client, h, payload(c, [gm_line(c)], invoice_no=f"W{tag}%X"))
    await _create(client, h, payload(c, [gm_line(c)], invoice_no=f"W{tag}AX"))
    assert [x["id"] for x in (await _purchases(client, h, invoice_no=f"W{tag}%"))["items"]] == [pct["id"]]
    assert (await _purchases(client, h, invoice_no=f"W{tag}_X"))["total"] == 0


async def test_purchase_totals_cover_every_filtered_row_not_the_page(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    dealer = await _dealer(client, h)
    tag = uuid.uuid4().hex[:6].upper()
    await _set_dealer(dealer, name=f"Totals Dealer {tag}")
    for i in range(3):
        await _post(client, h, (await _create(client, h, payload(c, [gm_line(c)], dealer_id=dealer)))["id"])
    cancelled = await _post(client, h, (await _create(client, h, payload(c, [gm_line(c)], dealer_id=dealer)))["id"])
    r = await client.post(f"/api/purchases/{cancelled['id']}/cancel", headers=h, json={"reason": "Returned"})
    assert r.status_code == 200
    r = await client.get("/api/purchases", headers=h, params={"dealer_name": f"Totals Dealer {tag}", "page_size": 2})
    body = r.json()
    assert (body["total"], len(body["items"])) == (4, 2)                 # cancelled stays listed
    s = body["summary"]
    assert s["count"] == 3                                                # ... but is not totalled
    assert (s["gross_wt"], s["pure_wt"]) == ("30.000", "27.750")         # 3 x 10 g, 3 x 9.250 g


# ------------------------------------------------------------------ page sizes and paging
@pytest.mark.parametrize("url", ["/api/purchases", "/api/inventory", "/api/dealers", "/api/customers"])
async def test_page_sizes_up_to_2000(client, admin_token, url):
    h = _h(admin_token)
    for size in (50, 200, 500, 1000, 2000):
        r = await client.get(url, headers=h, params={"page_size": size})
        assert r.status_code == 200 and r.json()["page_size"] == size, (url, size, r.text)
    for bad in (0, 2001):
        assert (await client.get(url, headers=h, params={"page_size": bad})).status_code == 422


async def test_reading_every_page_returns_each_row_once_beyond_2000(client, admin_token):
    """2,105 purchases sharing one Transaction Date (the default sort key): pages of 2000
    and of 1000 return them all, each once; first, middle and last pages are as expected."""
    h = _h(admin_token)
    c = await _ctx(client, h)
    tag = f"BULK{uuid.uuid4().hex[:6].upper()}"
    template = await _create(client, h, payload(c, [gm_line(c)], invoice_no=f"{tag}-T", transaction_date="2026-09-09"))
    async with engine.begin() as conn:
        cols = [r[1] for r in (await conn.execute(text("PRAGMA table_info(purchases)"))).all()
                if r[1] not in ("id", "invoice_no")]
        col_list = ", ".join(cols)
        await conn.execute(text(
            f"WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM n WHERE i < 2104) "
            f"INSERT INTO purchases (invoice_no, {col_list}) "
            f"SELECT :tag || '-' || printf('%04d', n.i), {col_list} FROM purchases, n WHERE purchases.id = :t"),
            {"tag": tag, "t": template["id"]})
    expected = 2105

    async def read_all(size, **sort):
        seen, page = [], 1
        while True:
            body = (await client.get("/api/purchases", headers=h, params={
                "invoice_no": tag, "page": page, "page_size": size, **sort})).json()
            assert body["total"] == expected
            seen += [x["id"] for x in body["items"]]
            if page * size >= body["total"]:
                return seen, body
            page += 1

    for size, sort in ((2000, {}), (1000, {"sort_by": "invoice_no", "sort_dir": "asc"}),
                       (1000, {"sort_by": "transaction_date", "sort_dir": "asc"})):
        ids, last = await read_all(size, **sort)
        assert len(ids) == expected and len(set(ids)) == expected, (size, sort)
        assert len(last["items"]) == expected % size
    # first / middle / last page sizes at 1000 per page
    sizes = [len((await client.get("/api/purchases", headers=h, params={
        "invoice_no": tag, "page": p, "page_size": 1000})).json()["items"]) for p in (1, 2, 3, 4)]
    assert sizes == [1000, 1000, 105, 0]


async def test_list_endpoints_still_need_read_permission(client):
    for url in ("/api/purchases", "/api/inventory", "/api/dealers", "/api/customers"):
        assert (await client.get(url, params={"page_size": 2000})).status_code == 401


# ------------------------------------------------------------------ other lists
async def test_dealer_city_and_status_filters(client, admin_token):
    h = _h(admin_token)
    tag = uuid.uuid4().hex[:6].upper()
    a, b = await _dealer(client, h), await _dealer(client, h)
    await _set_dealer(a, name=f"City {tag} A", district=f"Ranga {tag}", taluk="")
    await _set_dealer(b, name=f"City {tag} B", district="", taluk=f"ranga {tag}", is_active=0)
    found = lambda **p: client.get("/api/dealers", headers=h, params={"name": f"City {tag}", **p})  # noqa: E731
    assert sorted(x["id"] for x in (await found(city=f"RANGA {tag}")).json()["items"]) == sorted([a, b])
    assert [x["id"] for x in (await found(city=f"Ranga {tag}", active="false")).json()["items"]] == [b]
    assert [x["id"] for x in (await found(active="true")).json()["items"]] == [a]
    r = await client.get("/api/dealers", headers=h, params={"date_from": "2026-05-02", "date_to": "2026-05-01"})
    assert r.status_code == 422


async def test_customer_city_filter(client, admin_token):
    h = _h(admin_token)
    tag = uuid.uuid4().hex[:6].upper()
    async with engine.begin() as conn:
        for i, city in enumerate((f"Hyd {tag}", f"Vizag {tag}")):
            cols = [r for r in (await conn.execute(text("PRAGMA table_info(customers)"))).all()]
            values = {"code": f"C{tag}{i}", "name": f"Cust {tag} {i}", "mobile": f"90{tag}{i}", "city": city,
                      "is_deleted": 0, "is_active": 1, "is_chit_customer": 0}
            for _, name, typ, notnull, default, pk in cols:
                if name in values or pk or not notnull or default is not None:
                    continue
                values[name] = 0 if any(k in (typ or "").upper() for k in ("INT", "NUM", "BOOL")) else (
                    "2026-05-01 10:00:00" if "DATETIME" in (typ or "").upper() else "")
            await conn.execute(text(f"INSERT INTO customers ({', '.join(values)}) VALUES "
                                    f"({', '.join(':' + k for k in values)})"), values)
    r = await client.get("/api/customers", headers=h, params={"f_city": f"hyd {tag}".lower()})
    assert [x["name"] for x in r.json()["items"]] == [f"Cust {tag} 0"]
    r = await client.get("/api/customers", headers=h, params={"f_name": f"Cust {tag}", "active": "false"})
    assert r.json()["items"] == []


async def test_inventory_filters_and_statuses(client, admin_token):
    """Receipt No (current and earlier), Category / Subcategory / Section / Product Type,
    Status "all"; the summary matches the filtered rows."""
    from tests.test_purchase_transaction_type import _post as post
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await post(client, h, (await _create(client, h, payload(c, [piece_line(c, pcs=2)],
                                                                 txn_adjust_type="Bill Value")))["id"])
    line = p["items"][0]
    r = await client.post("/api/inventory/tag", headers={**h, "Idempotency-Key": uuid.uuid4().hex}, json={
        "receipt_no": p["receipt_no"], "purchase_item_id": line["id"], "quantity": 2, "sale_price": "500"})
    assert r.status_code == 201, r.text
    async with engine.begin() as conn:
        await conn.execute(text("UPDATE purchases SET original_receipt_no=:o WHERE id=:i"),
                           {"o": f"M9999RMO{p['id']:04d}", "i": p["id"]})
    for params in ({"f_receipt_no": p["receipt_no"]}, {"f_receipt_no": f"m9999rmo{p['id']:04d}"},
                   {"f_receipt_no": p["receipt_no"], "category_id": c["cat"], "subcategory_id": c["sub"],
                    "section_id": c["section"], "product_type_id": c["silver"]}):
        body = (await client.get("/api/inventory", headers=h, params=params)).json()
        assert body["total"] == 2 and body["summary"]["count"] == 2, (params, body)
    other = (await client.get("/api/inventory", headers=h, params={
        "f_receipt_no": p["receipt_no"], "category_id": c["cat"] + 100000})).json()
    assert (other["total"], other["summary"]["count"]) == (0, 0)
    assert (await client.get("/api/inventory", headers=h, params={
        "f_receipt_no": p["receipt_no"], "status": "all"})).json()["total"] == 2
    assert (await client.get("/api/inventory", headers=h, params={
        "f_receipt_no": p["receipt_no"], "status": "voided"})).json()["total"] == 0
    # The searchable Dealer filter (owner 2026-12-22): by the purchase's dealer id.
    assert (await client.get("/api/inventory", headers=h, params={
        "f_receipt_no": p["receipt_no"], "dealer_id": p["dealer"]["id"]})).json()["total"] == 2
    assert (await client.get("/api/inventory", headers=h, params={
        "f_receipt_no": p["receipt_no"], "dealer_id": p["dealer"]["id"] + 100000})).json()["total"] == 0
    # "sold" is a real status since Sales Stage 3; an unknown one is still refused.
    assert (await client.get("/api/inventory", headers=h, params={"status": "sold"})).status_code == 200
    assert (await client.get("/api/inventory", headers=h, params={"status": "lost"})).status_code == 422
