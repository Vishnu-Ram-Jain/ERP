"""Black-box, requirement-based QA scenarios for Silvix.

Drives the REAL HTTP API of a running server (default: the isolated QA instance on
:8001 backed by qa/qa.db — never the dev DB) and inspects that server's SQLite file
read-only where the API can't show something (e.g. "row still exists after void").

    python -m qa.scenarios            # writes qa/results.json + prints the matrix

Every check is recorded as: id | module | requirement | test | expected | actual | PASS/FAIL.
"""
import asyncio
import json
import os
import re
import sqlite3
import sys
import time
import uuid
from decimal import Decimal

import httpx

BASE = os.environ.get("QA_BASE", "http://127.0.0.1:8001/api")
QA_DB = os.environ.get("QA_DB", "qa/qa.db")
RUN = uuid.uuid4().hex[:6].upper()
RESULTS: list[dict] = []
cli = httpx.Client(base_url=BASE, timeout=60)


# ------------------------------------------------------------------ helpers
def rec(tid, module, requirement, test, expected, actual, ok, note=""):
    RESULTS.append(dict(id=tid, module=module, requirement=requirement, test=test,
                        expected=expected, actual=str(actual)[:300], status="PASS" if ok else "FAIL", note=note))
    print(f"[{'PASS' if ok else 'FAIL'}] {tid:5} {test} -> {str(actual)[:140]}")


def login(u, p):
    r = cli.post("/auth/login", data={"username": u, "password": p})
    r.raise_for_status()
    return r.json()


def H(tok):
    return {"Authorization": f"Bearer {tok}"}


def call(method, path, tok=None, **kw):
    headers = H(tok) if tok else {}
    if method == "POST" and path == "/inventory/tag":
        headers["Idempotency-Key"] = f"qa-{uuid.uuid4().hex}"  # one key per tagging operation
    return cli.request(method, path, headers=headers, **kw)


def msg(r):
    try:
        j = r.json()
        return f"{r.status_code} {j.get('message') or j.get('detail') or ''}"[:220]
    except Exception:
        return f"{r.status_code} {r.text[:120]}"


def db():
    c = sqlite3.connect(f"file:{QA_DB}?mode=ro", uri=True)
    c.row_factory = sqlite3.Row
    return c


def dbw():  # used ONLY to simulate states no module can produce yet (e.g. "sold")
    return sqlite3.connect(QA_DB)


ADMIN = login("admin", "admin123")["access_token"]
ROLE_EMP = next(r["id"] for r in call("GET", "/rbac/roles", ADMIN).json() if r["name"] == "Employee")


def make_user(perms, active=True):
    uname = f"qa{RUN.lower()}{uuid.uuid4().hex[:5]}"
    r = call("POST", "/rbac/users", ADMIN, json={"username": uname, "password": "secret123",
                                                  "role_id": ROLE_EMP, "permission_codes": perms})
    r.raise_for_status()
    tok = login(uname, "secret123")
    return tok["access_token"], r.json()["id"], dict(cli.cookies)


# ------------------------------------------------------------------ fixtures (QA-only masters)
TYPES = {t["name"]: t["id"] for t in call("GET", "/product-types", ADMIN).json()}
SILVER, ARTICLES = TYPES["Silver"], TYPES["Silver Articles"]
PUR = {(p["product_type"]["id"], Decimal(p["value"])): p for p in call("GET", "/metal-rates/purities", ADMIN).json()}
P925 = PUR[(SILVER, Decimal("92.5"))]
SECTIONS = [s["id"] for s in call("GET", "/product-sections", ADMIN).json()]
HSN = call("GET", "/hsn-codes", ADMIN).json()
HSN_SILVER = next(h["id"] for h in HSN if h["is_active"] and h["hsn_code"].startswith("7113"))
HSN_OTHER = next(h["id"] for h in HSN if h["is_active"] and h["id"] != HSN_SILVER)
TAXES = {t["label"]: t for t in call("GET", "/taxes", ADMIN).json()}
IGST3 = TAXES["IGST - 3 (Purchase)"]["id"]
DEALERS = [d["id"] for d in call("GET", "/dealers?page_size=10", ADMIN).json()["items"]]


def mk_cat(name, ptype):
    r = call("POST", "/product-categories", ADMIN, json={"name": name, "product_type_id": ptype, "hsn_id": HSN_SILVER})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def mk_sub(name, cat, ptype, prefix):
    r = call("POST", "/product-subcategories", ADMIN, json={"name": name, "category_id": cat,
                                                            "product_type_id": ptype, "tag_prefix": prefix})
    assert r.status_code == 201, r.text
    return r.json()["id"]


CAT_A = mk_cat(f"QA RINGS {RUN}", SILVER)
SUB_A = mk_sub(f"QA Ring {RUN}", CAT_A, SILVER, "QAR")
CAT_B = mk_cat(f"QA CHAINS {RUN}", SILVER)
SUB_B = mk_sub(f"QA Chain {RUN}", CAT_B, SILVER, "QAC")


def line(cat=None, sub=None, pcs=10, gross="100", purity="92.5", section=None, **kw):
    return {"hsn_id": HSN_SILVER, "category_id": cat or CAT_A, "subcategory_id": sub or SUB_A,
            "section_id": section or SECTIONS[0], "pcs": pcs, "gross_wt": gross, "net_wt": "0",
            "purity": purity, "calc_type": "Touch in %", "touch_pct": purity, "mc_value": "10",
            "mc_units": "flat", "rate_per_gram": "90", "tax_id": IGST3, **kw}


def payload(lines=None, **hdr):
    base = {"invoice_no": f"QA-{RUN}", "dealer_id": DEALERS[0], "product_type_id": SILVER,
            "received_type": "Direct Purchase", "txn_type": "Metal", "txn_adjust_type": "Pure Wt",
            "business_model": "Credit", "cr_days": 0, "credit_date": "2026-09-30",
            "transaction_date": "2026-09-30", "bill_value_by": "Net Weight & Value",
            "current_rate": "90", "tds_applicable_amt": "0", "items": lines or [line()]}
    base.update(hdr)
    return base


def draft(tok=ADMIN, **kw):
    r = call("POST", "/purchases", tok, json=payload(**kw))
    assert r.status_code == 201, r.text
    return r.json()


def posted(**kw):
    d = draft(**kw)
    r = call("POST", f"/purchases/{d['id']}/post", ADMIN)
    assert r.status_code == 200, r.text
    return r.json()


def amend_body(d, **hdr):
    keep = ["invoice_no", "dealer_id", "product_type_id", "received_type", "txn_type", "txn_adjust_type",
            "business_model", "cr_days", "credit_date", "transaction_date", "bill_value_by",
            "hallmark_charge", "hm_tax_pct", "current_rate", "tax_detail_id", "round_off",
            "tcs_collected", "payment_mode", "remark", "tds_applicable_amt", "tds_slab_pct"]
    b = {k: d[k] for k in keep}
    b["items"] = [{"id": i["id"], "hsn_id": (i["hsn"] or {}).get("id"),
                   "category_id": (i["category"] or {}).get("id"), "subcategory_id": (i["subcategory"] or {}).get("id"),
                   "section_id": (i["section"] or {}).get("id"), "tax_id": (i["tax"] or {}).get("id"),
                   **{k: i[k] for k in ["pcs", "gross_wt", "net_wt", "purity", "misc_cost", "stone_cost", "calc_type",
                                        "wastage", "wst_type", "touch_pct", "mc_value", "mc_units", "piece_rate",
                                        "piece_rate_units", "rate_per_gram", "remark"]}} for i in d["items"]]
    b["reason"] = "QA amendment test"
    b.update(hdr)
    return b


def tag(d, idx=0, n=1, gross="5", tok=ADMIN, extra=None, item_extra=None):
    it = d["items"][idx]
    body = {"receipt_no": d["receipt_no"], "purchase_item_id": it["id"],
            "product_type_id": d["product_type_id"], "category_id": it["category"]["id"],
            "subcategory_id": (it["subcategory"] or {}).get("id"), "purity_id": P925["id"],
            "section_id": (it["section"] or {}).get("id"),
            "items": [{"gross_wt": gross, "mc": "10", "mc_type": "/gm", **(item_extra or {})} for _ in range(n)]}
    body.update(extra or {})
    return call("POST", "/inventory/tag", tok, json=body)


def receipt(d):
    return call("GET", f"/inventory/receipt/{d['receipt_no']}", ADMIN).json()


# ================================================================== PURCHASE
M = "Purchase"
d = draft()
rec("P01", M, "Create draft purchase", "POST /purchases", "201, status=draft, no Receipt No",
    f"{d['status']} receipt={d['receipt_no']}", d["status"] == "draft" and d["receipt_no"] is None)

# mandatory at posting (purchase.md §18)
cases = {
    "Dealer": {"dealer_id": None}, "Product Type": {"product_type_id": None},
    "Purchase Invoice No": {"invoice_no": "  "}, "Transaction Date": {"transaction_date": None},
    "Pcs (line)": {"items": [line(pcs=0)]}, "Gross Wt (line)": {"items": [line(gross="0")]},
    "Purity % (line)": {"items": [line(purity="0")]},
    "Credit Date": {"credit_date": None},
}
for i, (field, over) in enumerate(cases.items(), start=1):
    dd = draft(**over)
    r = call("POST", f"/purchases/{dd['id']}/post", ADMIN)
    rec(f"P02.{i}", M, f"Mandatory at posting: {field}", f"post a draft missing {field}",
        "422, not posted", msg(r), r.status_code == 422)
dd = draft(items=[line(hsn_id=HSN_OTHER)])
r = call("POST", f"/purchases/{dd['id']}/post", ADMIN)
rec("P02.9", M, "HSN follows the category", "post with the HSN of another category", "posted with the category's code", msg(r),
    r.status_code == 200 and r.json()["items"][0]["hsn"]["id"] == HSN_SILVER)

# draft edit in place
b = amend_body(d); b.pop("reason"); b["items"][0]["pcs"] = 12; b["items"].append(line(cat=CAT_B, sub=SUB_B, pcs=3))
r = call("PUT", f"/purchases/{d['id']}", ADMIN, json=b).json()
rec("P03", M, "Draft editable; lines updated in place", "PUT draft (edit line 1, add line 2)",
    "line 1 keeps id, new line gets new id",
    [(i["id"], i["line_no"], i["pcs"]) for i in r["items"]],
    r["items"][0]["id"] == d["items"][0]["id"] and r["items"][0]["pcs"] == 12 and len(r["items"]) == 2)
dd = draft()
r = call("DELETE", f"/purchases/{dd['id']}", ADMIN)
row = db().execute("select is_deleted from purchases where id=?", (dd["id"],)).fetchone()
rec("P04", M, "Delete draft", "DELETE draft", "204; soft-deleted row kept",
    f"{r.status_code}, is_deleted={row['is_deleted']}", r.status_code == 204 and row["is_deleted"] == 1)

# posting & receipt
p1 = posted(); p2 = posted()
fmt = re.fullmatch(r"M2627RMO(\d{4})", p1["receipt_no"] or "")
rec("P05", M, "Receipt No generated on posting", "post twice", "M{FY}RMO#### sequential & unique",
    f"{p1['receipt_no']}, {p2['receipt_no']}",
    bool(fmt) and int(p2["receipt_no"][-4:]) == int(p1["receipt_no"][-4:]) + 1)
rec("P05.1", M, "Posting audit", "posted_at / posted_by_name set", "set",
    f"{p1['posted_at']} / {p1['posted_by_name']}", bool(p1["posted_at"] and p1["posted_by_name"]))
r = call("POST", f"/purchases/{p1['id']}/post", ADMIN)
rec("P06", M, "Post only once", "post an already-posted purchase", "409", msg(r), r.status_code == 409)
b = amend_body(p1, receipt_no="HACKED-1")
r = call("PUT", f"/purchases/{p1['id']}/amend", ADMIN, json={**b, "remark": "x-change"}).json()
rec("P07", M, "Receipt No immutable", "amend with receipt_no in body", "receipt unchanged",
    r.get("receipt_no"), r.get("receipt_no") == p1["receipt_no"])

# RBAC on posted
EMP_T, EMP_ID, EMP_RT = make_user(["purchase:read", "purchase:create", "purchase:update", "purchase:delete"])
AMD_T, _, _ = make_user(["purchase:read", "purchase:amend"])
CAN_T, _, _ = make_user(["purchase:read", "purchase:cancel"])
POST_T, _, _ = make_user(["purchase:read", "purchase:create", "purchase:post"])
b = amend_body(p1, invoice_no="EMP-EDIT")
r1 = call("PUT", f"/purchases/{p1['id']}", EMP_T, json={k: v for k, v in b.items() if k != "reason"})
r2 = call("PUT", f"/purchases/{p1['id']}/amend", EMP_T, json=b)
r3 = call("DELETE", f"/purchases/{p1['id']}", EMP_T)
r4 = call("POST", f"/purchases/{p1['id']}/cancel", EMP_T, json={"reason": "employee try"})
ed = draft(tok=EMP_T)
r5 = call("POST", f"/purchases/{ed['id']}/post", EMP_T)
r6 = call("POST", f"/purchases/{ed['id']}/post", POST_T)
rec("P08.1", M, "Posted locked for regular employee", "employee PUT posted", "409", msg(r1), r1.status_code == 409)
rec("P08.2", M, "Only authorised can amend", "employee amend", "403", msg(r2), r2.status_code == 403)
rec("P08.3", M, "Posted never deleted", "employee DELETE posted", "409", msg(r3), r3.status_code == 409)
rec("P08.4", M, "Cancel needs purchase:cancel", "employee cancel", "403", msg(r4), r4.status_code == 403)
rec("P08.5", M, "Post needs purchase:post", "employee (no post perm) posts", "403", msg(r5), r5.status_code == 403)
rec("P08.6", M, "Post permission grants posting", "user with purchase:post posts", "200", msg(r6), r6.status_code == 200)
r = call("PUT", f"/purchases/{p1['id']}/amend", AMD_T, json=amend_body(p1, remark="amender edit"))
rec("P08.7", M, "Authorised role can amend", "user with purchase:amend amends", "200", msg(r), r.status_code == 200)

# amendment rules
b = amend_body(p2); b.pop("reason")
r = call("PUT", f"/purchases/{p2['id']}/amend", ADMIN, json=b)
rec("P09.1", M, "Amendment requires reason", "amend without reason", "422", msg(r), r.status_code == 422)
r = call("PUT", f"/purchases/{p2['id']}/amend", ADMIN, json=amend_body(p2))
rec("P09.2", M, "Amendment must change something", "amend with no change", "422", msg(r), r.status_code == 422)
r = call("PUT", f"/purchases/{p2['id']}/amend", ADMIN, json=amend_body(p2, remark="only remark", reason="Low impact test"))
h = call("GET", f"/purchases/{p2['id']}/history", ADMIN).json()
x = next((e for e in h if e["field"] == "Remark"), None)
rec("P10", M, "Audit: old/new/user/time/reason", "amend Remark, read history",
    "entry with old, new, user, time, reason", x,
    bool(x and x["new_value"] == "only remark" and x["changed_by_name"] and x["changed_at"] and x["reason"] == "Low impact test"))

# tagged-line integrity
p = posted(items=[line(pcs=10, gross="100"), line(cat=CAT_B, sub=SUB_B, pcs=4, gross="40")])
t = tag(p, 0, 6, gross="10")
tag_ids = [c["id"] for c in t.json()["created"]]
b = amend_body(p, current_rate="95"); b["items"][0]["mc_value"] = "12"
b["items"].append(line(pcs=2, gross="8"))
a = call("PUT", f"/purchases/{p['id']}/amend", ADMIN, json=b).json()
links = {db().execute("select purchase_item_id from products where id=?", (i,)).fetchone()[0] for i in tag_ids}
rec("P11", M, "IDs never recreated; inventory keeps purchase_item_id", "amend a purchase with 6 tagged pieces",
    "same purchase id, same line ids, pieces still linked",
    f"pid {a['id']}=={p['id']}, lines {[i['id'] for i in a['items'][:2]]}, links {links}",
    a["id"] == p["id"] and [i["id"] for i in a["items"][:2]] == [i["id"] for i in p["items"]]
    and links == {p["items"][0]["id"]})
rec("P12", M, "New lines get new IDs", "amend adds a line", "3rd line new id, line_no 3",
    [(i["id"], i["line_no"]) for i in a["items"]],
    len(a["items"]) == 3 and a["items"][2]["id"] not in [i["id"] for i in p["items"]] and a["items"][2]["line_no"] == 3)
p = a
b = amend_body(p); b["items"][0]["pcs"] = 5
r = call("PUT", f"/purchases/{p['id']}/amend", ADMIN, json=b)
rec("P13.1", M, "Purchased Qty >= Tagged Qty", "reduce pcs 10 -> 5 with 6 tagged", "409", msg(r), r.status_code == 409)
b["items"][0]["pcs"] = 6
r = call("PUT", f"/purchases/{p['id']}/amend", ADMIN, json=b)
rec("P13.2", M, "Qty may equal tagged", "reduce pcs to 6 (=tagged)", "200, pending 0",
    msg(r) if r.status_code != 200 else r.json()["items"][0]["pending_qty"], r.status_code == 200 and r.json()["items"][0]["pending_qty"] == 0)
p = r.json() if r.status_code == 200 else p
b = amend_body(p); b["items"][0]["gross_wt"] = "50"
r = call("PUT", f"/purchases/{p['id']}/amend", ADMIN, json=b)
rec("P14", M, "Gross Wt consistent with tagged", "gross 100 -> 50 with 60g tagged", "409", msg(r), r.status_code == 409)
b = amend_body(p); b["items"] = [x for x in b["items"] if x["id"] != p["items"][0]["id"]]
r = call("PUT", f"/purchases/{p['id']}/amend", ADMIN, json=b)
rec("P15.1", M, "Tagged line cannot be removed", "drop tagged line", "409", msg(r), r.status_code == 409)
b = amend_body(p); drop = b["items"][2]["id"]; b["items"] = b["items"][:2]
r = call("PUT", f"/purchases/{p['id']}/amend", ADMIN, json=b)
row = db().execute("select is_deleted from purchase_items where id=?", (drop,)).fetchone()
rec("P15.2", M, "Untagged line removal is soft", "drop untagged line", "200, row kept with is_deleted=1",
    f"{r.status_code}, is_deleted={row['is_deleted']}", r.status_code == 200 and row["is_deleted"] == 1)
p = r.json() if r.status_code == 200 else p
r = call("PUT", f"/purchases/{p['id']}/amend", ADMIN, json=amend_body(p, product_type_id=ARTICLES))
rec("P16", M, "Product Type locked after posting", "change product type", "409", msg(r), r.status_code == 409)
for i, (f, v) in enumerate((("category_id", CAT_B), ("subcategory_id", SUB_B), ("purity", "80")), start=1):
    b = amend_body(p); b["items"][0][f] = v
    r = call("PUT", f"/purchases/{p['id']}/amend", ADMIN, json=b)
    rec(f"P17.{i}", M, "Identity fields locked once tagged", f"change {f} on tagged line", "409", msg(r), r.status_code == 409)
b = amend_body(p); b["items"][1]["purity"] = "80"
r = call("PUT", f"/purchases/{p['id']}/amend", ADMIN, json=b)
rec("P17.4", M, "Identity editable while untagged", "change purity on untagged line", "200", msg(r), r.status_code == 200)
p = r.json() if r.status_code == 200 else p
first_tag = call("GET", f"/inventory/{tag_ids[0]}", ADMIN).json()["tag_number"]
r = call("PUT", f"/purchases/{p['id']}/amend", ADMIN, json=amend_body(p, dealer_id=DEALERS[1], invoice_no=f"QA-NEW-{RUN}"))
asset = call("GET", f"/inventory/asset/{first_tag}", ADMIN).json()
rec("P18", M, "Dealer/Invoice amendment reaches tagged items", "amend dealer + invoice",
    "Tag Details shows new dealer & invoice", f"{(asset.get('dealer') or {}).get('id')} / {asset.get('purchase_order_number')}",
    (asset.get("dealer") or {}).get("id") == DEALERS[1] and asset.get("purchase_order_number") == f"QA-NEW-{RUN}")
p = r.json() if r.status_code == 200 else p

# accounting recalculation — expected values computed independently from purchase inputs
pa = posted(items=[line(pcs=1, gross="10", purity="92.5", touch_pct="92.5", mc_value="50", rate_per_gram="100")],
            bill_value_by="Pure Weight & Value", current_rate="100")
b = amend_body(pa, current_rate="120")
r = call("PUT", f"/purchases/{pa['id']}/amend", ADMIN, json=b).json()
exp_bill = Decimal("9.250") * 120 + 50  # pure * rate + MC
exp_tax = Decimal(r["items"][0]["sub_total"]) * Decimal("0.03")
rec("P19", M, "Accounting amendment recalculates", "current rate 100 -> 120 (Pure Wt & Value)",
    f"bill {exp_bill:.2f}, tax {exp_tax:.2f}", f"bill {r['bill_value']}, tax {r['tax_amount']}, total {r['total_with_tax']}",
    Decimal(r["bill_value"]) == exp_bill.quantize(Decimal("0.01")) and abs(Decimal(r["tax_amount"]) - exp_tax) < Decimal("0.01")
    and Decimal(r["total_with_tax"]) == Decimal(r["bill_value"]) + Decimal(r["tax_amount"]))
h = call("GET", f"/purchases/{pa['id']}/history", ADMIN).json()
rec("P19.1", M, "Recomputed totals audited", "history after rate change", "recompute rows for bill value",
    [e["field"] for e in h if e["change_type"] == "recompute"], any(e["change_type"] == "recompute" and "bill_value" in e["field"] for e in h))
r = call("PUT", f"/purchases/{pa['id']}/amend", ADMIN, json=amend_body(pa, transaction_date="2026-03-31"))
rec("P20", M, "Txn date stays in receipt FY", "move date to previous FY", "409", msg(r), r.status_code == 409)

# cancellation
pc = posted(items=[line(pcs=5, gross="50")])
tc = tag(pc, 0, 2).json()["created"]
r = call("POST", f"/purchases/{pc['id']}/cancel", AMD_T, json={"reason": "amender tries cancel"})
rec("P21.1", M, "Cancel needs purchase:cancel", "amend-only user cancels", "403", msg(r), r.status_code == 403)
r = call("POST", f"/purchases/{pc['id']}/cancel", CAN_T, json={"reason": "x"})
rec("P21.2", M, "Cancel needs reason", "reason 'x'", "422", msg(r), r.status_code == 422)
r = call("POST", f"/purchases/{pc['id']}/cancel", CAN_T, json={"reason": "Goods returned to dealer"})
cj = r.json()
rows = db().execute("select is_deleted from purchases where id=?", (pc["id"],)).fetchone()
rec("P22", M, "Cancelled purchase not deleted, traceable", "cancel posted purchase with 2 tagged",
    "200, status cancelled, receipt kept, row not deleted",
    f"{r.status_code} {cj.get('status')} {cj.get('receipt_no')} is_deleted={rows['is_deleted']}",
    r.status_code == 200 and cj["status"] == "cancelled" and cj["receipt_no"] == pc["receipt_no"] and rows["is_deleted"] == 0)
st = [call("GET", f"/inventory/{x['id']}", ADMIN).json().get("status") for x in tc]
live = call("GET", f"/inventory?search={tc[0]['tag_number']}", ADMIN).json()["items"]
rec("P23", M, "Tagged stock reversed on cancel", "piece status + live list", "reversed, not in live stock",
    f"{st}, live={len(live)}", st == ["reversed", "reversed"] and not live)
lst = call("GET", "/purchases?f_status=posted&page_size=200", ADMIN).json()["items"]
allp = call("GET", "/purchases?page_size=200", ADMIN).json()
rec("P24", M, "Cancelled not active/live", "posted filter + totals", "excluded from posted list & summary count",
    f"in posted list={any(x['id'] == pc['id'] for x in lst)}, count {allp['summary']['count']} vs total {allp['total']}",
    not any(x["id"] == pc["id"] for x in lst) and allp["summary"]["count"] < allp["total"])
checks = [call("PUT", f"/purchases/{pc['id']}/amend", ADMIN, json=amend_body(pc, remark="after cancel")).status_code,
          call("POST", f"/purchases/{pc['id']}/cancel", ADMIN, json={"reason": "cancel again"}).status_code,
          call("DELETE", f"/purchases/{pc['id']}", ADMIN).status_code,
          tag(pc, 0, 1).status_code]
rec("P25", M, "Cancelled immutable", "amend / cancel / delete / tag", "409,409,409,422", checks, checks == [409, 409, 409, 422])
h = call("GET", f"/purchases/{pc['id']}/history", ADMIN).json()
rec("P26", M, "History intact after cancel", "history", "post + cancel + 2 reverse rows",
    sorted({e["change_type"] for e in h}), {"post", "cancel", "reverse"} <= {e["change_type"] for e in h}
    and sum(e["change_type"] == "reverse" for e in h) == 2)
pn = posted(items=[line(pcs=2, gross="20")])
tn = tag(pn, 0, 1).json()["created"][0]
with dbw() as w:
    w.execute("update products set status='sold' where id=?", (tn["id"],))
r = call("POST", f"/purchases/{pn['id']}/cancel", ADMIN, json={"reason": "Goods returned"})
rec("P27", M, "Cancel blocked if stock not in hand", "a tagged piece is 'sold'", "409", msg(r), r.status_code == 409)

# server-side numeric / date validation
bad = {"negative pcs": {"items": [line(pcs=-1)]}, "negative gross": {"items": [line(gross="-5")]},
       "purity > 100": {"items": [line(purity="150")]}, "H/M tax > 100": {"hm_tax_pct": "150"},
       "invalid date": {"transaction_date": "2026-13-45"}, "text in number": {"current_rate": "abc"}}
for i, (k, over) in enumerate(bad.items(), start=1):
    r = call("POST", "/purchases", ADMIN, json=payload(**over))
    rec(f"P28.{i}", M, "Server-side numeric/date validation", k, "422", msg(r), r.status_code == 422)
r = call("POST", "/purchases", ADMIN, json=payload(items=[line(sub=SUB_B)]))  # CAT_A with CAT_B's subcategory
dd = r.json()
r2 = call("POST", f"/purchases/{dd['id']}/post", ADMIN) if r.status_code == 201 else r
rec("P29", M, "Subcategory must belong to Category", "line CAT_A + SUB_B (child of CAT_B)",
    "rejected (422) on save or post", f"save {r.status_code}, post {r2.status_code}", r.status_code == 422 or r2.status_code == 422)

# ================================================================== INVENTORY / TAGGING
M = "Inventory"
pt = posted(items=[line(pcs=20, gross="200"), line(cat=CAT_B, sub=SUB_B, pcs=3, gross="30")])
pv = posted(items=[line(cat=CAT_B, sub=SUB_B, pcs=20, gross="200")])   # validation tests only
pw = posted(items=[line(cat=CAT_B, sub=SUB_B, pcs=3, gross="30")])     # weight tests only
r = tag(pt, 0, 3, gross="9.5")
cr = r.json()["created"]
prods = [call("GET", f"/inventory/{c['id']}", ADMIN).json() for c in cr]
rec("I01", M, "One inventory item per piece", "tag 3 pieces", "3 items, pcs=1 each",
    [(x["tag_number"], x["pcs"]) for x in prods], len(prods) == 3 and all(x["pcs"] == 1 for x in prods))
tags = [x["tag_number"] for x in prods]
rec("I02", M, "Tag auto-generated, unique, format [Category]-[Purity]-[Serial]", "inspect tags",
    "QAR-925-{id:06d}", tags, all(t == f"QAR-925-{x['id']:06d}" for t, x in zip(tags, prods)) and len(set(tags)) == 3)
r = tag(pt, 0, 1, item_extra={"tag_number": "MANUAL-1"}, extra={"tag_number": "MANUAL-2"})
rec("I03", M, "Tag Number never manually set", "send tag_number in request", "ignored; auto tag",
    r.json()["created"][0]["tag_number"] if r.status_code == 201 else msg(r),
    r.status_code == 201 and r.json()["created"][0]["tag_number"].startswith("QAR-"))
rec("I04", M, "Piece linked to purchase line + receipt", "purchase_item_id / receipt_number",
    f"{pt['items'][0]['id']} / {pt['receipt_no']}", {(x["purchase_item_id"], x["receipt_number"]) for x in prods},
    all(x["purchase_item_id"] == pt["items"][0]["id"] and x["receipt_number"] == pt["receipt_no"] for x in prods))
r = tag(pt, 0, 1, extra={"category_id": CAT_B, "subcategory_id": SUB_B, "product_type_id": ARTICLES})
# check what is STORED (Tag Details overlays purchase data, which would mask a wrong row)
x = {}
if r.status_code == 201:
    row = db().execute("select category_id, subcategory_id, product_type_id, tag_number from products where id=?",
                       (r.json()["created"][0]["id"],)).fetchone()
    x = {"category": {"id": row[0]}, "subcategory": {"id": row[1]}, "product_type": {"id": row[2]}, "tag": row[3]}
rec("I05", M, "Category/Subcategory/Type come from purchase line (not client)",
    "tag line 1 but send CAT_B/SUB_B/Silver Articles", "server uses line's CAT_A/SUB_A/Silver (or rejects)",
    f"{r.status_code} stored cat={(x.get('category') or {}).get('id')} sub={(x.get('subcategory') or {}).get('id')} "
    f"type={(x.get('product_type') or {}).get('id')} tag={x.get('tag')} (line cat={CAT_A} sub={SUB_A})",
    r.status_code in (409, 422) or ((x.get("category") or {}).get("id") == CAT_A and (x.get("subcategory") or {}).get("id") == SUB_A
                                    and (x.get("product_type") or {}).get("id") == SILVER))
r = tag(pt, 0, 1, extra={"purity_id": None})
x = call("GET", f"/inventory/{r.json()['created'][0]['id']}", ADMIN).json() if r.status_code == 201 else {}
rec("I06", M, "Purity comes from purchase line", "tag without purity_id", "purity 92.5 from line",
    f"{r.status_code} purity={(x.get('purity') or {}).get('label')} tag={x.get('tag_number')}",
    (x.get("purity") or {}).get("label") == "92.5")
r = tag(pt, 0, 1, extra={"purity_id": PUR[(SILVER, Decimal('70'))]['id']})
x = call("GET", f"/inventory/{r.json()['created'][0]['id']}", ADMIN).json() if r.status_code == 201 else {}
rec("I06.1", M, "Purity comes from purchase line", "tag sending purity 70 for a 92.5 line", "92.5 (or rejected)",
    f"{r.status_code} purity={(x.get('purity') or {}).get('label')}", r.status_code in (409, 422) or (x.get("purity") or {}).get("label") == "92.5")
r = tag(pt, 0, 1, extra={"section_id": SECTIONS[1]})
x = call("GET", f"/inventory/{r.json()['created'][0]['id']}", ADMIN).json() if r.status_code == 201 else {}
rec("I07", M, "Section comes from purchase", "tag sending a different section", "line's section (or rejected)",
    f"{r.status_code} section={(x.get('section') or {}).get('id')} line={SECTIONS[0]}",
    r.status_code in (409, 422) or (x.get("section") or {}).get("id") == SECTIONS[0])
st = receipt(pt)
l1 = st["lines"][0]
live = db().execute("select count(*), coalesce(sum(gross_wt),0) from products where purchase_item_id=? and is_deleted=0",
                    (pt["items"][0]["id"],)).fetchone()
rec("I08", M, "Purchased/Tagged/Pending", "receipt status vs live pieces in DB", f"20/{live[0]}/{20 - live[0]}",
    f"{l1['total_qty']}/{l1['tagged_qty']}/{l1['pending_qty']}",
    (l1["total_qty"], l1["tagged_qty"], l1["pending_qty"]) == (20, live[0], 20 - live[0])
    and Decimal(l1["tagged_g_wt"]) == Decimal(str(live[1])).quantize(Decimal("0.001")))
before = db().execute("select count(*) from products").fetchone()[0]
r = tag(pt, 0, l1["pending_qty"] + 1)
after = db().execute("select count(*) from products").fetchone()[0]
rec("I09", M, "Tagged Qty never exceeds Purchased (hard block, atomic)", "tag pending+1 pieces",
    "409, nothing created", f"{msg(r)}; rows {before}->{after}", r.status_code == 409 and before == after)
before = after
body_bad = [{"gross_wt": "5"}, {"gross_wt": "0"}]
r = call("POST", "/inventory/tag", ADMIN, json={"receipt_no": pv["receipt_no"], "purchase_item_id": pv["items"][0]["id"],
                                                "category_id": CAT_B, "subcategory_id": SUB_B, "items": body_bad})
after = db().execute("select count(*) from products").fetchone()[0]
rec("I10", M, "Invalid row -> whole batch rejected", "batch with a 0 g piece", "422, nothing saved",
    f"{msg(r)}; rows {before}->{after}", r.status_code == 422 and before == after)
for i, (k, v) in enumerate((("negative gross", {"gross_wt": "-3"}), ("MC type 'xyz'", {"gross_wt": "3", "mc_type": "xyz"}),
                            ("Wst type 'bad'", {"gross_wt": "3", "wastage_type": "bad"}),
                            ("H/M tax 500%", {"gross_wt": "3", "hm_charge": "10", "hm_tax_pct": "500"})), start=1):
    r = call("POST", "/inventory/tag", ADMIN, json={"receipt_no": pv["receipt_no"], "purchase_item_id": pv["items"][0]["id"],
                                                    "category_id": CAT_B, "subcategory_id": SUB_B, "items": [v]})
    rec(f"I10.{i}", M, "Server-side validation of weight details", k, "422", msg(r), r.status_code == 422)
r = tag(pw, 0, 1, gross="45")
rec("I11", M, "Weight overage = warning, not block", "tag 45 g on a 30 g line", "201 + warning",
    f"{r.status_code} {r.json().get('warnings') if r.status_code == 201 else msg(r)}",
    r.status_code == 201 and bool(r.json().get("warnings")))
r = tag(pw, 0, 1, gross="4", item_extra={"mc": "25", "mc_type": "/pcs", "wastage": "2", "wastage_type": "%",
                                          "piece_rate": "600", "hm_charge": "45", "hm_tax_pct": "5"})
x = call("GET", f"/inventory/{r.json()['created'][0]['id']}", ADMIN).json() if r.status_code == 201 else {}
rec("I12", M, "Per-piece Weight Details stored & computed", "MC 25/pcs, Wst 2%, H/M 45@5%",
    "net_mc 25.00, hm_with_tax 47.25, pcs_rate 600, L.Wt 0, N.Wt=G.Wt",
    f"{x.get('net_mc')} {x.get('hm_with_tax')} {x.get('pcs_rate')} {x.get('less_wt')} {x.get('net_wt')}" if x else msg(r),
    bool(x) and (x["net_mc"], x["hm_with_tax"], x["pcs_rate"], x["less_wt"], x["net_wt"]) == ("25.00", "47.25", "600.00", "0.000", "4.000"))

pid = cr[0]["id"]
res = [call(m, f"/inventory/{pid}", ADMIN, json={"tag_number": "HACK", "dealer_id": DEALERS[1], "category_id": CAT_B,
                                                 "receipt_number": "X", "purchase_item_id": 1}).status_code for m in ("PUT", "PATCH")]
res.append(call("POST", f"/inventory/{pid}/image?field=portrait", ADMIN, files={"file": ("a.png", b"x", "image/png")}).status_code)
after_x = call("GET", f"/inventory/{pid}", ADMIN).json()
rec("I13", M, "Tagged inventory read-only at backend", "PUT / PATCH / image upload", "409 x3, record unchanged",
    f"{res}, tag={after_x['tag_number']}", res == [409, 409, 409] and after_x["tag_number"] == tags[0])
r = call("POST", "/inventory", ADMIN, json={"name": "QA", "gross_wt": "1", "receipt_number": pt["receipt_no"]})
rec("I14", M, "Non-Tag Entry can't claim a Receipt", "POST /inventory with receipt_number", "422", msg(r), r.status_code == 422)

before_pending = receipt(pt)["lines"][0]["pending_qty"]
r0 = call("DELETE", f"/inventory/{pid}", ADMIN)
r1 = call("DELETE", f"/inventory/{pid}?reason=Wrong weight entered", ADMIN)
row = db().execute("select is_deleted, tag_number from products where id=?", (pid,)).fetchone()
rec("I15", M, "Void Tag requires reason", "void without reason", "422", msg(r0), r0.status_code == 422)
rec("I16", M, "Void keeps the record", "void with reason", "204; row kept, is_deleted=1",
    f"{r1.status_code}; is_deleted={row['is_deleted']}", r1.status_code == 204 and row["is_deleted"] == 1)
rec("I17", M, "Pending increases after void", "receipt status", f"{before_pending + 1}",
    receipt(pt)["lines"][0]["pending_qty"], receipt(pt)["lines"][0]["pending_qty"] == before_pending + 1)
nt = tag(pt, 0, 1).json()["created"][0]["tag_number"]
rec("I18", M, "Voided Tag never reused", "tag a new piece after void", f"new tag != {row['tag_number']}", nt,
    nt != row["tag_number"] and db().execute("select count(*) from products where tag_number=?", (row["tag_number"],)).fetchone()[0] == 1)
aud = db().execute("select action, after from audit_logs where entity_type='product' and entity_id=?", (pid,)).fetchall()
rec("I19", M, "Void history retained", "audit_logs for voided piece", "a 'void' entry with reason", [dict(a) for a in aud],
    any(a["action"] == "void" and "Wrong weight" in (a["after"] or "") for a in aud))
r = call("GET", f"/inventory/asset/{row['tag_number']}", ADMIN)
rec("I19.1", M, "Void history visible to users", "Find the Asset on a voided tag", "shows voided piece (read-only) or history",
    msg(r), r.status_code == 200, note="API returns 404 for voided tags; history only in audit_logs")
rv = call("GET", f"/inventory/{tc[0]['id']}", ADMIN).json()
r = call("DELETE", f"/inventory/{tc[0]['id']}?reason=cleanup attempt", ADMIN)
rec("I20", M, "Only in-stock pieces can be voided", f"void a '{rv.get('status')}' piece", "409", msg(r), r.status_code == 409)
a1 = call("GET", f"/inventory/asset/{tags[1].lower()}", ADMIN).json()
a2 = call("GET", f"/inventory/{cr[1]['id']}", ADMIN).json()
same = {k: a1.get(k) for k in ("id", "tag_number", "receipt_number", "dealer", "category", "gross_wt", "purchase_line_no")} == \
       {k: a2.get(k) for k in ("id", "tag_number", "receipt_number", "dealer", "category", "gross_wt", "purchase_line_no")}
rec("I21", M, "Find the Asset == Tag Details (same source)", "asset/{tag lowercase} vs /inventory/{id}", "identical",
    f"same={same}", same)
INV_RO, _, _ = make_user(["inventory:read"])
r1 = tag(pt, 0, 1, tok=INV_RO)
r2 = call("DELETE", f"/inventory/{cr[1]['id']}?reason=no permission try", INV_RO)
rec("I22", M, "Tagging/void need permissions", "read-only user tags / voids", "403, 403", [r1.status_code, r2.status_code],
    [r1.status_code, r2.status_code] == [403, 403])
r = call("GET", f"/inventory/receipt/{d['receipt_no'] or 'NONE'}", ADMIN)
rec("I23", M, "Drafts are not taggable", "receipt lookup of a draft (no receipt)", "404", msg(r), r.status_code == 404)

# ================================================================== RBAC / AUTH
M = "RBAC"
r = call("GET", "/purchases")
rec("R01", M, "Authentication required", "no token", "401", msg(r), r.status_code == 401)
r = call("GET", "/purchases", EMP_RT)
rec("R02", M, "Refresh token is not an access token", "use refresh token as bearer", "401", msg(r), r.status_code == 401)
r = call("GET", "/purchases", ADMIN[:-3] + "abc")
rec("R03", M, "Tampered JWT rejected", "modified signature", "401", msg(r), r.status_code == 401)
NOP_T, NOP_ID, NOP_RT = make_user([])
codes = {p: call("GET", p, NOP_T).status_code for p in ("/purchases", "/inventory", "/customers", "/dealers", "/employees", "/rbac/users")}
rec("R04", M, "No permission -> 403 everywhere", "user with no permissions", "all 403", codes, set(codes.values()) == {403})
r = call("PUT", f"/rbac/users/{NOP_ID}", NOP_T, json={"permission_codes": ["purchase:amend"]})
rec("R05", M, "No self-escalation", "user grants itself purchase:amend", "403", msg(r), r.status_code == 403)
call("PUT", f"/rbac/users/{NOP_ID}", ADMIN, json={"is_active": False})
r = call("GET", "/auth/me", NOP_T)
rr = httpx.post(f"{BASE}/auth/refresh", cookies=NOP_RT, timeout=60)
rec("R06", M, "Deactivated user loses access", "old access token + refresh after deactivation", "401, 401",
    [r.status_code, rr.status_code], r.status_code == 401 and rr.status_code == 401)
SAL_T, _, _ = make_user(["employee:read"])
emps = call("GET", "/employees?page_size=1", ADMIN).json()["items"]
if emps:
    e = call("GET", f"/employees/{emps[0]['id']}", SAL_T).json()
    rec("R07", M, "Salary/Bank hidden without permission", "employee:read only", "bank & salary null",
        f"bank={e.get('bank')} salary={e.get('salary')}", e.get("bank") is None and e.get("salary") is None)

# ================================================================== CUSTOMER
M = "Customer"
cb = {"name": f"QA Cust {RUN}", "mobile": "9000011111", "address": "Manikonda", "pincode": "500089"}
r = call("POST", "/customers", ADMIN, json=cb)
cu = r.json()
rec("C01", M, "Create with mandatory fields; unique ID", "POST name/mobile/address/pincode", "201 + code",
    f"{r.status_code} {cu.get('code')}", r.status_code == 201 and bool(cu.get("code")))
for i, f in enumerate(("name", "mobile", "address", "pincode"), start=1):
    r = call("POST", "/customers", ADMIN, json={k: v for k, v in cb.items() if k != f})
    rec(f"C02.{i}", M, "Mandatory: Name, Mobile, Address, Pincode", f"missing {f}", "422", msg(r), r.status_code == 422)
for i, f in enumerate(("name", "mobile", "address", "pincode"), start=1):
    r = call("POST", "/customers", ADMIN, json={**cb, f: "   "})
    rec(f"C03.{i}", M, "Mandatory fields can't be blank", f"{f} = spaces", "422", msg(r), r.status_code == 422)
r = call("POST", "/customers", ADMIN, json={**cb, "dob": "2026-02-30"})
rec("C04", M, "Date validation", "DOB 30-Feb", "422", msg(r), r.status_code == 422)
row = call("GET", "/customers?page_size=1", ADMIN).json()["items"][0]
need = ["name", "email", "mobile", "no_of_sales", "sales_value", "last_purchase_date", "last_visit_date", "txn_value",
        "credit_value", "debit_value", "address", "pincode", "id_proof", "dob", "anniversary_date", "crm_status",
        "is_active", "enquiry_source", "referred_by", "referrer_name", "referrer_mobile", "referral_count",
        "referral_points", "referral_value", "religion", "code", "enroll_date", "created_by_name"]
missing = [k for k in need if k not in row]
rec("C05", M, "List exposes all 30 spec columns", "GET /customers row keys", "none missing", missing or "none", not missing)
hits = {k: any(x["id"] == cu["id"] for x in call("GET", f"/customers?search={v}", ADMIN).json()["items"])
        for k, v in (("name", cb["name"]), ("mobile", cb["mobile"]), ("code", cu["code"]))}
rec("C06", M, "Search by Name/Mobile/Unique ID", "search", "found by each", hits, all(hits.values()))
s1 = [x["enroll_date"] for x in call("GET", "/customers?sort_by=enroll_date&sort_dir=asc&page_size=200", ADMIN).json()["items"]]
s2 = [x["enroll_date"] for x in call("GET", "/customers?sort_by=enroll_date&sort_dir=desc&page_size=200", ADMIN).json()["items"]]
ok = [x for x in s1 if x] == sorted(x for x in s1 if x) and [x for x in s2 if x] == sorted((x for x in s2 if x), reverse=True)
rec("C07", M, "Sort by Enrollment Date asc/desc", "sort_by=enroll_date", "ordered", ok, ok)
r = call("PATCH", f"/customers/{cu['id']}/active", ADMIN, json={"is_active": False})
rec("C08", M, "Active status", "deactivate", "200, is_active false", f"{r.status_code} {r.json().get('is_active')}",
    r.status_code == 200 and r.json().get("is_active") is False)
r = call("GET", f"/customers/{cu['id']}/referrals", ADMIN)
rec("C09", M, "Referral Details action", "GET referrals", "200", msg(r) if r.status_code != 200 else "200", r.status_code == 200)
r = call("DELETE", f"/customers/{cu['id']}", ADMIN)
row = db().execute("select is_deleted from customers where id=?", (cu["id"],)).fetchone()
rec("C10", M, "Delete (soft)", "DELETE", "204, row kept", f"{r.status_code} is_deleted={row['is_deleted']}",
    r.status_code == 204 and row["is_deleted"] == 1)

# ================================================================== DEALER
M = "Dealer"
dtype = call("GET", "/lookups/dealer_type", ADMIN).json()[0]["id"]
sc = f"Q{RUN}"
db_ = {"name": f"QA Dealer {RUN}", "short_code": sc, "type_id": dtype, "metal_type_id": SILVER,
       "contact_number": "9000022222", "enroll_date": "2026-09-30"}
r = call("POST", "/dealers", ADMIN, json=db_)
dl = r.json()
rec("D01", M, "Create with mandatory fields; unique ID auto", "POST", "201 + unique_id",
    f"{r.status_code} {dl.get('unique_id')}", r.status_code == 201 and bool(dl.get("unique_id")))
for i, f in enumerate(("name", "short_code", "type_id", "metal_type_id", "contact_number", "enroll_date"), start=1):
    r = call("POST", "/dealers", ADMIN, json={**{k: v for k, v in db_.items() if k != f}, "short_code": f"Z{i}{RUN}"
                                              if f != "short_code" else None})
    rec(f"D02.{i}", M, "Mandatory: Name, Short Code, Type, Metal Type, Contact, Enrol Date", f"missing {f}", "422",
        msg(r), r.status_code == 422)
r = call("POST", "/dealers", ADMIN, json={**db_, "short_code": sc.lower()})
rec("D03", M, "Short code unique (case-insensitive)", "same short code, other case", "409", msg(r), r.status_code == 409)
call("DELETE", f"/dealers/{dl['id']}", ADMIN)
r = call("POST", "/dealers", ADMIN, json=db_)
rec("D04", M, "Deleted dealer's short code handled cleanly", "reuse short code of a deleted dealer",
    "201 (reusable) or clean 409 — never 500", msg(r), r.status_code in (201, 409))
r = call("GET", "/dealers?date_from=2026-09-30&date_to=2026-09-30&type_id=%d" % dtype, ADMIN)
rec("D05", M, "Search filters (type, enrol date range)", "filter", "200", msg(r) if r.status_code != 200 else f"200 n={r.json()['total']}",
    r.status_code == 200)
d0 = call("GET", f"/dealers/{DEALERS[0]}", ADMIN).json()
before_cv = (d0["credit_value"], d0["debit_value"], d0["credit_metal"], d0["debit_metal"])
posted(dealer_id=DEALERS[0])
d1 = call("GET", f"/dealers/{DEALERS[0]}", ADMIN).json()
after_cv = (d1["credit_value"], d1["debit_value"], d1["credit_metal"], d1["debit_metal"])
rec("D06", M, "Dealer CR/DR: ledger vs running balance (informational)", "post a purchase, re-read dealer",
    "report behaviour", f"before={before_cv} after={after_cv}", True,
    note="balances unchanged by purchases => opening-balance fields only; no ledger/history")

# ================================================================== EMPLOYEE
M = "Employee"
lk = lambda c: call("GET", f"/lookups/{c}", ADMIN).json()
branch = call("GET", "/branches", ADMIN).json()[0]["id"]
eb = {"name": f"QA Emp {RUN}", "contact_number": "9000033333", "branch_id": branch, "default_branch_id": branch,
      "dob": "1995-01-01", "doj": "2026-09-13", "department_id": lk("department")[0]["id"],
      "designation_id": lk("designation")[0]["id"], "work_shift_id": lk("work_shift")[0]["id"],
      "address1": "Manikonda", "pincode": "500089", "country": "India", "state": "Telangana", "district": "Rangareddy"}
r = call("POST", "/employees", ADMIN, json=eb)
em = r.json()
rec("E01", M, "Employee code M{MMYY}emp{###}", "DOJ 13-09-2026", "M0926emp###", f"{r.status_code} {em.get('code')}",
    r.status_code == 201 and bool(re.fullmatch(r"M0926emp\d{3}", em.get("code") or "")))
for i, f in enumerate(("dob", "doj", "department_id", "designation_id", "work_shift_id", "address1", "pincode",
                       "country", "state", "district"), start=1):
    # "missing" = omitted, or blank for fields that carry a default (Country defaults to India)
    r = call("POST", "/employees", ADMIN, json={**{k: v for k, v in eb.items() if k != f}, **({f: ""} if f == "country" else {})})
    rec(f"E02.{i}", M, "Mandatory employee fields (employee.md §20)", f"missing {f}", "422", msg(r), r.status_code == 422)
r = call("PUT", f"/employees/{em['id']}", ADMIN, json={**eb, "reports_to_id": em["id"]})
rec("E03", M, "Can't report to self", "reports_to = self", "422", msg(r), r.status_code == 422)
r = call("PATCH", f"/employees/{em['id']}/active", ADMIN, json={"is_active": False})
inact = call("GET", "/employees?active=false&page_size=200", ADMIN).json()["items"]
rec("E04", M, "Active Employees toggle", "deactivate then list active=false", "employee listed",
    any(x["id"] == em["id"] for x in inact), any(x["id"] == em["id"] for x in inact))

# ================================================================== CONCURRENCY / RELIABILITY
M = "Reliability"


async def burst(fn, n):
    async with httpx.AsyncClient(base_url=BASE, timeout=60) as ac:
        return await asyncio.gather(*[fn(ac, i) for i in range(n)], return_exceptions=True)


drafts = [draft() for _ in range(8)]


async def do_post(ac, i):
    return await ac.post(f"/purchases/{drafts[i]['id']}/post", headers=H(ADMIN))

rs = asyncio.run(burst(do_post, 8))
codes = [getattr(x, "status_code", repr(x)[:40]) for x in rs]
recs = [x.json()["receipt_no"] for x in rs if getattr(x, "status_code", 0) == 200]
rec("X01", M, "Concurrent posting -> unique Receipt Nos, no 500", "8 simultaneous posts", "all 200, 8 unique receipts",
    f"codes={codes} unique={len(set(recs))}", codes.count(200) == 8 and len(set(recs)) == 8)
pc2 = posted(items=[line(pcs=5, gross="50")])


async def do_tag(ac, i):
    it = pc2["items"][0]
    return await ac.post("/inventory/tag", headers={**H(ADMIN), "Idempotency-Key": f"qa-{uuid.uuid4().hex}"}, json={
        "receipt_no": pc2["receipt_no"], "purchase_item_id": it["id"], "category_id": CAT_A,
        "subcategory_id": SUB_A, "purity_id": P925["id"], "items": [{"gross_wt": "5"}, {"gross_wt": "5"}]})

rs = asyncio.run(burst(do_tag, 6))
codes = [getattr(x, "status_code", repr(x)[:40]) for x in rs]
tq = receipt(pc2)["lines"][0]["tagged_qty"]
rec("X02", M, "Concurrent tagging never over-tags", "6 simultaneous 2-piece tag requests on a 5-pcs line",
    "tagged <= 5, rejects are 409 (no 500)", f"codes={codes} tagged={tq}", tq <= 5 and 500 not in codes)
t0 = time.perf_counter()
r = call("GET", "/inventory?page=1&page_size=200", ADMIN)
ms = (time.perf_counter() - t0) * 1000
rec("X03", M, "Inventory list latency (page_size 200)", f"{r.json()['total']} items", "< 1500 ms", f"{ms:.0f} ms", ms < 1500)
codes = {p: [call("GET", f"{p}?page=2&page_size=50", ADMIN).status_code,
             call("GET", f"{p}?page=1&page_size=250", ADMIN).status_code]
         for p in ("/customers", "/dealers", "/employees", "/inventory", "/purchases")}
rec("X04", M, "Lists: next page loads; oversize page never 500", "page 2 @50 and page_size 250 on every list",
    "page 2 = 200; oversize = 422 (never 500)", codes,
    all(a == 200 and b == 422 for a, b in codes.values()))

# ------------------------------------------------------------------ output
json.dump(RESULTS, open("qa/results.json", "w", encoding="utf-8"), indent=1)
f = sum(r["status"] == "FAIL" for r in RESULTS)
print(f"\n== {len(RESULTS)} checks: {len(RESULTS) - f} PASS, {f} FAIL  (run {RUN})")
sys.exit(0)
