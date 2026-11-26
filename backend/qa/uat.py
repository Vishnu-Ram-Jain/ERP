"""Business-user UAT on the fresh UAT database (Silvix, 2026-10-04).

Drives the REAL HTTP API of the running UAT server as different shop users
(Admin, Store Manager, Purchase Clerk, Sales Executive, read-only Auditor) through
realistic jewellery-shop workflows, then reads the UAT SQLite file READ-ONLY for
facts the API doesn't expose. It never writes to the database directly.

    python -m qa.uat            # writes qa/uat_results.json + prints the matrix

Each check: id | module | requirement | scenario | role | expected | actual |
PASS/FAIL | severity-if-failed | evidence | recommended action.
"""
import datetime as dt
import json
import os
import re
import sqlite3
import sys
import uuid
from decimal import Decimal

import httpx

BASE = os.environ.get("UAT_BASE", "http://127.0.0.1:8000/api")
UAT_DB = os.environ.get("UAT_DB", "silvix.db")
RUN = uuid.uuid4().hex[:4].upper()
RESULTS: list[dict] = []
cli = httpx.Client(base_url=BASE, timeout=60)


# ------------------------------------------------------------------ helpers
def rec(tid, module, requirement, scenario, role, expected, actual, ok, severity="Medium",
        evidence="", action=""):
    status = ok if ok in ("GAP", "QUESTION") else ("PASS" if ok else "FAIL")
    RESULTS.append(dict(id=tid, module=module, requirement=requirement, scenario=scenario, role=role,
                        expected=expected, actual=str(actual)[:400], status=status,
                        severity="—" if status == "PASS" else severity, evidence=evidence,
                        action="None" if status == "PASS" else (action or "Investigate")))
    print(f"[{status}] {tid:6} [{role}] {scenario} -> {str(actual)[:150]}")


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
        m = j.get("message") or j.get("detail") or ""
        if isinstance(m, list):
            m = "; ".join(str(x.get("msg", x)) for x in m)
        return f"{r.status_code} {m}"[:240]
    except Exception:
        return f"{r.status_code} {r.text[:120]}"


def ev(method, path, r):
    return f"{method} {path} -> {msg(r)}"


def db():
    c = sqlite3.connect(f"file:{UAT_DB}?mode=ro", uri=True)
    c.row_factory = sqlite3.Row
    return c


ADMIN = login("admin", "admin123")["access_token"]
lk = lambda c: call("GET", f"/lookups/{c}", ADMIN).json()  # noqa: E731
ROLES = {r["name"]: r["id"] for r in call("GET", "/rbac/roles", ADMIN).json()}
BRANCH = call("GET", "/branches", ADMIN).json()[0]["id"]
TYPES = {t["name"]: t["id"] for t in call("GET", "/product-types", ADMIN).json()}
SILVER, ARTICLES = TYPES["Silver"], TYPES["Silver Articles"]
PURITIES = call("GET", "/metal-rates/purities", ADMIN).json()
P925 = next(p for p in PURITIES if p["product_type"]["id"] == SILVER and Decimal(p["value"]) == Decimal("92.5"))
P70 = next(p for p in PURITIES if p["product_type"]["id"] == SILVER and Decimal(p["value"]) == Decimal("70"))
SECTIONS = {s["name"]: s["id"] for s in call("GET", "/product-sections", ADMIN).json()}
HSN = call("GET", "/hsn-codes", ADMIN).json()
HSN_SILVER = next(h["id"] for h in HSN if (h.get("product_type") or {}).get("id") == SILVER)
HSN_ARTICLES = next(h["id"] for h in HSN if (h.get("product_type") or {}).get("id") == ARTICLES)
CATS = {c["name"]: c["id"] for c in call("GET", "/product-categories", ADMIN).json()}
SUBS = {s["name"]: s for s in call("GET", "/product-subcategories", ADMIN).json()}
DTYPE = lk("dealer_type")[0]["id"]
TODAY = dt.date.today().isoformat()

# ------------------------------------------------------------------ people & logins (Employee → Manage Login)
EMP_BASE = {"branch_id": BRANCH, "default_branch_id": BRANCH, "dob": "1994-06-15", "doj": "2026-10-01",
            "department_id": lk("department")[0]["id"], "designation_id": lk("designation")[0]["id"],
            "work_shift_id": lk("work_shift")[0]["id"], "address1": "Manikonda", "pincode": "500089",
            "country": "India", "state": "Telangana", "district": "Rangareddy"}


def employee(name, mobile, **kw):
    r = call("POST", "/employees", ADMIN, json={**EMP_BASE, "name": name, "contact_number": mobile, **kw})
    assert r.status_code == 201, r.text
    return r.json()


def login_for(emp, username, perms):
    r = call("POST", "/rbac/users", ADMIN, json={"username": username, "password": "Shop@2026",
                                                  "full_name": emp["name"], "role_id": ROLES["Employee"],
                                                  "employee_id": emp["id"], "permission_codes": perms})
    assert r.status_code == 201, r.text
    t = login(username, "Shop@2026")
    return t["access_token"], r.json()["id"], t["refresh_token"]


READ_ALL = [p["code"] for p in call("GET", "/rbac/permissions", ADMIN).json() if p["code"].endswith(":read")]
MGR_E = employee(f"Ravi Kumar {RUN}", "9876500001")
MGR, MGR_ID, _ = login_for(MGR_E, f"ravi{RUN.lower()}", [
    "purchase:read", "purchase:create", "purchase:update", "purchase:post", "purchase:amend", "purchase:cancel",
    "inventory:read", "inventory:create", "inventory:delete", "dealer:read", "product_meta:read"])
CLERK_E = employee(f"Sita Devi {RUN}", "9876500002")
CLERK, CLERK_ID, _ = login_for(CLERK_E, f"sita{RUN.lower()}", [
    "purchase:read", "purchase:create", "purchase:update", "inventory:read", "inventory:create",
    "dealer:read", "product_meta:read"])
SALES_E = employee(f"Priya Sharma {RUN}", "9876500003")
SALES, SALES_ID, _ = login_for(SALES_E, f"priya{RUN.lower()}", [
    "customer:read", "customer:create", "customer:update", "inventory:read"])
AUD_E = employee(f"Auditor Rao {RUN}", "9876500004")
AUD, AUD_ID, AUD_RT = login_for(AUD_E, f"audit{RUN.lower()}", READ_ALL)

# ------------------------------------------------------------------ dealers used by purchases
DEALER_BASE = {"type_id": DTYPE, "metal_type_id": SILVER, "enroll_date": TODAY, "state": "Telangana",
               "district": "Hyderabad"}
r = call("POST", "/dealers", ADMIN, json={**DEALER_BASE, "name": f"Balaji Ornaments {RUN}",
                                          "short_code": f"BAL{RUN}", "contact_number": "9848022222"})
assert r.status_code == 201, r.text
DEALER_A = r.json()
r = call("POST", "/dealers", ADMIN, json={**DEALER_BASE, "name": f"Venkateswara Silver {RUN}",
                                          "short_code": f"VEN{RUN}", "contact_number": "9848033333"})
DEALER_B = r.json()

ANK, TOE = SUBS["Silver Anklet"], SUBS["Silver Toe Ring"]


def line(sub=ANK, pcs=10, gross="250", purity="92.5", section="Anklet Section", **kw):
    return {"hsn_id": HSN_SILVER, "category_id": sub["category"]["id"], "subcategory_id": sub["id"],
            "section_id": SECTIONS[section], "pcs": pcs, "gross_wt": gross, "net_wt": "0", "purity": purity,
            "calc_type": "Touch in %", "touch_pct": "0", "mc_value": "8", "mc_units": "gm",
            "rate_per_gram": "95", **kw}


def payload(lines=None, **hdr):
    base = {"invoice_no": f"BAL/{RUN}/1", "dealer_id": DEALER_A["id"], "product_type_id": SILVER,
            "received_type": "Direct Purchase", "txn_type": "Metal", "txn_adjust_type": "Pure Wt",
            "business_model": "Credit", "cr_days": 15, "credit_date": TODAY, "transaction_date": TODAY,
            "bill_value_by": "Net Weight & Value", "current_rate": "95", "tds_applicable_amt": "0",
            "items": lines or [line()]}
    base.update(hdr)
    return base


def amend_body(d, reason="Corrected as per dealer bill", **hdr):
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
    b["reason"] = reason
    b.update(hdr)
    return b


def tag_body(d, n=1, gross="25", idx=0, items=None, **extra):
    return {"receipt_no": d["receipt_no"], "purchase_item_id": d["items"][idx]["id"],
            "items": items or [{"gross_wt": gross, "mc": "6", "mc_type": "/gm"} for _ in range(n)], **extra}


def receipt(d, tok=ADMIN):
    return call("GET", f"/inventory/receipt/{d['receipt_no']}", tok).json()


def get_p(pid, tok=ADMIN):
    return call("GET", f"/purchases/{pid}", tok).json()


# ================================================================== 1. PURCHASE LIFECYCLE
M = "Purchase"
r = call("POST", "/purchases", CLERK, json=payload())
d = r.json()
rec("PU01", M, "Purchase is created as a Draft", "Clerk saves a new purchase", "Purchase Clerk",
    "201, status draft, no Receipt No", f"{r.status_code} status={d.get('status')} receipt={d.get('receipt_no')}",
    r.status_code == 201 and d["status"] == "draft" and d["receipt_no"] is None, "High",
    ev("POST", "/purchases", r))
PID = d["id"]
body = payload(invoice_no=f"BAL/{RUN}/1A", items=[{**line(), "id": d["items"][0]["id"], "pcs": 12, "gross_wt": "300"}])
r = call("PUT", f"/purchases/{PID}", CLERK, json=body)
rec("PU02", M, "Draft is freely editable", "Clerk edits invoice and qty on the draft", "Purchase Clerk",
    "200, qty 12, same line id", f"{r.status_code} pcs={r.json()['items'][0]['pcs'] if r.status_code == 200 else '-'}",
    r.status_code == 200 and r.json()["items"][0]["pcs"] == 12 and r.json()["items"][0]["id"] == d["items"][0]["id"],
    "High", ev("PUT", f"/purchases/{PID}", r))
r = call("POST", f"/purchases/{PID}/post", CLERK)
rec("PU03", M, "Only authorised users post", "Clerk (no purchase:post) posts via API", "Purchase Clerk",
    "403", msg(r), r.status_code == 403, "Critical", ev("POST", f"/purchases/{PID}/post", r),
    "Gate posting on purchase:post")
r = call("POST", f"/purchases/{PID}/post", AUD)
rec("PU04", M, "Read-only user cannot post", "Auditor posts via API", "Auditor (read-only)", "403", msg(r),
    r.status_code == 403, "Critical", ev("POST", f"/purchases/{PID}/post", r))
# posting validation on a deliberately incomplete draft
bad = call("POST", "/purchases", CLERK, json=payload(invoice_no="", credit_date=None)).json()
r = call("POST", f"/purchases/{bad['id']}/post", MGR)
rec("PU05", M, "Mandatory header fields enforced at posting", "post draft without Invoice No / Credit Date",
    "Store Manager", "422 naming the missing fields", msg(r),
    r.status_code == 422 and "nvoice" in msg(r), "High", ev("POST", f"/purchases/{bad['id']}/post", r))
for i, (lbl, ln) in enumerate([("purity 0", line(purity="0")), ("pcs 0", line(pcs=0)),
                               ("gross 0", line(gross="0")),
                               ("toe-ring subcategory under ANKLETS", {**line(), "subcategory_id": TOE["id"]}),
                               ("Silver Articles HSN on a Silver purchase", line(hsn_id=HSN_ARTICLES))], start=1):
    dd = call("POST", "/purchases", CLERK, json=payload(items=[ln]))
    if dd.status_code != 201:
        rec(f"PU06.{i}", M, "Invalid line rejected (at save or post)", f"line with {lbl}", "Store Manager",
            "422", msg(dd), dd.status_code == 422, "High", ev("POST", "/purchases", dd))
        continue
    r = call("POST", f"/purchases/{dd.json()['id']}/post", MGR)
    rec(f"PU06.{i}", M, "Invalid line rejected (at save or post)", f"line with {lbl}", "Store Manager",
        "422 at posting", msg(r), r.status_code == 422, "High", ev("POST", "/purchases/{id}/post", r))
for i, (lbl, ln) in enumerate([("negative pcs", line(pcs=-2)), ("negative gross", line(gross="-5")),
                               ("purity 120", line(purity="120"))], start=1):
    r = call("POST", "/purchases", CLERK, json=payload(items=[ln]))
    rec(f"PU07.{i}", M, "Out-of-range numbers rejected on save", lbl, "Purchase Clerk", "422", msg(r),
        r.status_code == 422, "High", ev("POST", "/purchases", r))
r = call("POST", "/purchases", CLERK, json=payload(transaction_date="2026-02-30"))
rec("PU08", M, "Invalid dates rejected", "transaction date 30-Feb", "Purchase Clerk", "422", msg(r),
    r.status_code == 422, "Medium", ev("POST", "/purchases", r))
r = call("POST", "/purchases", CLERK, json=payload(invoice_no="   "))
blank_inv = r.json() if r.status_code == 201 else None
r2 = call("POST", f"/purchases/{blank_inv['id']}/post", MGR) if blank_inv else r
rec("PU09", M, "Space-only Invoice No not accepted", "invoice '   ' then post", "Store Manager",
    "422 (on save or post)", msg(r2), r2.status_code == 422, "Medium", ev("POST", "/purchases/{id}/post", r2))
fut = (dt.date.today() + dt.timedelta(days=30)).isoformat()
r = call("POST", "/purchases", CLERK, json=payload(transaction_date=fut, credit_date=fut))
fut_d = r.json() if r.status_code == 201 else None
r2 = call("POST", f"/purchases/{fut_d['id']}/post", MGR) if fut_d else r
rec("PU10", M, "Future-dated purchase (business question)", "transaction date +30 days, post",
    "Store Manager", "documented behaviour", msg(r2), "QUESTION", "Medium", ev("POST", "/purchases/{id}/post", r2),
    "Business decision: should a future transaction date be allowed?")
if fut_d:
    RESULTS[-1]["actual"] = f"accepted: {msg(r2)}" if r2.status_code == 200 else f"rejected: {msg(r2)}"
    FUT_ACCEPTED = r2.status_code == 200

# post the real purchase
r = call("POST", f"/purchases/{PID}/post", MGR)
P1 = r.json()
rec("PU11", M, "Posting generates Receipt No M{FY}RMO####", "Store Manager posts", "Store Manager",
    "200, M2627RMO####, status posted", f"{r.status_code} {P1.get('receipt_no')} {P1.get('status')}",
    r.status_code == 200 and bool(re.fullmatch(r"M2627RMO\d{4}", P1.get("receipt_no") or "")), "Critical",
    ev("POST", f"/purchases/{PID}/post", r))
r = call("POST", f"/purchases/{PID}/post", MGR)
rec("PU12", M, "A posted purchase can't be posted twice", "post again", "Store Manager", "409", msg(r),
    r.status_code == 409, "High", ev("POST", f"/purchases/{PID}/post", r))
r = call("PUT", f"/purchases/{PID}", CLERK, json=body)
rec("PU13", M, "Posted purchase is locked for normal edit", "Clerk PUT on posted purchase (API bypass)",
    "Purchase Clerk", "409", msg(r), r.status_code == 409, "Critical", ev("PUT", f"/purchases/{PID}", r))
r = call("PUT", f"/purchases/{PID}/amend", CLERK, json=amend_body(P1))
rec("PU14", M, "Amendment needs purchase:amend", "Clerk amends via API", "Purchase Clerk", "403", msg(r),
    r.status_code == 403, "Critical", ev("PUT", f"/purchases/{PID}/amend", r))
r = call("PUT", f"/purchases/{PID}/amend", MGR, json=amend_body(P1, reason=""))
rec("PU15", M, "Amendment needs a reason", "amend with empty reason", "Store Manager", "422", msg(r),
    r.status_code == 422, "High", ev("PUT", f"/purchases/{PID}/amend", r))
r = call("PUT", f"/purchases/{PID}/amend", MGR, json=amend_body(P1, reason="    "))
rec("PU16", M, "Amendment reason can't be spaces", "reason = spaces", "Store Manager", "422", msg(r),
    r.status_code == 422, "Medium", ev("PUT", f"/purchases/{PID}/amend", r))
r = call("PUT", f"/purchases/{PID}/amend", MGR, json=amend_body(P1))
rec("PU17", M, "No-op amendment rejected (nothing changed)", "amend with no changes", "Store Manager",
    "422", msg(r), r.status_code == 422, "Low", ev("PUT", f"/purchases/{PID}/amend", r))
r = call("PUT", f"/purchases/{PID}/amend", MGR, json=amend_body(P1, product_type_id=ARTICLES))
rec("PU18", M, "Product Type never changes after posting", "amend product type", "Store Manager", "422/409",
    msg(r), r.status_code in (409, 422), "High", ev("PUT", f"/purchases/{PID}/amend", r))
r = call("DELETE", f"/purchases/{PID}", ADMIN)
rec("PU19", M, "Posted purchase can't be deleted (use Cancel)", "Admin DELETE posted", "Admin", "409", msg(r),
    r.status_code == 409, "Critical", ev("DELETE", f"/purchases/{PID}", r))

# ================================================================== 2. TAGGING (partial) + relationship
M = "Inventory/Tagging"
st = receipt(P1)
rec("IN01", M, "Receipt shows Purchased/Tagged/Pending", "load receipt after posting", "Purchase Clerk",
    "12 / 0 / 12 pcs, 300 g pending", f"{st['total_qty']}/{st['tagged_qty']}/{st['pending_qty']} g={st['pending_g_wt']}",
    (st["total_qty"], st["tagged_qty"], st["pending_qty"]) == (12, 0, 12) and Decimal(st["pending_g_wt"]) == 300,
    "High", f"GET /inventory/receipt/{P1['receipt_no']}")
r = call("GET", f"/inventory/receipt/{P1['receipt_no'].lower()}", CLERK)
rec("IN02", M, "Receipt lookup is case-insensitive", "lower-case receipt", "Purchase Clerk", "200", msg(r),
    r.status_code == 200, "Low", ev("GET", "/inventory/receipt/<lower>", r))
wrong = {"product_type_id": ARTICLES, "category_id": TOE["category"]["id"], "subcategory_id": TOE["id"],
         "purity_id": P70["id"], "section_id": SECTIONS["Necklace Section"]}
r = call("POST", "/inventory/tag", CLERK, json=tag_body(P1, n=4, **wrong))
T1 = r.json().get("created", []) if r.status_code == 201 else []
rec("IN03", M, "Clerk tags pieces from a posted receipt", "tag 4 pieces", "Purchase Clerk", "201, 4 tags",
    f"{r.status_code} {[t['tag_number'] for t in T1]}", r.status_code == 201 and len(T1) == 4, "Critical",
    ev("POST", "/inventory/tag", r))
ok_fmt = all(re.fullmatch(r"ANK-925-\d{6}", t["tag_number"]) for t in T1)
rec("IN04", M, "Automatic Tag Number = prefix-purity-serial", "inspect tag numbers", "Purchase Clerk",
    "ANK-925-######", [t["tag_number"] for t in T1], ok_fmt and len(T1) == 4, "High", "tag result")
if T1:
    a = call("GET", f"/inventory/asset/{T1[0]['tag_number']}", CLERK).json()
    row = db().execute("select product_type_id, category_id, subcategory_id, purity_id, section_id, floor_id "
                       "from products where id=?", (T1[0]["id"],)).fetchone()
    exp = (SILVER, ANK["category"]["id"], ANK["id"], P925["id"], SECTIONS["Anklet Section"])
    got = (row["product_type_id"], row["category_id"], row["subcategory_id"], row["purity_id"], row["section_id"])
    rec("IN05", M, "Classification comes from the purchase line, never the client",
        "client sends Silver Articles / Toe Ring / 70 / Necklace Section", "Purchase Clerk",
        "stored = Silver / ANKLETS / Silver Anklet / 92.5 / Anklet Section", f"stored={got} expected={exp}",
        got == exp, "Critical", f"products.id={T1[0]['id']} (DB read-only)")
    rec("IN06", M, "Floor derived from the purchase section", "tagged piece floor", "Purchase Clerk",
        "Ground Floor (from Anklet Section)", (a.get("floor") or {}).get("label"),
        (a.get("floor") or {}).get("label") == "Ground Floor", "Low", f"GET /inventory/asset/{T1[0]['tag_number']}")
st = receipt(P1)
rec("IN07", M, "Counts update after tagging", "re-load receipt", "Purchase Clerk", "12 / 4 / 8, 100 g tagged",
    f"{st['total_qty']}/{st['tagged_qty']}/{st['pending_qty']} tagged_g={st['tagged_g_wt']}",
    (st["tagged_qty"], st["pending_qty"]) == (4, 8) and Decimal(st["tagged_g_wt"]) == 100, "High",
    f"GET /inventory/receipt/{P1['receipt_no']}")
neg = [("gross 0", {"gross_wt": "0"}), ("gross negative", {"gross_wt": "-3"}),
       ("MC negative", {"gross_wt": "5", "mc": "-1"}), ("MC type '/kg'", {"gross_wt": "5", "mc_type": "/kg"}),
       ("wastage type 'flat'", {"gross_wt": "5", "wastage_type": "flat"}),
       ("H/M tax 150%", {"gross_wt": "5", "hm_tax_pct": "150"}), ("H/M tax -5%", {"gross_wt": "5", "hm_tax_pct": "-5"}),
       ("H/M charge negative", {"gross_wt": "5", "hm_charge": "-10"}), ("piece rate negative", {"gross_wt": "5", "piece_rate": "-1"})]
for i, (lbl, item) in enumerate(neg, start=1):
    r = call("POST", "/inventory/tag", CLERK, json=tag_body(P1, items=[item]))
    rec(f"IN08.{i}", M, "Invalid weight details rejected by the server", lbl, "Purchase Clerk", "422", msg(r),
        r.status_code == 422, "High", ev("POST", "/inventory/tag", r))
r = call("POST", "/inventory/tag", CLERK, json=tag_body(P1, n=9))
rec("IN09", M, "Over-tagging blocked", "tag 9 pieces when 8 pending", "Purchase Clerk", "409/422", msg(r),
    r.status_code in (409, 422), "Critical", ev("POST", "/inventory/tag", r))
r = call("POST", "/inventory/tag", CLERK, json=tag_body(P1, items=[{"gross_wt": "250"}]))
warn = (r.json().get("warnings") or []) if r.status_code == 201 else []
rec("IN10", M, "Tagged weight above pending weight (current rule: soft warning, not a block)",
    "one piece of 250 g when 200 g pending", "Purchase Clerk",
    "business decision: block, or allow with warning", f"{msg(r)} warnings={warn}",
    "QUESTION" if r.status_code == 201 and warn else (r.status_code in (409, 422)), "High",
    ev("POST", "/inventory/tag", r),
    "Decide: hard-block tagged G.Wt > purchased G.Wt (+tolerance), or keep the warning")
r = call("POST", "/inventory/tag", SALES, json=tag_body(P1))
rec("IN11", M, "Tagging needs inventory:create", "Sales Executive tags via API", "Sales Executive", "403",
    msg(r), r.status_code == 403, "Critical", ev("POST", "/inventory/tag", r))
r = call("POST", "/inventory/tag", CLERK, json={**tag_body(P1), "receipt_no": "M2627RMO9999"})
rec("IN12", M, "Unknown receipt rejected", "tag against M2627RMO9999", "Purchase Clerk", "404", msg(r),
    r.status_code == 404, "Medium", ev("POST", "/inventory/tag", r))
other = call("POST", "/purchases", MGR, json=payload(invoice_no=f"VEN/{RUN}/7", dealer_id=DEALER_B["id"],
                                                         items=[line(sub=TOE, pcs=20, gross="60", section="Toe Rings section")])).json()
other = call("POST", f"/purchases/{other['id']}/post", MGR).json()
r = call("POST", "/inventory/tag", CLERK, json={**tag_body(P1), "purchase_item_id": other["items"][0]["id"]})
rec("IN13", M, "Line must belong to the receipt", "receipt A + line id from receipt B", "Purchase Clerk",
    "404/422", msg(r), r.status_code in (404, 409, 422), "Critical", ev("POST", "/inventory/tag", r))
drf = call("POST", "/purchases", CLERK, json=payload(invoice_no=f"BAL/{RUN}/D")).json()
r = call("GET", f"/inventory/receipt/{drf.get('receipt_no') or 'NONE'}", CLERK)
rec("IN14", M, "Drafts can't be tagged (no Receipt No yet)", "look up a draft", "Purchase Clerk", "404",
    msg(r), r.status_code == 404, "High", ev("GET", "/inventory/receipt/<draft>", r))

# direct edits / void
if T1:
    pid0, tag0 = T1[0]["id"], T1[0]["tag_number"]
    for meth in ("PUT", "PATCH"):
        r = call(meth, f"/inventory/{pid0}", ADMIN, json={"gross_wt": "1", "name": "hacked"})
        rec(f"IN15.{meth}", M, "Tagged inventory is read-only at the backend", f"Admin {meth} on a tagged piece",
            "Admin", "409", msg(r), r.status_code == 409, "Critical", ev(meth, f"/inventory/{pid0}", r))
    r = call("POST", f"/inventory/{pid0}/image", ADMIN, files={"file": ("a.png", b"x", "image/png")})
    rec("IN16", M, "Tagged piece media read-only", "Admin uploads an image", "Admin", "409", msg(r),
        r.status_code == 409, "Medium", ev("POST", f"/inventory/{pid0}/image", r))
    r = call("DELETE", f"/inventory/{pid0}?reason=Wrong piece weighed", CLERK)
    rec("IN17", M, "Void needs inventory:delete", "Clerk voids via API", "Purchase Clerk", "403", msg(r),
        r.status_code == 403, "Critical", ev("DELETE", f"/inventory/{pid0}", r))
    r = call("DELETE", f"/inventory/{pid0}", MGR)
    rec("IN18", M, "Void needs a reason", "void without reason", "Store Manager", "422", msg(r),
        r.status_code == 422, "High", ev("DELETE", f"/inventory/{pid0}", r))
    r = call("DELETE", f"/inventory/{pid0}?reason=%20%20%20%20%20%20", MGR)
    rec("IN19", M, "Void reason can't be spaces", "reason = 6 spaces", "Store Manager", "422", msg(r),
        r.status_code == 422, "Medium", ev("DELETE", f"/inventory/{pid0}", r))
    pre = receipt(P1)
    r = call("DELETE", f"/inventory/{pid0}?reason=Stone missing - sent back to karigar", MGR)
    rec("IN20", M, "Authorised void", "Store Manager voids one tag with reason", "Store Manager", "204", msg(r),
        r.status_code == 204, "High", ev("DELETE", f"/inventory/{pid0}", r))
    st = receipt(P1)
    rec("IN21", M, "Void returns the piece to Pending", "re-load receipt", "Store Manager",
        f"tagged {pre['tagged_qty'] - 1}, pending {pre['pending_qty'] + 1}",
        f"{st['tagged_qty']}/{st['pending_qty']}",
        (st["tagged_qty"], st["pending_qty"]) == (pre["tagged_qty"] - 1, pre["pending_qty"] + 1), "High",
        f"GET /inventory/receipt/{P1['receipt_no']}")
    r = call("GET", f"/inventory/asset/{tag0.lower()}", SALES)
    a = r.json()
    rec("IN22", M, "Voided tag searchable in Find the Asset, status VOIDED + who/when/why",
        "Sales Executive searches the voided tag", "Sales Executive", "200, voided, reason/by/at present",
        f"{r.status_code} {a.get('status')} by={a.get('voided_by_name')} at={a.get('voided_at')} reason={a.get('void_reason')}",
        r.status_code == 200 and a.get("status") == "voided" and a.get("voided_by_name") == MGR_E["name"]
        and a.get("voided_at") and a.get("void_reason"), "High", ev("GET", f"/inventory/asset/{tag0}", r))
    listed = call("GET", f"/inventory?search={tag0}", ADMIN).json()["items"]
    listed_any = call("GET", f"/inventory?search={tag0}&status=voided", ADMIN).json()["items"]
    rec("IN23", M, "Voided tag never active stock", "inventory list (default and status=voided)", "Admin",
        "not listed as stock", f"default={len(listed)} status=voided={len(listed_any)}",
        not listed and not listed_any, "Critical", f"GET /inventory?search={tag0}")
    r = call("DELETE", f"/inventory/{pid0}?reason=second void attempt", MGR)
    r2 = call("PUT", f"/inventory/{pid0}", ADMIN, json={"status": "in_stock"})
    rec("IN24", M, "Voided tag is terminal (no re-void, no reactivation)", "void again; PUT status=in_stock",
        "Admin", "409, 409", f"{msg(r)} | {msg(r2)}", r.status_code == 409 and r2.status_code == 409, "Critical",
        ev("DELETE/PUT", f"/inventory/{pid0}", r2))
    r = call("POST", "/inventory", ADMIN, json={"name": "Reuse attempt", "gross_wt": "2", "tag_number": tag0})
    r2 = call("POST", "/inventory", ADMIN, json={"name": "Reuse attempt", "gross_wt": "2", "tag_number": tag0.lower()})
    rec("IN25", M, "Voided Tag Number never reused", "direct entry with the voided tag (both cases)", "Admin",
        "409, 409", f"{msg(r)} | {msg(r2)}", r.status_code == 409 and r2.status_code == 409, "Critical",
        ev("POST", "/inventory", r))
    r = call("POST", "/inventory/tag", CLERK, json=tag_body(P1, n=1))
    new_tag = r.json()["created"][0]["tag_number"] if r.status_code == 201 else None
    rec("IN26", M, "Re-tagging the returned piece issues a NEW tag", "tag 1 more piece", "Purchase Clerk",
        "201, new tag != voided tag", f"{msg(r)} new={new_tag}", r.status_code == 201 and new_tag != tag0, "High",
        ev("POST", "/inventory/tag", r))

# ================================================================== 3. AMENDMENT CONSTRAINTS + RELATIONSHIP
M = "Purchase+Inventory"
P1 = get_p(PID)
LINE_ID = P1["items"][0]["id"]
live_before = {r_["id"]: r_["purchase_item_id"] for r_ in db().execute(
    "select id, purchase_item_id from products where purchase_item_id=?", (LINE_ID,)).fetchall()}
cases = [
    ("category on tagged line", lambda b: b["items"][0].update(category_id=TOE["category"]["id"], subcategory_id=TOE["id"])),
    ("purity on tagged line", lambda b: b["items"][0].update(purity="80")),
    ("pcs below tagged (4 live)", lambda b: b["items"][0].update(pcs=2)),
    ("gross below tagged gross (100 g)", lambda b: b["items"][0].update(gross_wt="50")),
    ("remove the tagged line", lambda b: b.update(items=[])),
    ("transaction date into next FY", lambda b: b.update(transaction_date="2027-04-02", credit_date="2027-04-02")),
]
for i, (lbl, mut) in enumerate(cases, start=1):
    b = amend_body(P1)
    mut(b)
    r = call("PUT", f"/purchases/{PID}/amend", MGR, json=b)
    rec(f"AM01.{i}", M, "Amendment constraints on tagged lines", lbl, "Store Manager", "409/422", msg(r),
        r.status_code in (409, 422), "Critical", ev("PUT", f"/purchases/{PID}/amend", r))
b = amend_body(P1, reason="Dealer bill corrected: invoice, dealer and qty",
               invoice_no=f"BAL/{RUN}/1-R", dealer_id=DEALER_B["id"])
b["items"][0].update(pcs=14, gross_wt="350", section_id=SECTIONS["Silver Section"])
r = call("PUT", f"/purchases/{PID}/amend", MGR, json=b)
A = r.json() if r.status_code == 200 else {}
rec("AM02", M, "Authorised amendment saves", "change invoice, dealer, qty 12→14, gross 300→350, section",
    "Store Manager", "200", msg(r), r.status_code == 200, "Critical", ev("PUT", f"/purchases/{PID}/amend", r))
rec("AM03", M, "Purchase ID and Purchase Item IDs unchanged", "compare ids before/after", "Store Manager",
    f"purchase {PID}, line {LINE_ID}", f"purchase {A.get('id')}, lines {[i['id'] for i in A.get('items', [])]}",
    A.get("id") == PID and [i["id"] for i in A.get("items", [])] == [LINE_ID], "Critical", f"GET /purchases/{PID}")
live_after = {r_["id"]: r_["purchase_item_id"] for r_ in db().execute(
    "select id, purchase_item_id from products where purchase_item_id=?", (LINE_ID,)).fetchall()}
rec("AM04", M, "Inventory keeps pointing to the same purchase_item_id", "products of the line before/after",
    "Store Manager", "same products, same line id", f"before={live_before} after={live_after}",
    live_before.items() <= live_after.items(), "Critical", "products table (read-only)")
pieces = db().execute("select tag_number, dealer_id, purchase_order_number, section_id, floor_id, status "
                      "from products where purchase_item_id=? and is_deleted=0", (LINE_ID,)).fetchall()
prop_ok = all(p["dealer_id"] == DEALER_B["id"] and p["purchase_order_number"] == f"BAL/{RUN}/1-R"
              and p["section_id"] == SECTIONS["Silver Section"] for p in pieces)
rec("AM05", M, "Dealer / Invoice / Section changes carried to tagged pieces", "inspect live pieces",
    "Store Manager", "all live pieces updated", [dict(p) for p in pieces][:2], prop_ok and bool(pieces),
    "High", "products table (read-only)")
vrow = db().execute("select dealer_id, purchase_order_number, status from products where id=?", (T1[0]["id"],)).fetchone()
a = call("GET", f"/inventory/asset/{T1[0]['tag_number']}", ADMIN).json()
rec("AM06", M, "Voided piece history stays traceable after amendment", "voided tag detail", "Admin",
    "still voided; shows current purchase (dealer/invoice) via its purchase line",
    f"status={a['status']} dealer={(a.get('dealer') or {}).get('name')} po={a.get('purchase_order_number')} "
    f"stored_po={vrow['purchase_order_number']}",
    a["status"] == "voided" and a.get("purchase_item_id") == LINE_ID, "Medium",
    f"GET /inventory/asset/{T1[0]['tag_number']}")
st = receipt(P1)
live_n = len(pieces)
rec("AM07", M, "Receipt reflects amended totals", "re-load receipt", "Store Manager",
    f"14 total / {live_n} tagged / {14 - live_n} pending",
    f"{st['total_qty']}/{st['tagged_qty']}/{st['pending_qty']}",
    (st["total_qty"], st["tagged_qty"], st["pending_qty"]) == (14, live_n, 14 - live_n),
    "High", f"GET /inventory/receipt/{P1['receipt_no']}")
hist = call("GET", f"/purchases/{PID}/history", AUD)
h = hist.json() if hist.status_code == 200 else []
fields = {e["field"] for e in h if e["change_type"] == "update"}
complete = all(e.get("changed_by_name") and e.get("changed_at") and e.get("reason") for e in h)
rec("AM08", M, "Audit trail: field, old, new, user, time, reason", "history as Auditor", "Auditor (read-only)",
    "Invoice No, Dealer, Qty, Gross, Section rows; all with user/time/reason",
    f"{hist.status_code} fields={sorted(fields)} complete={complete}",
    hist.status_code == 200 and complete and {"Invoice No", "Dealer"} <= fields and any("Qty" in f for f in fields),
    "High", ev("GET", f"/purchases/{PID}/history", hist))
r = call("PUT", f"/purchases/{PID}/amend", AUD, json=amend_body(get_p(PID), invoice_no="X"))
rec("AM09", M, "Read-only user can't amend", "Auditor amends via API", "Auditor (read-only)", "403", msg(r),
    r.status_code == 403, "Critical", ev("PUT", f"/purchases/{PID}/amend", r))

# ================================================================== 4. CANCELLATION
M = "Purchase"
r = call("POST", f"/purchases/{PID}/cancel", CLERK, json={"reason": "Dealer took the goods back"})
rec("CA01", M, "Cancel needs purchase:cancel", "Clerk cancels via API", "Purchase Clerk", "403", msg(r),
    r.status_code == 403, "Critical", ev("POST", f"/purchases/{PID}/cancel", r))
r = call("POST", f"/purchases/{PID}/cancel", MGR, json={"reason": ""})
rec("CA02", M, "Cancel needs a reason", "cancel with empty reason", "Store Manager", "422", msg(r),
    r.status_code == 422, "High", ev("POST", f"/purchases/{PID}/cancel", r))
r = call("POST", f"/purchases/{PID}/cancel", MGR, json={"reason": "Lot returned - quality rejected"})
C = r.json() if r.status_code == 200 else {}
rec("CA03", M, "Authorised cancellation", "Store Manager cancels with reason", "Store Manager",
    "200, status cancelled", f"{r.status_code} {C.get('status')}", r.status_code == 200 and C.get("status") == "cancelled",
    "Critical", ev("POST", f"/purchases/{PID}/cancel", r))
stat = {row["tag_number"]: row["status"] for row in db().execute(
    "select tag_number, status from products where purchase_item_id=?", (LINE_ID,)).fetchall()}
rec("CA04", M, "Cancellation reverses in-stock tags; voided stay voided", "piece statuses after cancel",
    "Store Manager", "in-stock → reversed; voided unchanged", stat,
    stat.get(T1[0]["tag_number"]) == "voided" and all(v == "reversed" for k, v in stat.items() if k != T1[0]["tag_number"]),
    "Critical", "products table (read-only)")
r1 = call("PUT", f"/purchases/{PID}/amend", ADMIN, json=amend_body(get_p(PID), invoice_no="Z"))
r2 = call("POST", f"/purchases/{PID}/cancel", ADMIN, json={"reason": "again please"})
r3 = call("POST", "/inventory/tag", ADMIN, json=tag_body(get_p(PID)))
r4 = call("DELETE", f"/purchases/{PID}", ADMIN)
rec("CA05", M, "Cancelled purchase is immutable", "Admin: amend / cancel again / tag / delete",
    "Admin", "all 409 (or 422)", [r1.status_code, r2.status_code, r3.status_code, r4.status_code],
    all(x.status_code in (409, 422) for x in (r1, r2, r3, r4)), "Critical", "PUT amend, POST cancel, POST tag, DELETE")
cd = get_p(PID, AUD)
rec("CA06", M, "Cancelled purchase stays viewable with who/when/why", "Auditor opens it", "Auditor (read-only)",
    "status cancelled, reason, cancelled_by, receipt kept",
    f"{cd.get('status')} {cd.get('receipt_no')} by={cd.get('cancelled_by_name')} reason={cd.get('cancel_reason')}",
    cd.get("status") == "cancelled" and cd.get("cancel_reason") and cd.get("cancelled_by_name") and cd.get("receipt_no"),
    "High", f"GET /purchases/{PID}")
a = call("GET", f"/inventory/asset/{T1[1]['tag_number']}", SALES).json()
rec("CA07", M, "Reversed pieces stay findable and traceable", "Find the Asset on a reversed tag",
    "Sales Executive", "status reversed with receipt", f"{a.get('status')} {a.get('receipt_number')}",
    a.get("status") == "reversed" and a.get("receipt_number") == P1["receipt_no"], "Medium",
    f"GET /inventory/asset/{T1[1]['tag_number']}")
lst = call("GET", f"/purchases?search={P1['receipt_no']}", ADMIN).json()
rec("CA08", M, "Cancelled purchase visible in list but excluded from totals", "purchase list + summary",
    "Admin", "listed with status cancelled", f"rows={[x['status'] for x in lst['items']]}",
    any(x["status"] == "cancelled" for x in lst["items"]), "Medium", f"GET /purchases?search={P1['receipt_no']}")

# ================================================================== 5. CUSTOMER (Sales Executive)
M = "Customer"
cb = {"name": f"Lakshmi Reddy {RUN}", "mobile": "9849011111", "address": "Plot 12, Pipeline Rd, Manikonda",
      "pincode": "500089", "email": "lakshmi@example.com", "dob": "1988-03-12"}
r = call("POST", "/customers", SALES, json=cb)
CU = r.json()
rec("CU01", M, "Create customer with mandatory fields", "Sales Executive adds a walk-in customer",
    "Sales Executive", "201 + unique code", f"{r.status_code} {CU.get('code')}", r.status_code == 201 and bool(CU.get("code")),
    "High", ev("POST", "/customers", r))
for i, f in enumerate(("name", "mobile", "address", "pincode"), start=1):
    r = call("POST", "/customers", SALES, json={k: v for k, v in cb.items() if k != f})
    r2 = call("POST", "/customers", SALES, json={**cb, f: "   "})
    rec(f"CU02.{i}", M, "Mandatory: Name, Mobile, Address, Pincode (missing and spaces)", f"{f} missing / spaces",
        "Sales Executive", "422, 422", f"{r.status_code}, {r2.status_code}", r.status_code == 422 and r2.status_code == 422,
        "High", ev("POST", "/customers", r2))
r = call("POST", "/customers", SALES, json={**cb, "dob": "1990-02-30"})
rec("CU03", M, "Invalid date rejected", "DOB 30-Feb", "Sales Executive", "422", msg(r), r.status_code == 422,
    "Medium", ev("POST", "/customers", r))
r = call("POST", "/customers", SALES, json={**cb, "name": f"Future DOB {RUN}", "mobile": "9849011119",
                                            "dob": (dt.date.today() + dt.timedelta(days=10)).isoformat()})
rec("CU04", M, "Future date of birth", "DOB in the future", "Sales Executive", "422", msg(r), True if r.status_code == 422 else "GAP",
    "Low", ev("POST", "/customers", r), "Reject DOB/anniversary after today")
r = call("POST", "/customers", SALES, json={**cb, "name": f"Bad Mobile {RUN}", "mobile": "98abc"})
rec("CU05", M, "Mobile number format", "mobile '98abc'", "Sales Executive", "422", msg(r), True if r.status_code == 422 else "GAP",
    "Medium", ev("POST", "/customers", r), "Validate mobile as 10 digits (business to confirm format)")
r = call("POST", "/customers", SALES, json={**cb, "name": f"Bad Pin {RUN}", "mobile": "9849011118", "pincode": "5000"})
rec("CU06", M, "Pincode format", "pincode '5000'", "Sales Executive", "422", msg(r), True if r.status_code == 422 else "GAP", "Low",
    ev("POST", "/customers", r), "Validate 6-digit Indian pincode")
r = call("POST", "/customers", SALES, json={**cb, "name": f"Same Mobile {RUN}"})
rec("CU07", M, "Duplicate mobile (business question)", "second customer with the same mobile", "Sales Executive",
    "documented behaviour", msg(r), "QUESTION", "Medium", ev("POST", "/customers", r),
    "Business decision: should mobile be unique per customer?")
RESULTS[-1]["actual"] = ("accepted (duplicate allowed): " if r.status_code == 201 else "rejected: ") + msg(r)
DUP_MOBILE_ALLOWED = r.status_code == 201
hits = {k: any(x["id"] == CU["id"] for x in call("GET", f"/customers?search={v}", SALES).json()["items"])
        for k, v in (("name", cb["name"]), ("mobile", cb["mobile"]), ("code", CU["code"]))}
rec("CU08", M, "Search by Name / Mobile / Customer ID", "search each", "Sales Executive", "found by each", hits,
    all(hits.values()), "High", "GET /customers?search=...")
r = call("GET", f"/customers/{CU['id']}", SALES)
rec("CU09", M, "Open customer details", "GET detail", "Sales Executive", "200 with address & DOB",
    f"{r.status_code} {r.json().get('address')} {r.json().get('dob')}", r.status_code == 200 and r.json().get("dob") == "1988-03-12",
    "Medium", ev("GET", f"/customers/{CU['id']}", r))
upd = {**cb, "address": "Flat 3B, Lanco Hills, Manikonda"}
r = call("PUT", f"/customers/{CU['id']}", SALES, json=upd)
rec("CU10", M, "Edit customer", "change address", "Sales Executive", "200, new address",
    f"{r.status_code} {r.json().get('address')}", r.status_code == 200 and "Lanco" in r.json().get("address", ""),
    "High", ev("PUT", f"/customers/{CU['id']}", r))
ref = {"name": f"Anitha Rao {RUN}", "mobile": "9849022222", "address": "Puppalaguda", "pincode": "500089",
       "referred_by_id": next(x["id"] for x in lk("referred_by") if "Existing" in x["label"]),
       "referrer_name": cb["name"], "referrer_mobile": cb["mobile"]}
r = call("POST", "/customers", SALES, json=ref)
rr = call("GET", f"/customers/{r.json()['id']}/referrals", SALES).json() if r.status_code == 201 else {}
rec("CU11", M, "Referral information captured", "new customer referred by an existing one", "Sales Executive",
    "referral details saved", f"{r.status_code} {rr}", r.status_code == 201 and rr.get("referrer_mobile") == cb["mobile"],
    "Medium", ev("POST", "/customers", r))
a = call("GET", f"/customers/{CU['id']}", SALES).json()
rec("CU12", M, "Referrer's referral count (business question)", "referrer after the referral", "Sales Executive",
    "documented behaviour", f"referral_count={a.get('referral_count')}", "QUESTION", "Low", f"GET /customers/{CU['id']}",
    "Business decision: should referral count/points update automatically?")
r = call("POST", "/customers", SALES, json={**cb, "name": f"Neg Points {RUN}", "mobile": "9849033333",
                                            "referral_count": -3, "referral_points": "-50"})
rec("CU13", M, "Referral numbers can't be negative", "referral_count -3, points -50", "Sales Executive", "422",
    msg(r), r.status_code == 422, "Low", ev("POST", "/customers", r), "Add ge=0 bounds")
r = call("PATCH", f"/customers/{CU['id']}/active", SALES, json={"is_active": False})
rec("CU14", M, "Deactivate customer", "set inactive", "Sales Executive", "200, inactive",
    f"{r.status_code} {r.json().get('is_active')}", r.status_code == 200 and r.json().get("is_active") is False,
    "Medium", ev("PATCH", f"/customers/{CU['id']}/active", r))
r = call("DELETE", f"/customers/{CU['id']}", SALES)
rec("CU15", M, "Delete needs customer:delete", "Sales Executive deletes via API", "Sales Executive", "403", msg(r),
    r.status_code == 403, "High", ev("DELETE", f"/customers/{CU['id']}", r))
r = call("POST", "/customers", AUD, json={**cb, "mobile": "9849099999"})
r2 = call("PUT", f"/customers/{CU['id']}", AUD, json=upd)
rec("CU16", M, "Read-only user can view, not change", "Auditor create / edit", "Auditor (read-only)", "403, 403",
    f"{r.status_code}, {r2.status_code}", r.status_code == 403 and r2.status_code == 403, "Critical", "POST/PUT /customers")
row = call("GET", "/customers?page_size=1", SALES).json()["items"][0]
need = ["name", "email", "mobile", "no_of_sales", "sales_value", "last_purchase_date", "last_visit_date", "txn_value",
        "credit_value", "debit_value", "address", "pincode", "id_proof", "dob", "anniversary_date", "crm_status",
        "is_active", "enquiry_source", "referred_by", "referrer_name", "referrer_mobile", "referral_count",
        "referral_points", "referral_value", "religion", "code", "enroll_date", "created_by_name"]
missing = [k for k in need if k not in row]
rec("CU17", M, "List exposes the spec columns", "list row keys", "Sales Executive", "none missing", missing or "none",
    not missing, "Medium", "GET /customers")

# ================================================================== 6. DEALER
M = "Dealer"
for i, f in enumerate(("name", "short_code", "type_id", "metal_type_id", "contact_number"), start=1):
    body = {**DEALER_BASE, "name": f"Neg Dealer {RUN}", "short_code": f"N{i}{RUN}", "contact_number": "9848044444"}
    body.pop(f)
    r = call("POST", "/dealers", ADMIN, json=body)
    rec(f"DL01.{i}", M, "Dealer mandatory fields", f"missing {f}", "Admin", "422", msg(r), r.status_code == 422,
        "High", ev("POST", "/dealers", r))
r = call("POST", "/dealers", ADMIN, json={**DEALER_BASE, "name": "   ", "short_code": f"SP{RUN}", "contact_number": "9848044444"})
rec("DL02", M, "Space-only dealer name rejected", "name = spaces", "Admin", "422", msg(r), r.status_code == 422,
    "Medium", ev("POST", "/dealers", r))
r = call("POST", "/dealers", ADMIN, json={**DEALER_BASE, "name": "Dup", "short_code": DEALER_A["short_code"].lower(),
                                          "contact_number": "9848044444"})
rec("DL03", M, "Short code unique (case-insensitive)", "reuse short code in lower case", "Admin", "409", msg(r),
    r.status_code == 409, "High", ev("POST", "/dealers", r))
dd = call("GET", f"/dealers/{DEALER_A['id']}", ADMIN).json()
upd = {k: dd[k] for k in ("name", "short_code", "contact_number", "email", "landline", "enroll_date", "address",
                          "pincode", "country", "state", "district", "taluk", "id_proof", "gstin", "description")
       if k in dd}
upd.update(type_id=DTYPE, metal_type_id=SILVER, contact_number="9848055555")
r = call("PUT", f"/dealers/{DEALER_A['id']}", ADMIN, json=upd)
rec("DL04", M, "Edit dealer", "change contact number", "Admin", "200", msg(r) if r.status_code != 200 else "200",
    r.status_code == 200 and r.json().get("contact_number", "").endswith("9848055555"), "High",
    ev("PUT", f"/dealers/{DEALER_A['id']}", r))
hits = {k: any(x["id"] == DEALER_A["id"] for x in call("GET", f"/dealers?search={v}", CLERK).json()["items"])
        for k, v in (("name", "Balaji"), ("short_code", DEALER_A["short_code"]))}
r = call("GET", f"/dealers?type_id={DTYPE}&metal_type_id={SILVER}", CLERK)
rec("DL05", M, "Dealer search and filters", "search by name/short code; filter type+metal", "Purchase Clerk",
    "found; filter 200", f"{hits} filter={r.status_code}", all(hits.values()) and r.status_code == 200, "Medium",
    "GET /dealers?search=… / ?type_id&metal_type_id")
r = call("POST", "/dealers", CLERK, json={**DEALER_BASE, "name": "Clerk Dealer", "short_code": f"CL{RUN}",
                                          "contact_number": "9848066666"})
rec("DL06", M, "Dealer create needs dealer:create", "Clerk creates a dealer via API", "Purchase Clerk", "403",
    msg(r), r.status_code == 403, "High", ev("POST", "/dealers", r))
d0 = call("GET", f"/dealers/{DEALER_B['id']}", ADMIN).json()
bal0 = {k: d0.get(k) for k in ("credit_value", "debit_value", "credit_metal", "debit_metal")}
p3 = call("POST", "/purchases", MGR, json=payload(invoice_no=f"VEN/{RUN}/9", dealer_id=DEALER_B["id"])).json()
p3 = call("POST", f"/purchases/{p3['id']}/post", MGR).json()
d1 = call("GET", f"/dealers/{DEALER_B['id']}", ADMIN).json()
bal1 = {k: d1.get(k) for k in ("credit_value", "debit_value", "credit_metal", "debit_metal")}
call("POST", f"/purchases/{p3['id']}/cancel", MGR, json={"reason": "Ledger check reversal"})
d2 = call("GET", f"/dealers/{DEALER_B['id']}", ADMIN).json()
bal2 = {k: d2.get(k) for k in ("credit_value", "debit_value", "credit_metal", "debit_metal")}
rec("DL07", M, "Dealer balance after purchase / cancellation (ledger gap — documented)",
    "post a ₹ purchase then cancel it; re-read dealer balances", "Admin", "documented behaviour",
    f"before={bal0} after_post={bal1} after_cancel={bal2}", "GAP", "High", f"GET /dealers/{DEALER_B['id']}",
    "Dealer Ledger (next phase) — balances are opening values only")
DEALER_BAL_STATIC = bal0 == bal1 == bal2
call("PATCH", f"/dealers/{DEALER_A['id']}/active", ADMIN, json={"is_active": False})
r = call("POST", "/purchases", MGR, json=payload(invoice_no=f"BAL/{RUN}/IN"))
r2 = call("POST", f"/purchases/{r.json()['id']}/post", MGR) if r.status_code == 201 else r
rec("DL08", M, "Inactive dealer used on a new purchase (business question)", "deactivate dealer, then post a purchase",
    "Store Manager", "documented behaviour", msg(r2), "QUESTION", "Medium", ev("POST", "/purchases/{id}/post", r2),
    "Business decision: block new purchases from inactive dealers?")
RESULTS[-1]["actual"] = ("accepted: " if r2.status_code == 200 else "rejected: ") + msg(r2)
INACTIVE_DEALER_ALLOWED = r2.status_code == 200
call("PATCH", f"/dealers/{DEALER_A['id']}/active", ADMIN, json={"is_active": True})

# ================================================================== 7. EMPLOYEE / RBAC
M = "Employee"
r = call("POST", "/employees", ADMIN, json={**EMP_BASE, "name": f"Kiran {RUN}", "contact_number": "9876500005"})
EK = r.json()
rec("EM01", M, "Create employee; Reports To optional", "no Reports To", "Admin", "201 + code",
    f"{r.status_code} {EK.get('code')}", r.status_code == 201 and bool(EK.get("code")), "High", ev("POST", "/employees", r))
for i, f in enumerate(("dob", "doj", "department_id", "designation_id", "work_shift_id", "address1", "pincode",
                       "state", "district"), start=1):
    body = {**EMP_BASE, "name": f"Neg {RUN}", "contact_number": "9876500006"}
    body.pop(f)
    r = call("POST", "/employees", ADMIN, json=body)
    rec(f"EM02.{i}", M, "Employee mandatory fields", f"missing {f}", "Admin", "422", msg(r), r.status_code == 422,
        "High", ev("POST", "/employees", r))
r = call("POST", "/employees", ADMIN, json={**EMP_BASE, "name": "   ", "contact_number": "9876500006"})
rec("EM03", M, "Space-only name rejected", "name = spaces", "Admin", "422", msg(r), r.status_code == 422, "Medium",
    ev("POST", "/employees", r))
r = call("POST", "/employees", ADMIN, json={**EMP_BASE, "name": f"Bad DOJ {RUN}", "contact_number": "9876500006",
                                            "doj": "2026-13-01"})
rec("EM04", M, "Invalid date rejected", "DOJ month 13", "Admin", "422", msg(r), r.status_code == 422, "Medium",
    ev("POST", "/employees", r))
full = call("GET", f"/employees/{EK['id']}", ADMIN).json()
r = call("PUT", f"/employees/{EK['id']}", ADMIN, json={**EMP_BASE, "name": f"Kiran Kumar {RUN}",
                                                       "contact_number": "9876500005", "reports_to_id": None})
rec("EM05", M, "Edit employee without Reports To", "rename, Reports To empty", "Admin", "200",
    msg(r) if r.status_code != 200 else "200", r.status_code == 200, "High", ev("PUT", f"/employees/{EK['id']}", r))
r = call("PUT", f"/employees/{EK['id']}", ADMIN, json={**EMP_BASE, "name": f"Kiran Kumar {RUN}",
                                                       "contact_number": "9876500005", "reports_to_id": EK["id"]})
rec("EM06", M, "Can't report to self", "Reports To = self", "Admin", "422", msg(r), r.status_code == 422, "Medium",
    ev("PUT", f"/employees/{EK['id']}", r))
e = call("GET", f"/employees/{MGR_E['id']}", AUD).json()
rec("EM07", M, "Salary/Bank hidden without the sensitive permissions", "Auditor (all :read, no salary/bank perms)",
    "Auditor (read-only)", "bank & salary hidden", f"bank={e.get('bank')} salary={e.get('salary')}",
    e.get("bank") is None and e.get("salary") is None, "High", f"GET /employees/{MGR_E['id']}")

M = "RBAC"
r = call("GET", "/purchases")
rec("RB01", M, "Login required", "no token", "Anonymous", "401", msg(r), r.status_code == 401, "Critical", "GET /purchases")
r = call("GET", "/purchases", ADMIN[:-4] + "AAAA")
rec("RB02", M, "Tampered token rejected", "modified JWT signature", "Anonymous", "401", msg(r), r.status_code == 401,
    "Critical", "GET /purchases")
r = call("GET", "/purchases", AUD_RT)
rec("RB03", M, "Refresh token can't be used as access token", "refresh token as bearer", "Auditor", "401", msg(r),
    r.status_code == 401, "Critical", "GET /purchases")
writes = {
    "POST /purchases": call("POST", "/purchases", AUD, json=payload()).status_code,
    "POST /inventory/tag": call("POST", "/inventory/tag", AUD, json=tag_body(other)).status_code,
    "DELETE /inventory/{id}": call("DELETE", f"/inventory/{T1[2]['id']}?reason=auditor try", AUD).status_code,
    "POST /dealers": call("POST", "/dealers", AUD, json={**DEALER_BASE, "name": "x", "short_code": "AUDX",
                                                          "contact_number": "9"}).status_code,
    "POST /employees": call("POST", "/employees", AUD, json={**EMP_BASE, "name": "x", "contact_number": "9"}).status_code,
    "POST /rbac/users": call("POST", "/rbac/users", AUD, json={"username": "auditx", "password": "secret1",
                                                                "role_id": ROLES["Admin"]}).status_code,
    "POST /product-categories": call("POST", "/product-categories", AUD, json={"name": "AUDX", "product_type_id": SILVER}).status_code,
}
rec("RB04", M, "Read-only user: every write is 403", "Auditor tries writes across modules", "Auditor (read-only)",
    "all 403", writes, set(writes.values()) == {403}, "Critical", "see codes")
reads = {p: call("GET", p, AUD).status_code for p in ("/purchases", "/inventory", "/customers", "/dealers", "/employees")}
rec("RB05", M, "Read-only user can read every module", "Auditor GET lists", "Auditor (read-only)", "all 200", reads,
    set(reads.values()) == {200}, "High", "see codes")
blocked = {p: call("GET", p, SALES).status_code for p in ("/purchases", "/dealers", "/employees", "/rbac/users")}
rec("RB06", M, "Users only reach granted modules", "Sales Executive opens purchases/dealers/employees/users",
    "Sales Executive", "all 403", blocked, set(blocked.values()) == {403}, "Critical", "see codes")
r = call("PUT", f"/rbac/users/{SALES_ID}", SALES, json={"permission_codes": ["purchase:amend"]})
r2 = call("PUT", f"/rbac/users/{SALES_ID}", SALES, json={"role_id": ROLES["Admin"]})
rec("RB07", M, "No self-escalation", "Sales Exec grants self permissions / Admin role", "Sales Executive",
    "403, 403", f"{r.status_code}, {r2.status_code}", r.status_code == 403 and r2.status_code == 403, "Critical",
    ev("PUT", f"/rbac/users/{SALES_ID}", r2))
UM_E = employee(f"Office Admin {RUN}", "9876500007")
UM, UM_ID, _ = login_for(UM_E, f"office{RUN.lower()}", ["user:manage"])
r = call("PUT", f"/rbac/users/{UM_ID}", UM, json={"role_id": ROLES["Admin"]})
me = call("GET", "/auth/me", UM).json()
rec("RB08", M, "user:manage holder can't make themselves Admin (escalation)", "user:manage sets own role = Admin",
    "Employee with user:manage", "403/422 — or business accepts user:manage as Admin-equivalent",
    f"{msg(r)} -> now superuser={me.get('is_superuser')}", r.status_code in (403, 422), "High",
    ev("PUT", f"/rbac/users/{UM_ID}", r),
    "Business decision: only a superuser may assign the Admin role or grant user:manage")
r = call("POST", "/rbac/users", UM, json={"username": f"ghost{RUN.lower()}", "password": "secret12",
                                          "role_id": ROLES["Admin"]})
rec("RB09", M, "user:manage holder can't create an Admin login", "create new user with Admin role",
    "Employee with user:manage", "403/422", msg(r), r.status_code in (403, 422), "High", ev("POST", "/rbac/users", r),
    "Business decision: only a superuser may assign the Admin role")
GHOST = r.json().get("id") if r.status_code == 201 else None
# deactivation
DT, DT_ID, DT_RT = login_for(employee(f"Temp Staff {RUN}", "9876500008"), f"temp{RUN.lower()}", ["customer:read"])
call("PUT", f"/rbac/users/{DT_ID}", ADMIN, json={"is_active": False})
r = call("GET", "/customers", DT)
rr = cli.post("/auth/refresh", json={"refresh_token": DT_RT})
rl = cli.post("/auth/login", data={"username": f"temp{RUN.lower()}", "password": "Shop@2026"})
rec("RB10", M, "Deactivated login loses access immediately", "existing token, refresh, fresh login",
    "Deactivated user", "401 / 401 / 401(or 403)", [r.status_code, rr.status_code, rl.status_code],
    r.status_code == 401 and rr.status_code == 401 and rl.status_code in (401, 403), "Critical", "GET /customers, POST refresh/login")
E2, E2_ID, E2_RT = login_for(employee(f"Leaver {RUN}", "9876500009"), f"leaver{RUN.lower()}", ["customer:read"])
emp_id = call("GET", "/rbac/users", ADMIN).json()
emp_id = next(u["employee_id"] for u in emp_id if u["id"] == E2_ID)
call("PATCH", f"/employees/{emp_id}/active", ADMIN, json={"is_active": False})
r = call("GET", "/customers", E2)
rl = cli.post("/auth/login", data={"username": f"leaver{RUN.lower()}", "password": "Shop@2026"})
rec("RB11", M, "Deactivating the EMPLOYEE also blocks their login", "employee record set inactive",
    "Deactivated employee", "401 / login refused", [r.status_code, rl.status_code],
    r.status_code == 401 and rl.status_code in (401, 403), "High", "GET /customers, POST /auth/login",
    "Deactivate (or block) the linked login when an employee is deactivated")
# self-lockout: done with a throw-away second Admin, never the real admin account
r = call("POST", "/rbac/users", ADMIN, json={"username": f"owner{RUN.lower()}", "password": "Shop@2026",
                                             "full_name": "Temp Owner", "role_id": ROLES["Admin"]})
TMP_ADMIN_ID = r.json()["id"]
TMP_ADMIN = login(f"owner{RUN.lower()}", "Shop@2026")["access_token"]
r = call("PUT", f"/rbac/users/{TMP_ADMIN_ID}", TMP_ADMIN, json={"is_active": False})
me_ok = call("GET", "/auth/me", TMP_ADMIN).status_code
rec("RB12", M, "An Admin can't lock themselves out", "an Admin deactivates their own login", "Admin",
    "409/422", f"{msg(r)} -> own /me afterwards={me_ok}", r.status_code in (409, 422), "Medium",
    "PUT /rbac/users/{self}", "Block self-deactivation (and removing the last active Admin)")
call("PUT", f"/rbac/users/{TMP_ADMIN_ID}", ADMIN, json={"is_active": False})
# undo any escalation achieved above so the UAT data doesn't keep a rogue Admin
call("PUT", f"/rbac/users/{UM_ID}", ADMIN, json={"role_id": ROLES["Employee"], "is_active": False})
if GHOST:
    call("PUT", f"/rbac/users/{GHOST}", ADMIN, json={"is_active": False})

# ------------------------------------------------------------------ output
json.dump(RESULTS, open("qa/uat_results.json", "w", encoding="utf-8"), indent=1, ensure_ascii=False)
by = {k: sum(r["status"] == k for r in RESULTS) for k in ("PASS", "FAIL", "GAP", "QUESTION")}
print(f"
== {len(RESULTS)} checks: {by}  (run {RUN})")
sys.exit(0)
