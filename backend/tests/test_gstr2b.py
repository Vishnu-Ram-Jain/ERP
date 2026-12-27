"""Upload a GSTR-2B and compare it with our records (GST Phase 2, section 4): what is refused, what is joined, what is only
suggested, and what a newer file changes. All suppliers and invoices are made up."""
import copy
import datetime as dt
import json
from decimal import Decimal

import pytest
import pytest_asyncio

from app.core.exceptions import ValidationError
from app.modules.itc import gstr2b_file
from tests.gst_credit import (CREDIT, D, G2B, act, check, compared, confirm, content, credit_of, expense, files, gst_bill, line,
                              states, supplier, upload)
from tests.gst_register import filing_clock  # noqa: F401
from tests.test_purchase_transaction_type import _h

DAY = dt.date(2027, 4, 5)
P = "2027-04"


@pytest.fixture
def h(admin_token):
    return _h(admin_token)


@pytest_asyncio.fixture
async def clock(filing_clock):  # noqa: F811
    return filing_clock


# ------------------------------------------------------------------ reading a file (no database)
def read(*parts):
    return gstr2b_file.read([p if isinstance(p, bytes) else json.dumps(p).encode() for p in parts])


def test_both_layouts_give_the_same_documents():
    a, b = supplier(), supplier("27")
    lines = [line(a, "INV/001", DAY), line(b, "7", DAY, "500", "15", igst=True, itcavl="N", rsn="P"),
             line(a, "CN-1", DAY, "100", "18", typ="C"), line(a, "INV/002", DAY, "2000", "360", original=("INV/2", DAY))]
    new, old = read(content(P, lines)), read(content(P, lines, layout="items"))
    assert (new.layout, old.layout, new.period, new.gstin[:2]) == ("totals", "items", P, "36")
    assert new.lines == old.lines and len(new.lines) == 4
    first, _, note, amended = sorted(new.lines, key=lambda x: (x.section, x.doc_no != "INV/001"))[0:1] + [None] + [
        next(x for x in new.lines if x.doc_type == "CN"), next(x for x in new.lines if x.original_no)]
    assert (first.doc_no, first.doc_key, first.taxable, first.cgst, first.list) == ("INV/001", "inv1", D("1000"), D("90"), "available")
    assert (note.section, note.taxable) == ("cdnr", D("100")) and (amended.section, amended.original_no) == ("b2ba", "INV/2")
    other = next(x for x in new.lines if x.igst)
    assert (other.list, other.reason_code, other.igst) == ("unavailable", "P", D("15"))


def test_rejected_and_reversed_documents_are_read_apart():
    a = supplier()
    c = content(P, [line(a, "1", DAY)], rejected=[line(a, "2", DAY)])
    c["data"]["docdata"]["itcrev"] = [{"cdnr": content(P, [line(a, "D9", DAY, typ="D")])["data"]["docdata"]["cdnr"]}]
    assert {x.doc_no: x.list for x in read(c).lines} == {"1": "available", "2": "rejected", "D9": "reversed"}


def _broken(change):
    c = content(P, [line(supplier(), "1", DAY)])
    change(c["data"])
    return c


def _inv(d):
    return d["docdata"]["b2b"][0]["inv"][0]


@pytest.mark.parametrize(("change", "words"), [
    (lambda d: d.pop("docdata"), "docdata"),
    (lambda d: d.update(newpart=[]), "not known"),
    (lambda d: d["docdata"].update(b2x=[{}]), "not known"),
    (lambda d: d["docdata"].update(impg=[{"boenum": "1"}]), "imports"),
    (lambda d: _inv(d).pop("txval"), "txval"),
    (lambda d: _inv(d).update(cgst="90"), "not a number"),
    (lambda d: _inv(d).update(cgst=-1), "below zero"),
    (lambda d: _inv(d).update(dt="2027-04-05"), "DD-MM-YYYY"),
    (lambda d: _inv(d).update(itcavl="X"), "not known"),
    (lambda d: _inv(d).update(inum=""), "missing"),
    (lambda d: d["docdata"]["b2b"][0].update(ctin="36ABC"), "GST format"),
    (lambda d: d["cpsumm"]["b2b"][0].update(ttldocs=2), "A part may be missing"),
    (lambda d: d["cpsumm"]["b2b"][0].update(cgst=80), "A part may be missing"),
    (lambda d: d.update(rtnprd="132027"), "MMYYYY"),
    (lambda d: d.update(fc=2), "2 part(s)"),
], ids=lambda x: x if isinstance(x, str) else "")
def test_a_file_that_is_not_understood_is_refused_whole(change, words):
    with pytest.raises(ValidationError) as e:
        read(_broken(change))
    assert words in str(e.value.message) and "Nothing was saved" in str(e.value.message)


@pytest.mark.parametrize("raw", [b"%PDF-1.7", b"", b"[]", b'{"data": NaN}', b"\xff\xfe\x00", b"[" * 5000])
def test_not_a_portal_file(raw):
    with pytest.raises(ValidationError):
        read(raw)


def test_a_file_in_parts_must_be_whole():
    a, b = supplier(), supplier()
    whole = content(P, [line(a, "1", DAY), line(b, "2", DAY)])
    one, two = content(P, [line(a, "1", DAY)]), content(P, [line(b, "2", DAY)])
    for n, x in enumerate((one, two), start=1):
        x["data"] |= {"fc": 2, "filenum": n}
    assert [x.doc_no for x in read(one, two).lines] == ["1", "2"]            # each part with its own totals
    for x in (one, two):
        x["data"]["cpsumm"] = whole["data"]["cpsumm"]
    assert len(read(one, two).lines) == 2                                    # or with the totals of the month
    for parts in ((one,), (one, one), (one, content("2027-05", [line(b, "2", DAY)]))):
        with pytest.raises(ValidationError):
            read(*parts)


# ------------------------------------------------------------------ uploading
async def test_another_month_another_gstin_and_the_same_file_twice(client, h, clock):
    p, a = clock.period(0), supplier()
    x = content(p, [line(a, "1", clock.today)])
    for bad, words in ((content(clock.period(1), []), "not of"), (content(p, [], gstin=supplier()), "another GSTIN")):
        r = await check(client, h, p, bad)
        assert r.status_code == 422 and words in r.json()["message"], r.text
    r = await check(client, h, p, x)
    assert (r.json()["documents"], r.json()["replaces"], r.json()["changes"]) == (1, None, [])
    assert (await client.get(G2B, headers=h, params={"period": p})).json() == []                # checking saves nothing
    r = await client.post(f"{G2B}/{p}/import", headers=h, files=files(x), data={"sha256": "0" * 64})
    assert r.status_code == 409 and "not the files that were checked" in r.json()["message"]
    done = await upload(client, h, p, x)
    assert (done["imported"]["version"], done["imported"]["documents"]) == (1, 1)
    r = await check(client, h, p, x)
    assert r.status_code == 409 and "already uploaded" in r.json()["message"]


async def test_the_results_of_a_month(client, h, clock):
    p, day = clock.period(0), clock.today
    s = {k: supplier() for k in ("exact", "more", "date", "only_ours", "only_theirs", "twice")}
    pan = s["exact"][2:12]
    branch = supplier("27", pan)
    ours = {k: await expense(client, h, clock, gst_bill(s[k], n, day)) for k, n in
            (("exact", "INV/0012"), ("more", "M-1"), ("date", "D-1"), ("only_ours", "O-1"), ("twice", "T-1"))}
    lines = [line(s["exact"], "inv 12", day), line(s["more"], "M-1", day, "1000", "170"),
             line(s["date"], "D-1", day - dt.timedelta(days=1)), line(s["only_theirs"], "X-1", day),
             line(s["twice"], "T-1", day), line(s["twice"], "T/1", day), line(branch, "INV/12", day, igst=True)]
    out = await upload(client, h, p, content(p, lines, rejected=[line(s["only_theirs"], "X-2", day)]))
    assert out["joined"] == 2
    rows = await compared(client, h, p)
    # Only this test's suppliers: a purchase of another test on the same day is on the list too.
    mine = {*s.values(), branch}
    assert {k: v["result"] for k, v in rows.items() if v["supplier_gstin"] in mine} == {
        "inv 12": "exact", "M-1": "difference", "D-1": "probable", "X-1": "only_gstr2b", "T-1": "duplicate", "T/1": "duplicate",
        "INV/12": "only_gstr2b", "X-2": "rejected", "O-1": "only_erp"}
    assert (rows["M-1"]["difference"], rows["M-1"]["our_tax"], rows["inv 12"]["ref"]) == ("-10.00", "180.00", ours["exact"]["expense_no"])
    (maybe,) = rows["D-1"]["suggestions"]
    assert (maybe["ref"], maybe["why"]) == (ours["date"]["expense_no"], "another date")
    # Our records are never changed, and nothing is claimed by the program.
    for k, e in ours.items():
        now = (await client.get(f"/api/expenses/{e['id']}", headers=h)).json()
        assert now["gst_bill"]["invoice_no"] == e["gst_bill"]["invoice_no"] and now["version"] == 1
        assert states(await credit_of(client, h, e)) == {"pending": "180.00"}, k


async def test_another_gstin_of_the_same_pan_is_only_suggested(client, h, clock):
    p, day = clock.period(0), clock.today
    a = supplier()
    b = supplier("27", a[2:12])
    e = await expense(client, h, clock, gst_bill(a, "PAN-1", day))
    await upload(client, h, p, content(p, [line(b, "PAN-1", day, igst=True), line(supplier(), "PAN-1", day)]))
    rows = [x for x in (await client.get(f"{G2B}/{p}/compare", headers=h)).json()["items"] if x["line"]]
    mine, other = sorted(rows, key=lambda x: x["supplier_gstin"] != b)
    assert (mine["result"], mine["document_id"]) == ("probable", None) and "same PAN" in mine["suggestions"][0]["why"]
    assert (other["result"], other["suggestions"]) == ("only_gstr2b", [])
    d = await credit_of(client, h, e)
    refused = await act(client, h, d, "confirm", 409, amount={"cgst": "90", "sgst": "90"})
    assert "Not found in an uploaded GSTR-2B" in refused["message"]
    doc = d["row"]["id"]
    r = await client.post(f"{G2B}/link", headers=h, json={"line_id": other["line"]["id"], "document_id": doc, "reason": "Same invoice"})
    assert r.status_code == 409 and "different suppliers" in r.json()["message"]
    r = await client.post(f"{G2B}/link", headers=h, json={"line_id": mine["line"]["id"], "document_id": doc, "reason": "abc"})
    assert r.status_code == 422
    r = await client.post(f"{G2B}/link", headers=h, json={"line_id": mine["line"]["id"], "document_id": doc,
                                                          "reason": "Billed by its other branch"})
    assert r.status_code == 204, r.text
    # Joined by a person, but the tax is of another kind: nothing can be claimed until it is settled.
    d = await credit_of(client, h, e)
    assert (d["row"]["match_result"], d["needs_reason"], d["can_confirm"]["total"]) == ("probable", True, "0.00")


async def test_a_newer_file_keeps_unchanged_decisions_and_returns_changed_ones(client, h, clock):
    p, day = clock.period(0), clock.today
    a, b, c, gone = (supplier() for _ in range(4))
    e = {k: await expense(client, h, clock, gst_bill(g, f"N-{k}", day)) for k, g in (("a", a), ("b", b), ("c", c))}
    lines = [line(a, "N-a", day), line(b, "N-b", day), line(c, "N-c", day), line(gone, "N-x", day)]
    await upload(client, h, p, content(p, lines))
    rows = await compared(client, h, p)
    r = await client.post(f"{G2B}/decide", headers=h, json={"line_id": rows["N-x"]["line"]["id"], "decision": "not_ours",
                                                            "reason": "We never bought there"})
    assert r.status_code == 204, r.text
    for k in "abc":
        await confirm(client, h, await credit_of(client, h, e[k]))
    lines[1] = line(b, "N-b", day, "1000", "90")
    newer = content(p, [lines[0], lines[1], lines[3], line(supplier(), "N-new", day)])
    r = (await check(client, h, p, newer)).json()
    assert (r["replaces"], sorted((x["kind"], x["doc_no"], x["tax"], x["earlier_tax"]) for x in r["changes"])) == (1, [
        ("changed", "N-b", "90.00", "180.00"), ("missing", "N-c", "180.00", "180.00"), ("new", "N-new", "180.00", None)])
    out = await upload(client, h, p, newer)
    assert (out["imported"]["version"], out["carried_over"], out["joined"]) == (2, 2, 1)
    got = {k: await credit_of(client, h, e[k]) for k in "abc"}
    assert states(got["a"]) == {"claimed": "180.00"} and states(got["b"]) == states(got["c"]) == {"pending": "180.00"}
    assert (got["b"]["row"]["match_result"], got["c"]["row"]["match_result"]) == ("difference", "")
    rows = await compared(client, h, p)
    assert (rows["N-x"]["result"], rows["N-x"]["reason"]) == ("not_ours", "We never bought there")
    assert [(x["version"], x["status"]) for x in (await client.get(G2B, headers=h, params={"period": p})).json()] == [
        (2, "current"), (1, "superseded")]
    # The lower tax of the two is claimed, with a reason; the rest stays pending.
    refused = await confirm(client, h, got["b"], 422)
    assert "reason" in refused["message"]
    d = await confirm(client, h, got["b"], reason="Supplier charged too much")
    assert states(d) == {"pending": "90.00", "claimed": "90.00"}


async def test_an_invoice_entered_later_and_one_reported_later(client, h, clock):
    p0, p1, day = clock.period(0), clock.period(1), clock.today
    a, b = supplier(), supplier()
    await upload(client, h, p0, content(p0, [line(a, "L-1", day)]))
    late = await expense(client, h, clock, gst_bill(a, "l1", day))            # joined as soon as it is entered
    assert (await credit_of(client, h, late))["row"]["match_result"] == "exact"
    early = await expense(client, h, clock, gst_bill(b, "L-2", day))
    clock.go(1, 15)
    await upload(client, h, p1, content(p1, [line(b, "L-2", day)]))
    d = await credit_of(client, h, early)
    assert (d["row"]["match_result"], d["row"]["match_period"], d["row"]["claim_month"]) == ("later", p1, p1)
    refused = await confirm(client, h, d, 409, period=p0)
    assert p1 in refused["message"]
    d = await confirm(client, h, d)
    assert d["entries"][-1]["period"] == p1


async def test_a_supplier_amendment_replaces_the_line(client, h, clock):
    p0, p1, day = clock.period(0), clock.period(1), clock.today
    a = supplier()
    e = await expense(client, h, clock, gst_bill(a, "AM-1", day))
    await upload(client, h, p0, content(p0, [line(a, "AM-1", day)]))
    await confirm(client, h, await credit_of(client, h, e))
    clock.go(1, 15)
    await upload(client, h, p1, content(p1, [line(a, "AM-1A", day, "800", "144", original=("AM-1", day))]))
    d = await credit_of(client, h, e)
    assert states(d) == {"pending": "180.00"}                                 # decided again on the supplier's new figures
    assert (d["row"]["match_result"], d["line"]["doc_no"], d["line"]["original_no"], d["can_confirm"]["total"]) == (
        "amended", "AM-1A", "AM-1", "144.00")
    assert (await compared(client, h, p0))["AM-1"]["result"] == "replaced"


async def test_one_line_never_gives_more_than_its_tax(client, h, clock):
    """Two of our records on one invoice (a purchase split in two): together they claim only what the supplier reported."""
    p, day = clock.period(0), clock.today
    a = supplier()
    one = await expense(client, h, clock, gst_bill(a, "SPLIT", day))
    two = await expense(client, h, clock, gst_bill(a, "SPLIT-B", day, "600"))
    await upload(client, h, p, content(p, [line(a, "SPLIT", day, "1500", "270")]))
    row = (await compared(client, h, p))["SPLIT"]
    assert row["result"] == "difference"
    d2 = await credit_of(client, h, two)
    r = await client.post(f"{G2B}/link", headers=h, json={"line_id": row["line"]["id"], "document_id": d2["row"]["id"],
                                                          "reason": "Same invoice, second half"})
    assert r.status_code == 204, r.text
    why = {"reason": "Split into two expenses"}
    assert states(await confirm(client, h, await credit_of(client, h, one), **why)) == {"claimed": "180.00"}
    d2 = await credit_of(client, h, two)
    assert (d2["row"]["tax"], d2["can_confirm"]["total"]) == ("108.00", "90.00")
    assert states(await confirm(client, h, d2, **why)) == {"claimed": "90.00", "pending": "18.00"}


async def test_who_may_upload_and_who_may_decide(client, h, clock):
    from tests.test_gst_returns import accountant
    from tests.test_inventory_edit import _user
    p, day, a = clock.period(0), clock.today, supplier()
    e = await expense(client, h, clock, gst_bill(a, "W-1", day))
    who = await accountant(client, h)
    await upload(client, who, p, content(p, [line(a, "W-1", day), line(a, "W-2", day)]))
    d = await credit_of(client, who, e)
    rows = await compared(client, who, p)
    i = d["row"]["id"]
    why = {"reason": "Because I can"}
    for url, data in ((f"{CREDIT}/confirm", {"ids": [i]}), (f"{CREDIT}/{i}/confirm", {"amount": {"cgst": "90", "sgst": "90"}}),
                      (f"{CREDIT}/{i}/take-back", why), (f"{CREDIT}/{i}/block", {"cause": "personal", **why}),
                      (f"{CREDIT}/{i}/unblock", why), (f"{CREDIT}/{i}/reverse", {"cause": "mistake", **why}),
                      (f"{CREDIT}/{i}/end-reason", {"entry_id": 1, **why}),
                      (f"{G2B}/link", {"line_id": rows["W-2"]["line"]["id"], "document_id": i, **why}),
                      (f"{G2B}/decide", {"line_id": rows["W-2"]["line"]["id"], "decision": "not_ours", **why}),
                      (f"{G2B}/matches/{rows['W-1']['match_id']}/undo", why)):
        assert (await client.post(url, headers=who, json=data)).status_code == 403, url
    reader = await _user(client, h, ["gst:read"])
    assert (await check(client, reader, p, content(p, []))).status_code == 403
    nobody = await _user(client, h, ["sale:read"])
    assert (await client.get(CREDIT, headers=nobody)).status_code == 403


async def test_the_file_is_kept_private(client, h, clock, tmp_path):
    from app.core.uploads import storage_root
    from sqlalchemy import select
    from app.modules.itc.models import Gstr2bImport
    from tests.test_sales import _db
    p = clock.period(0)
    done = await upload(client, h, p, content(p, [line(supplier(), "K-1", clock.today)]))
    assert "file_key" not in json.dumps(done)

    async def key(s):
        return (await s.execute(select(Gstr2bImport.file_key).where(Gstr2bImport.id == done["imported"]["id"]))).scalar_one()
    assert (storage_root() / await _db(key)).is_file()


def test_amounts_stay_exact():
    """A JSON number is read as written, never through a float."""
    c = content(P, [line(supplier(), "1", DAY, "1000", "180")])
    raw = json.dumps(c).replace("1000.0", "1000.10")
    f = gstr2b_file.read([raw.encode()])
    assert f.lines[0].taxable == Decimal("1000.10") and copy.copy(f.lines[0]).cgst == D("90")
