"""Silvix ERP — comprehensive QA campaign: LIVE API harness (test-only).

Runs against the RUNNING development backend (default http://127.0.0.1:8000, override with
SILVIX_QA_BASE_URL) and the development database backend/silvix.db. Every record it creates
is labelled with the run id (MANUAL-QA-AUTO-<run>) and nothing is cleaned up. Existing
non-QA records are only READ. Never point it at a production system.

Database state is verified with READ-ONLY sqlite connections (mode=ro).

Credentials come from the environment (see qa_secrets.py and README.md); the generated
QA-user passwords are written outside the repository, and the HTTP log is redacted.

Usage (from backend/):
    set SILVIX_QA_ADMIN_PASSWORD=...   (PowerShell: $env:SILVIX_QA_ADMIN_PASSWORD = "...")
    .venv/Scripts/python.exe qa/reports/harness/live_api_campaign.py <RUN_ID>
"""
import asyncio
import datetime as dt
import json
import os
import secrets
import sqlite3
import sys
import time
import traceback
from decimal import ROUND_HALF_UP, Decimal

import httpx

from qa_secrets import admin_credentials, qa_users_file, redact

BASE = os.environ.get("SILVIX_QA_BASE_URL", "http://127.0.0.1:8000").rstrip("/") + "/api"
DEAD = "http://127.0.0.1:8009/api"  # nothing listens here: a request that never reaches the server
HERE = os.path.dirname(os.path.abspath(__file__))
BACKEND = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
EVID = os.path.join(BACKEND, "qa", "reports", "evidence")
DB_PATH = os.path.join(BACKEND, "silvix.db")

RUN = sys.argv[1]  # e.g. MANUAL-QA-AUTO-20261130-K7
SFX = RUN.rsplit("-", 1)[-1].upper()  # short suffix used where names must be short


def new_tag(t: str) -> bool:
    """A Tag Number in the 2026-12-16 format: 8 digits, first not 0, last = Luhn check digit."""
    if len(t) != 8 or not t.isascii() or not t.isdigit() or t[0] == "0":
        return False
    total = 0
    for i, ch in enumerate(reversed(t)):
        d = int(ch) * (2 if i % 2 else 1)
        total += d - 9 if d > 9 else d
    return total % 10 == 0
TODAY = dt.date.today()
STATE_FILE = os.path.join(EVID, f"live_state_{SFX}.json")
RESULTS_FILE = os.path.join(EVID, f"live_api_results_{SFX}.json")
HTTP_LOG = open(os.path.join(EVID, f"live_api_http_log_{SFX}.jsonl"), "a", encoding="utf-8")

RESULTS: list[dict] = []
STATE: dict = {"run": RUN, "created": {}}
Q2 = Decimal("0.01")
Q3 = Decimal("0.001")


def hu(v) -> Decimal:
    """Approved money convention: two decimals, ROUND_HALF_UP."""
    return Decimal(v).quantize(Q2, rounding=ROUND_HALF_UP)


def D(v) -> Decimal:
    return Decimal(str(v))


# ------------------------------------------------------------------ recording
def record(tid, module, scenario, pre, expected, actual, status, evidence, notes="", **extra):
    RESULTS.append(dict(id=tid, module=module, scenario=scenario, preconditions=pre,
                        expected=expected, actual=actual, status=status, evidence=evidence,
                        notes=notes, method=extra.pop("method", "Live API"), **extra))
    mark = {"PASS": ".", "FAIL": "F"}.get(status, status[0])
    print(f"[{mark}] {tid} {status} — {scenario}")


def case(tid, module, scenario, pre, expected, method="Live API"):
    """Decorator: the function returns (passed: bool, actual: str, evidence: str[, notes])."""
    def deco(fn):
        try:
            out = fn()
            ok, actual, evidence = out[0], out[1], out[2]
            notes = out[3] if len(out) > 3 else ""
            record(tid, module, scenario, pre, expected, actual, "PASS" if ok else "FAIL",
                   evidence, notes, method=method)
        except Exception as e:  # noqa: BLE001 — a harness/runtime error is reported, never hidden
            record(tid, module, scenario, pre, expected,
                   f"Harness exception: {type(e).__name__}: {e}", "BLOCKED",
                   traceback.format_exc()[-1500:], "Execution error — see evidence", method=method)
        return fn
    return deco


# ------------------------------------------------------------------ http
class Api:
    def __init__(self, token: str | None, who: str):
        self.token, self.who = token, who

    def req(self, method, path, *, base=BASE, key=None, headers=None, timeout=60, **kw):
        h = dict(headers or {})
        if self.token:
            h["Authorization"] = f"Bearer {self.token}"
        if key is not None:
            h["Idempotency-Key"] = key
        t0 = time.time()
        r = httpx.request(method, base + path, headers=h, timeout=timeout, **kw)
        body = None
        try:
            body = r.json()
        except Exception:  # noqa: BLE001
            body = r.text[:500]
        HTTP_LOG.write(json.dumps({
            "t": dt.datetime.now().isoformat(timespec="milliseconds"), "who": self.who,
            "method": method, "path": path, "key": key, "status": r.status_code,
            "replayed": r.headers.get("Idempotent-Replayed"), "ms": int((time.time() - t0) * 1000),
            "request": redact(kw.get("json") if "json" in kw else kw.get("params")),
            "response": redact(body),
        }, default=str) + "\n")
        r.body = body
        return r

    def get(self, p, **kw): return self.req("GET", p, **kw)
    def post(self, p, **kw): return self.req("POST", p, **kw)
    def put(self, p, **kw): return self.req("PUT", p, **kw)
    def delete(self, p, **kw): return self.req("DELETE", p, **kw)


def login(username, password) -> str:
    r = httpx.post(BASE + "/auth/login", data={"username": username, "password": password}, timeout=30)
    assert r.status_code == 200, (username, r.status_code, r.text)
    return r.json()["access_token"]


def db():
    c = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True, timeout=15)
    c.row_factory = sqlite3.Row
    return c


def q1(sql, *a):
    with db() as c:
        return c.execute(sql, a).fetchone()


def qa(sql, *a):
    with db() as c:
        return c.execute(sql, a).fetchall()


def n_products(item_id, live_only=True):
    extra = " and is_deleted=0" if live_only else ""
    return q1(f"select count(*) from products where purchase_item_id=?{extra}", item_id)[0]


def n_records(key):
    return q1("select count(*) from inventory_tag_requests where idempotency_key=?", key)[0]


def n_tag_audits(item_id):
    return q1("select count(*) from audit_logs where action='tag' and entity_type='purchase_item' and entity_id=?",
              str(item_id))[0] if _audit_id_is_text() else q1(
        "select count(*) from audit_logs where action='tag' and entity_type='purchase_item' and entity_id=?", item_id)[0]


_AUDIT_TEXT = None


def _audit_id_is_text():
    global _AUDIT_TEXT
    if _AUDIT_TEXT is None:
        t = [r[2] for r in qa("pragma table_info(audit_logs)") if r[1] == "entity_id"]
        _AUDIT_TEXT = bool(t) and "CHAR" in t[0].upper()
    return _AUDIT_TEXT


def new_key(tag=""):
    return f"qa-{SFX}-{tag}-{secrets.token_hex(6)}"


def err(r):
    b = r.body if isinstance(r.body, dict) else {}
    return b.get("code") or (b.get("detail") if isinstance(b.get("detail"), str) else None) or str(b)[:160]


def short(r):
    b = r.body
    if isinstance(b, dict):
        msg = b.get("message") or b.get("detail")
        if isinstance(msg, list):
            msg = "; ".join(f"{'.'.join(str(x) for x in m.get('loc', []))}: {m.get('msg')}" for m in msg)[:300]
        return f"HTTP {r.status_code} code={b.get('code')} msg={str(msg)[:300]}"
    return f"HTTP {r.status_code} {str(b)[:200]}"


# ------------------------------------------------------------------ setup
def setup():
    admin_user, admin_pw = admin_credentials()
    A = Api(login(admin_user, admin_pw), admin_user)
    S = STATE
    today = TODAY.isoformat()

    def mk(path, body, label):
        r = A.post(path, json=body)
        assert r.status_code == 201, (path, r.status_code, r.body)
        S["created"].setdefault(label, []).append(r.body["id"])
        return r.body["id"]

    S["dealer_a"] = mk("/dealers", {"name": f"{RUN} Dealer A", "short_code": f"QA{SFX}A", "type_id": 56,
                                    "metal_type_id": 12, "contact_number": "9000000001", "enroll_date": today}, "dealers")
    S["dealer_b"] = mk("/dealers", {"name": f"{RUN} Dealer B", "short_code": f"QA{SFX}B", "type_id": 56,
                                    "metal_type_id": 12, "contact_number": "9000000002", "enroll_date": today}, "dealers")
    S["cat_bangles"] = mk("/product-categories", {"name": f"Bangles {RUN}", "product_type_id": 12}, "categories")
    S["sub_bangle"] = mk("/product-subcategories", {"name": f"Bangle {RUN}", "category_id": S["cat_bangles"],
                                                    "product_type_id": 12, "tag_prefix": f"QB{SFX}",
                                                    "short_code": f"QB{SFX}"}, "subcategories")
    S["cat_anklets"] = mk("/product-categories", {"name": f"Anklets {RUN}", "product_type_id": 12}, "categories")
    S["sub_anklet"] = mk("/product-subcategories", {"name": f"Anklet {RUN}", "category_id": S["cat_anklets"],
                                                    "product_type_id": 12, "tag_prefix": f"QK{SFX}",
                                                    "short_code": f"QK{SFX}"}, "subcategories")
    full = ["inventory:read", "inventory:create", "inventory:delete", "purchase:read", "purchase:create",
            "purchase:update", "purchase:post", "purchase:amend", "purchase:cancel", "purchase:delete",
            "product_meta:read", "dealer:read"]
    users = {
        "creator": full,
        "creator2": full,
        "reader": ["inventory:read", "purchase:read", "product_meta:read"],
        "noinv": ["purchase:read", "product_meta:read", "dealer:read"],
        "nometa": [p for p in full if p != "product_meta:read"],
        "noamend": [p for p in full if p not in ("purchase:amend", "purchase:cancel")],
        "inactive": ["inventory:read"],
    }
    creds = []
    S["users"] = {}
    for role, perms in users.items():
        uname = f"qa{SFX.lower()}_{role}"
        pwd = secrets.token_urlsafe(12)
        r = A.post("/rbac/users", json={"username": uname, "password": pwd, "full_name": f"{RUN} {role}",
                                        "role_id": 2, "permission_codes": perms})
        assert r.status_code == 201, (uname, r.status_code, r.body)
        S["users"][role] = {"id": r.body["id"], "username": uname, "perms": perms}
        S["created"].setdefault("users", []).append(r.body["id"])
        creds.append(f"{uname}: {pwd}")
        S["users"][role]["_pw"] = pwd
    users_file = qa_users_file(SFX)  # outside version control (default: git-ignored backend/backups/)
    os.makedirs(os.path.dirname(users_file), exist_ok=True)
    with open(users_file, "w", encoding="utf-8") as f:
        f.write(f"QA users of {RUN} (development DB only)\n" + "\n".join(creds) + "\n")
    return A


# ------------------------------------------------------------------ purchase helpers
def piece_line(qty, rate, **kw):
    S = STATE
    d = {"transaction_type": "piece", "category_id": S["cat_bangles"], "subcategory_id": S["sub_bangle"],
         "section_id": 3, "pcs": qty, "piece_rate": str(rate), "piece_rate_units": "flat"}
    d.update(kw)
    return d


def gm_line(pcs, gross, purity="92.5", **kw):
    S = STATE
    d = {"transaction_type": "gm", "category_id": S["cat_anklets"], "subcategory_id": S["sub_anklet"],
         "section_id": 8, "pcs": pcs, "gross_wt": str(gross), "net_wt": str(gross), "purity": str(purity),
         "calc_type": "Touch in %", "rate_per_gram": "100"}
    d.update(kw)
    return d


def header(tag, items, **kw):
    d = {"invoice_no": f"{RUN}-{tag}", "dealer_id": STATE["dealer_a"], "product_type_id": 12,
         "txn_type": "Value", "business_model": "Credit", "transaction_date": TODAY.isoformat(),
         "credit_date": TODAY.isoformat(), "bill_value_by": "Net Weight & Value",
         "remark": RUN, "items": items}
    d.update(kw)
    return d


def resubmit(detail, **over):
    """A PUT/amend body built from a purchase detail (lines keep their ids)."""
    keys = ["invoice_no", "dealer_id", "product_type_id", "received_type", "txn_type", "txn_adjust_type",
            "business_model", "cr_days", "credit_date", "transaction_date", "bill_value_by", "hallmark_charge",
            "hm_tax_pct", "current_rate", "tax_detail_id", "round_off", "tcs_collected", "payment_mode",
            "remark", "tds_applicable_amt", "tds_slab_pct"]
    body = {k: detail[k] for k in keys}
    items = []
    for it in detail["items"]:
        items.append({
            "id": it["id"], "hsn_id": (it["hsn"] or {}).get("id"),
            "category_id": (it["category"] or {}).get("id"), "subcategory_id": (it["subcategory"] or {}).get("id"),
            "section_id": (it["section"] or {}).get("id"), "transaction_type": it["transaction_type"],
            **{k: it[k] for k in ["pcs", "gross_wt", "net_wt", "purity", "misc_cost", "stone_cost", "calc_type",
                                  "wastage", "wst_type", "touch_pct", "mc_value", "mc_units", "piece_rate",
                                  "piece_rate_units", "rate_per_gram", "remark"]},
            "tax_id": (it["tax"] or {}).get("id"),
        })
    body["items"] = items
    body.update(over)
    return body


def create(A, body, label="purchases"):
    r = A.post("/purchases", json=body)
    if r.status_code == 201:
        STATE["created"].setdefault(label, []).append(r.body["id"])
    return r


def create_posted(A, tag, items, **kw):
    r = create(A, header(tag, items, **kw))
    assert r.status_code == 201, short(r)
    p = A.post(f"/purchases/{r.body['id']}/post")
    assert p.status_code == 200, short(p)
    STATE["created"].setdefault("receipts", []).append(p.body["receipt_no"])
    return p.body


def tag(A, receipt, item_id, *, qty=None, items=None, key=None, **kw):
    body = {"receipt_no": receipt, "purchase_item_id": item_id}
    if qty is not None:
        body["quantity"] = qty
    if items is not None:
        body["items"] = items
    body.update(kw)
    key = key or new_key("t")
    r = A.post("/inventory/tag", json=body, key=key)
    if r.status_code == 201 and isinstance(r.body, dict):
        STATE["created"].setdefault("tags", []).extend(c["tag_number"] for c in r.body["created"])
    return r, key, body


def line(detail, n):
    return detail["items"][n]


# ================================================================== A. PURCHASES
def section_purchases(A):
    M = "Purchase"
    S = STATE

    @case("PUR-001", M, "Create a new gm purchase (draft)", "QA dealer/category; gm line 2 pcs 10.000 g 92.5%",
          "201; status draft; no Receipt No; line transaction_type 'gm'; values computed server-side")
    def _():
        r = create(A, header("P001", [gm_line(2, "10.000")]))
        it = r.body["items"][0]
        ok = (r.status_code == 201 and r.body["status"] == "draft" and r.body["receipt_no"] is None
              and it["transaction_type"] == "gm" and D(it["pure_wt"]) == D("9.250"))
        return ok, f"{short(r)}; status={r.body.get('status')} receipt={r.body.get('receipt_no')} tt={it['transaction_type']} pure_wt={it['pure_wt']}", f"purchase id {r.body.get('id')}"

    @case("PUR-002", M, "Create a new Piece purchase (draft)", "Piece line 4 pcs @ 250",
          "201; line transaction_type 'piece'; Tot P.Rate 1000.00; no weight figures")
    def _():
        r = create(A, header("P002", [piece_line(4, "250")]))
        it = r.body["items"][0]
        ok = (r.status_code == 201 and it["transaction_type"] == "piece" and D(it["tot_piece_rate"]) == 1000
              and D(it["pure_wt"]) == 0 and D(it["gross_wt"]) == 0)
        return ok, f"{short(r)}; tt={it['transaction_type']} tot_piece_rate={it['tot_piece_rate']} sub_total={it['sub_total']} pure={it['pure_wt']}", f"purchase id {r.body.get('id')}"

    @case("PUR-003", M, "Mixed Piece + gm rows in one purchase", "1 Piece row (3 @ 100) + 1 gm row",
          "201; each row keeps its own Transaction Type and pricing method")
    def _():
        r = create(A, header("P003", [piece_line(3, "100"), gm_line(1, "5.000")]))
        a, b = r.body["items"]
        ok = r.status_code == 201 and a["transaction_type"] == "piece" and b["transaction_type"] == "gm" \
            and D(a["tot_piece_rate"]) == 300 and D(b["tot_piece_rate"]) == 0 and D(b["pure_wt"]) == D("4.625")
        return ok, f"{short(r)}; row1 {a['transaction_type']} tpr={a['tot_piece_rate']}; row2 {b['transaction_type']} pure={b['pure_wt']}", f"purchase id {r.body.get('id')}"

    @case("PUR-004", M, "Default Transaction Type of a new row (omitted in request)", "gm-style row without transaction_type",
          "New line saved as 'gm' (never legacy)")
    def _():
        ln = gm_line(1, "3.000"); ln.pop("transaction_type")
        r = create(A, header("P004", [ln]))
        tt = r.body["items"][0]["transaction_type"] if r.status_code == 201 else None
        return r.status_code == 201 and tt == "gm", f"{short(r)}; transaction_type={tt}", f"purchase id {r.body.get('id')}"

    bad_piece = {"gross_wt": "Gross Wt", "net_wt": "Net Wt", "purity": "Purity %", "misc_cost": "Misc Cost",
                 "wastage": "Wastage", "touch_pct": "Touch %", "mc_value": "MC Value", "rate_per_gram": "Rate/Grm"}

    @case("PUR-005", M, "Piece row rejects every weight-based input (8 fields, one request each)",
          "Piece row 2 @ 100 plus one weight input", "422 'Invalid pricing ... cannot be used on a Piece row' for each; nothing saved")
    def _():
        outs, ok = [], True
        for f, lab in bad_piece.items():
            r = create(A, header(f"P005-{f}", [piece_line(2, "100", **{f: "5"})]))
            good = r.status_code == 422 and lab in str(r.body)
            ok &= good
            outs.append(f"{f}:{r.status_code}{'' if good else '!'}")
        return ok, "; ".join(outs), "http log P005-*"

    @case("PUR-006", M, "gm row rejects a Piece Rate", "gm row with piece_rate 50",
          "422 'Piece Rate cannot be used on a gm row'")
    def _():
        r = create(A, header("P006", [gm_line(1, "5.000", piece_rate="50")]))
        return r.status_code == 422 and "Piece Rate" in str(r.body), short(r), "http log P006"

    @case("PUR-007", M, "Piece row with PR Units 'gm' is rejected", "Piece row, piece_rate_units='gm'",
          "422 'PR Units must be Piece on a Piece row'")
    def _():
        r = create(A, header("P007", [piece_line(2, "100", piece_rate_units="gm")]))
        return r.status_code == 422 and "PR Units" in str(r.body), short(r), "http log P007"

    @case("PUR-008", M, "Unsupported Transaction Type value", "transaction_type='kg'", "422 request validation; nothing saved")
    def _():
        r = create(A, header("P008", [piece_line(2, "100", transaction_type="kg")]))
        return r.status_code == 422, short(r), "http log P008"

    @case("PUR-009", M, "Missing quantity on a Piece row: draft allowed, posting refused",
          "Piece row with pcs omitted (defaults 0) @ 100", "Draft 201; post 422 'Qty (Pcs) must be greater than 0'")
    def _():
        ln = piece_line(0, "100"); ln.pop("pcs")
        r = create(A, header("P009", [ln]))
        p = A.post(f"/purchases/{r.body['id']}/post")
        return r.status_code == 201 and p.status_code == 422 and "Qty (Pcs)" in str(p.body), f"draft {r.status_code}; post {short(p)}", f"purchase id {r.body['id']}"

    @case("PUR-010", M, "Negative and fractional quantity", "pcs=-1 / pcs=1.5", "422 for both (pcs >= 0, integer)")
    def _():
        r1 = create(A, header("P010a", [piece_line(-1, "100")]))
        r2 = create(A, header("P010b", [piece_line(1.5, "100")]))
        return r1.status_code == 422 and r2.status_code == 422, f"-1 -> {short(r1)}; 1.5 -> {short(r2)}", "http log P010a/b"

    @case("PUR-011", M, "Missing / zero Piece Rate: draft allowed, posting refused", "Piece row 3 pcs, piece_rate 0",
          "Draft 201; post 422 'Piece Rate must be greater than 0 on a Piece row'")
    def _():
        r = create(A, header("P011", [piece_line(3, "0")]))
        p = A.post(f"/purchases/{r.body['id']}/post")
        return r.status_code == 201 and p.status_code == 422 and "Piece Rate must be greater than 0" in str(p.body), f"draft {r.status_code}; post {short(p)}", f"purchase id {r.body['id']}"

    @case("PUR-012", M, "Negative Piece Rate", "piece_rate=-10", "422; nothing saved")
    def _():
        r = create(A, header("P012", [piece_line(3, "-10")]))
        return r.status_code == 422, short(r), "http log P012"

    @case("PUR-013", M, "Invalid gm weights: zero, negative, non-numeric Gross Wt",
          "gm row gross 0 (draft then post) / -5 / 'abc'", "gross 0: draft ok, post 422 'Gross Wt must be greater than 0'; -5 and 'abc': 422")
    def _():
        r0 = create(A, header("P013a", [gm_line(1, "0", net_wt="0")]))
        p0 = A.post(f"/purchases/{r0.body['id']}/post")
        rn = create(A, header("P013b", [gm_line(1, "-5")]))
        rx = create(A, header("P013c", [gm_line(1, "abc")]))
        ok = r0.status_code == 201 and p0.status_code == 422 and "Gross Wt must be greater than 0" in str(p0.body) \
            and rn.status_code == 422 and rx.status_code == 422
        return ok, f"0 -> draft {r0.status_code}, post {short(p0)}; -5 -> {rn.status_code}; abc -> {rx.status_code}", f"purchase id {r0.body['id']}"

    @case("PUR-014", M, "Net Wt greater than Gross Wt", "gm row gross 5, net 6", "Posting refused 422 'Net Wt cannot be more than Gross Wt'")
    def _():
        r = create(A, header("P014", [gm_line(1, "5.000", net_wt="6.000")]))
        p = A.post(f"/purchases/{r.body['id']}/post")
        return p.status_code == 422 and "Net Wt cannot be more" in str(p.body), f"draft {r.status_code}; post {short(p)}", f"purchase id {r.body['id']}"

    @case("PUR-015", M, "Invalid Purity: >100 and 0 on a gm row", "purity 100.5 / purity 0",
          "100.5 -> 422 at save; 0 -> post 422 'Purity % is required'")
    def _():
        r1 = create(A, header("P015a", [gm_line(1, "5.000", purity="100.5")]))
        r2 = create(A, header("P015b", [gm_line(1, "5.000", purity="0")]))
        p2 = A.post(f"/purchases/{r2.body['id']}/post")
        ok = r1.status_code == 422 and r2.status_code == 201 and p2.status_code == 422 and "Purity % is required" in str(p2.body)
        return ok, f"100.5 -> {r1.status_code}; 0 -> draft {r2.status_code}, post {short(p2)}", f"purchase id {r2.body['id']}"

    @case("PUR-016", M, "Invalid product metadata: Subcategory not under the Category", "Bangles category + Anklet subcategory",
          "422 'Subcategory ... does not belong to the selected Category'")
    def _():
        r = create(A, header("P016", [piece_line(2, "100", subcategory_id=STATE["sub_anklet"])]))
        return r.status_code == 422 and "does not belong" in str(r.body), short(r), "http log P016"

    @case("PUR-017", M, "Non-existent Category id on a line", "category_id=999999",
          "Rejected with a 4xx validation/not-found error; nothing saved")
    def _():
        r = create(A, header("P017", [piece_line(2, "100", category_id=999999, subcategory_id=None)]))
        ok = 400 <= r.status_code < 500
        return ok, short(r), f"http log P017; purchase id {r.body.get('id') if isinstance(r.body, dict) else None}", \
            "" if ok else "A dangling category id is accepted (SQLite FKs not enforced at the app level)"

    @case("PUR-018", M, "Non-existent Dealer id", "dealer_id=999999 on draft and on posting",
          "Rejected with a 4xx error (at save or at posting)")
    def _():
        r = create(A, header("P018", [piece_line(2, "100")], dealer_id=999999))
        p = A.post(f"/purchases/{r.body['id']}/post") if r.status_code == 201 else None
        ok = (400 <= r.status_code < 500) or (p is not None and 400 <= p.status_code < 500)
        return ok, f"save {short(r)}; post {short(p) if p is not None else '-'}", f"purchase id {r.body.get('id') if isinstance(r.body, dict) else None}", \
            "" if ok else "Unknown dealer id is accepted and the purchase can be posted"

    @case("PUR-019", M, "Non-existent Tax id on a line", "tax_id=999999", "Rejected with a 4xx error")
    def _():
        r = create(A, header("P019", [piece_line(2, "100", tax_id=999999)]))
        ok = 400 <= r.status_code < 500
        return ok, short(r) + (f"; tax_val={r.body['items'][0]['tax_val']}" if r.status_code == 201 else ""), \
            f"purchase id {r.body.get('id') if isinstance(r.body, dict) else None}", "" if ok else "Unknown tax id silently treated as 0% tax"

    @case("PUR-032", M, "Unknown references get a field-specific 422 (dealer / category / tax / subcategory / section / product type)",
          "ids 999999", "422 validation_error naming the field (details.field_errors); nothing saved")
    def _():
        outs, ok = [], True
        for tag_, hdr, line_kw, field in (("P032a", {"dealer_id": 999999}, {}, "dealer_id"),
                                          ("P032b", {}, {"category_id": 999999, "subcategory_id": None}, "items.0.category_id"),
                                          ("P032c", {}, {"tax_id": 999999}, "items.0.tax_id"),
                                          ("P032d", {}, {"subcategory_id": 999999}, "items.0.subcategory_id"),
                                          ("P032e", {}, {"section_id": 999999}, "items.0.section_id"),
                                          ("P032f", {"product_type_id": 999999}, {}, "product_type_id")):
            r = create(A, header(tag_, [piece_line(2, "100", **line_kw)], **hdr))
            fe = (r.body.get("details") or {}).get("field_errors", {}) if isinstance(r.body, dict) else {}
            good = r.status_code == 422 and field in fe and "999999 was not found" in fe[field]
            ok &= good
            outs.append(f"{field}:{r.status_code}:{fe.get(field)}")
        return ok, "; ".join(outs), "http log P032*"

    @case("PUR-020", M, "Draft edit: switch a row Piece -> gm and back; line id preserved; recalculated",
          "Draft with Piece row 2 @ 100", "PUT 200 each time; same line id; values follow the new type")
    def _():
        r = create(A, header("P020", [piece_line(2, "100")]))
        d = r.body; lid = d["items"][0]["id"]
        b = resubmit(d)
        b["items"][0].update(transaction_type="gm", piece_rate="0", gross_wt="8.000", net_wt="8.000", purity="92.5", rate_per_gram="100")
        u1 = A.put(f"/purchases/{d['id']}", json=b)
        b2 = resubmit(u1.body)
        b2["items"][0].update(transaction_type="piece", piece_rate="150", gross_wt="0", net_wt="0", purity="0", rate_per_gram="0")
        u2 = A.put(f"/purchases/{d['id']}", json=b2)
        i1, i2 = u1.body["items"][0], u2.body["items"][0]
        ok = (u1.status_code == 200 and u2.status_code == 200 and i1["id"] == lid == i2["id"]
              and i1["transaction_type"] == "gm" and D(i1["sub_total"]) == D("740.00")
              and i2["transaction_type"] == "piece" and D(i2["sub_total"]) == D("300.00"))
        return ok, f"->gm {u1.status_code} id={i1['id']} sub={i1['sub_total']}; ->piece {u2.status_code} id={i2['id']} sub={i2['sub_total']}", f"purchase id {d['id']}, line {lid}"

    @case("PUR-021", M, "Draft switch to gm without clearing Piece Rate is refused", "Draft Piece row; PUT tt=gm keeping piece_rate 100",
          "422 'Piece Rate cannot be used on a gm row'; draft unchanged")
    def _():
        r = create(A, header("P021", [piece_line(2, "100")]))
        b = resubmit(r.body); b["items"][0].update(transaction_type="gm", gross_wt="5", net_wt="5", purity="92.5")
        u = A.put(f"/purchases/{r.body['id']}", json=b)
        after = A.get(f"/purchases/{r.body['id']}").body["items"][0]["transaction_type"]
        return u.status_code == 422 and after == "piece", f"{short(u)}; stored tt={after}", f"purchase id {r.body['id']}"

    @case("PUR-022", M, "Post a draft", "Valid Piece purchase draft",
          "200; status posted; Receipt No M<FY>RMO#### issued; posted_by set; change log 'post'")
    def _():
        r = create(A, header("P022", [piece_line(2, "100")]))
        p = A.post(f"/purchases/{r.body['id']}/post")
        STATE["p022"] = p.body
        STATE["created"].setdefault("receipts", []).append(p.body.get("receipt_no"))
        rn = p.body.get("receipt_no") or ""
        ok = p.status_code == 200 and p.body["status"] == "posted" and rn.startswith("M2627RMO") and p.body["posted_by_name"]
        return ok, f"{short(p)}; receipt={rn}; status={p.body.get('status')}; posted_by={p.body.get('posted_by_name')}", f"purchase id {r.body['id']}"

    @case("PUR-023", M, "Post an already-posted purchase", "PUR-022 purchase", "409 'already posted'; Receipt No unchanged")
    def _():
        d = STATE["p022"]
        p = A.post(f"/purchases/{d['id']}/post")
        again = A.get(f"/purchases/{d['id']}").body["receipt_no"]
        return p.status_code == 409 and again == d["receipt_no"], f"{short(p)}; receipt still {again}", f"purchase id {d['id']}"

    @case("PUR-024", M, "Direct edit (PUT) and delete of a posted purchase", "PUR-022 purchase",
          "PUT 409 (posted & locked); DELETE 409 (use Cancel)")
    def _():
        d = STATE["p022"]
        u = A.put(f"/purchases/{d['id']}", json=resubmit(d, remark="x"))
        x = A.delete(f"/purchases/{d['id']}")
        return u.status_code == 409 and x.status_code == 409, f"PUT {short(u)}; DELETE {short(x)}", f"purchase id {d['id']}"

    @case("PUR-025", M, "Delete a draft", "Fresh draft", "204; then GET 404; soft-deleted in DB (is_deleted=1)")
    def _():
        r = create(A, header("P025", [piece_line(1, "10")]))
        x = A.delete(f"/purchases/{r.body['id']}")
        g = A.get(f"/purchases/{r.body['id']}")
        row = q1("select is_deleted from purchases where id=?", r.body["id"])
        return x.status_code == 204 and g.status_code == 404 and row[0] == 1, f"DELETE {x.status_code}; GET {g.status_code}; is_deleted={row[0]}", f"purchase id {r.body['id']}"

    @case("PUR-026", M, "Posting validation lists missing header fields", "Draft without dealer, invoice, credit date",
          "422 listing Dealer, Purchase Invoice No and Credit Date problems; still a draft")
    def _():
        r = create(A, header("P026", [piece_line(1, "10")], dealer_id=None, invoice_no="", credit_date=None))
        p = A.post(f"/purchases/{r.body['id']}/post")
        s = str(p.body)
        ok = p.status_code == 422 and all(x in s for x in ("Dealer is required", "Purchase Invoice No is required", "Credit Date is required"))
        return ok, short(p), f"purchase id {r.body['id']}"

    @case("PUR-027", M, "Txn Adjust Type 'Bill Value' and 'Bill Value With Tax' for both Txn Types and both Business Models",
          "8 combinations (Value/Metal x Credit/Cash and Carry x 2 adjust types), each posted",
          "All 8 save (201) and post (200); the value is stored")
    def _():
        outs, ok = [], True
        for tt in ("Value", "Metal"):
            for bm in ("Credit", "Cash and Carry"):
                for adj in ("Bill Value", "Bill Value With Tax"):
                    r = create(A, header(f"P027-{tt[0]}{'Cr' if bm == 'Credit' else 'CC'}{adj[-3:]}", [piece_line(1, "10")], txn_type=tt,
                                         business_model=bm, txn_adjust_type=adj))
                    p = A.post(f"/purchases/{r.body['id']}/post") if r.status_code == 201 else None
                    good = r.status_code == 201 and p is not None and p.status_code == 200 and p.body["txn_adjust_type"] == adj
                    if good:
                        STATE["created"].setdefault("receipts", []).append(p.body["receipt_no"])
                    ok &= good
                    outs.append(f"{tt}/{bm}/{adj}:{r.status_code}/{p.status_code if p is not None else '-'}")
        return ok, "; ".join(outs), "http log P027-*"

    @case("PUR-028", M, "Txn Adjust Type not offered for the Txn Type", "txn_type Value + 'Pure Wt'",
          "422 'Txn Adjust Type ... is not available for Txn Type Value'")
    def _():
        r = create(A, header("P028", [piece_line(1, "10")], txn_type="Value", txn_adjust_type="Pure Wt"))
        return r.status_code == 422 and "not available" in str(r.body), short(r), "http log P028"

    # ---- PUR-029 (owner-confirmed 2026-12-01): one invoice number per dealer.
    dup_msg = "{} - Invoice Already Generated. Try Another"

    def is_dup(r, shown):
        return (r.status_code == 409 and r.body.get("code") == "duplicate_invoice"
                and r.body.get("message") == dup_msg.format(shown))

    def pair_rows(dealer, inv):
        key = inv.strip().casefold()
        rows = qa("select invoice_no from purchases where dealer_id=? and is_deleted=0 and status in ('draft','posted')", dealer)
        return sum(1 for (v,) in rows if (v or "").strip().casefold() == key)

    @case("PUR-029", M, "Duplicate dealer invoice number is rejected (same dealer)",
          f"Dealer A purchase {RUN}-P029 posted; a second purchase with the same dealer and invoice",
          "Second save 409 duplicate_invoice '<invoice> - Invoice Already Generated. Try Another'; nothing saved")
    def _():
        inv = f"{RUN}-P029"
        first = create_posted(A, "P029", [piece_line(1, "10")])
        before = q1("select count(*) from purchases")[0]
        r = create(A, header("P029", [piece_line(1, "10")]))
        ok = first["invoice_no"] == inv and is_dup(r, inv) and q1("select count(*) from purchases")[0] == before
        return ok, f"first {first['receipt_no']}; second {short(r)}; rows for pair {pair_rows(S['dealer_a'], inv)}", "http log P029"

    @case("PUR-033", M, "Same invoice number for a different dealer is accepted",
          f"{RUN}-P029 held by Dealer A", "Dealer B, same invoice: 201 and posts 200")
    def _():
        inv = f"{RUN}-P029"
        r = create(A, header("P029", [piece_line(1, "10")], dealer_id=S["dealer_b"]))
        p = A.post(f"/purchases/{r.body['id']}/post") if r.status_code == 201 else None
        if p is not None and p.status_code == 200:
            STATE["created"].setdefault("receipts", []).append(p.body["receipt_no"])
        ok = r.status_code == 201 and p is not None and p.status_code == 200 and pair_rows(S["dealer_b"], inv) == 1
        return ok, f"create {short(r)}; post {short(p) if p is not None else '-'}", "http log P029 (dealer B)"

    @case("PUR-034", M, "Invoice comparison ignores letter case and outer spaces, not inner spaces",
          f"{RUN}-P034 saved with outer spaces", "Stored trimmed; '  <lower case>  ' rejected (409); inner-space variant accepted")
    def _():
        inv = f"{RUN}-P034"
        a = create(A, header("P034", [piece_line(1, "10")], invoice_no=f"   {inv}   "))
        b = create(A, header("P034", [piece_line(1, "10")], invoice_no=f"  {inv.lower()} "))
        spaced = inv.replace("-P034", " P034")
        c = create(A, header("P034", [piece_line(1, "10")], invoice_no=spaced))
        ok = (a.status_code == 201 and a.body["invoice_no"] == inv and is_dup(b, inv.lower())
              and c.status_code == 201 and pair_rows(S["dealer_a"], inv) == 1)
        return ok, f"outer spaces {short(a)} stored {a.body.get('invoice_no')!r}; lower case {short(b)}; inner space {short(c)}", "http log P034"

    @case("PUR-035", M, "Simultaneous saves of one dealer/invoice pair (true parallel HTTP)",
          f"4 concurrent creates of {RUN}-P035 (case/space variants), Dealer A",
          "Exactly one 201, three 409 duplicate_invoice; one purchase holds the pair", method="Live concurrent API")
    def _():
        inv = f"{RUN}-P035"
        variants = [inv, f" {inv.lower()} ", inv.upper(), f"{inv}  "]

        async def go():
            async with httpx.AsyncClient(timeout=60) as c:
                h = {"Authorization": f"Bearer {A.token}"}
                t = []

                async def one(v):
                    t0 = time.time()
                    r = await c.post(f"{BASE}/purchases", headers=h, json=header("P035", [piece_line(1, "10")], invoice_no=v))
                    t.append((t0, time.time()))
                    return r
                return await asyncio.gather(*[one(v) for v in variants]), t
        rs, t = asyncio.run(go())
        overlap = max(a for a, _ in t) < min(b for _, b in t)
        for r in rs:
            if r.status_code == 201:
                STATE["created"].setdefault("purchases", []).append(r.json()["id"])
        sts = sorted(r.status_code for r in rs)
        codes = sorted({r.json().get("code") for r in rs if r.status_code == 409})
        ok = sts == [201, 409, 409, 409] and codes == ["duplicate_invoice"] and pair_rows(S["dealer_a"], inv) == 1
        return ok, f"statuses {sts}; codes {codes}; rows for pair {pair_rows(S['dealer_a'], inv)}; all requests in flight together={overlap}", "http log P035"

    @case("PUR-036", M, "A cancelled purchase releases its invoice number",
          f"{RUN}-P036 posted then cancelled", "New purchase with the same dealer and invoice: 201")
    def _():
        inv = f"{RUN}-P036"
        p = create_posted(A, "P036", [piece_line(1, "10")])
        held = create(A, header("P036", [piece_line(1, "10")]))
        x = A.post(f"/purchases/{p['id']}/cancel", json={"reason": f"{RUN} entered twice"})
        r = create(A, header("P036", [piece_line(1, "10")]))
        ok = is_dup(held, inv) and x.status_code == 200 and r.status_code == 201 and pair_rows(S["dealer_a"], inv) == 1
        return ok, f"while posted {short(held)}; cancel {x.status_code}; after cancel {short(r)}", "http log P036"

    @case("PUR-030", M, "Operations on a cancelled purchase", "Posted purchase cancelled with a reason",
          "PUT, post, amend, delete and a second cancel all 409; record kept")
    def _():
        d = create_posted(A, "P030", [piece_line(2, "10")])
        c = A.post(f"/purchases/{d['id']}/cancel", json={"reason": f"{RUN} cancel test"})
        u = A.put(f"/purchases/{d['id']}", json=resubmit(d))
        p = A.post(f"/purchases/{d['id']}/post")
        a = A.put(f"/purchases/{d['id']}/amend", json=resubmit(d, remark="y", reason="QA amend after cancel"))
        x = A.delete(f"/purchases/{d['id']}")
        c2 = A.post(f"/purchases/{d['id']}/cancel", json={"reason": f"{RUN} cancel again"})
        codes = [c.status_code, u.status_code, p.status_code, a.status_code, x.status_code, c2.status_code]
        ok = codes == [200, 409, 409, 409, 409, 409]
        return ok, f"cancel/PUT/post/amend/delete/cancel2 = {codes}", f"purchase id {d['id']} {d['receipt_no']}"

    @case("PUR-031", M, "Concurrent posting issues distinct sequential Receipt Nos", "3 drafts posted simultaneously (true parallel HTTP)",
          "3 x 200; 3 different Receipt Nos; no duplicate in DB")
    def _():
        ids = [create(A, header(f"P031-{i}", [piece_line(1, "10")])).body["id"] for i in range(3)]

        async def go():
            async with httpx.AsyncClient(timeout=60) as c:
                h = {"Authorization": f"Bearer {A.token}"}
                t0 = time.time()
                rs = await asyncio.gather(*[c.post(f"{BASE}/purchases/{i}/post", headers=h) for i in ids])
                return rs, time.time() - t0
        rs, el = asyncio.run(go())
        nos = [r.json().get("receipt_no") for r in rs]
        STATE["created"].setdefault("receipts", []).extend(n for n in nos if n)
        dup = q1("select count(*) from (select receipt_no from purchases where receipt_no is not null group by receipt_no having count(*)>1)")[0]
        ok = all(r.status_code == 200 for r in rs) and len(set(nos)) == 3 and dup == 0
        return ok, f"statuses {[r.status_code for r in rs]}; receipts {nos}; duplicate receipt groups in DB={dup}; wall {el:.2f}s", f"purchase ids {ids}"


# ================================================================== B. CALCULATIONS
def section_calc(A):
    M = "Purchase calc"

    @case("CALC-001", M, "Piece value = Quantity x Piece Rate (acceptance figures)", "Piece row 4 @ 250, no tax, Net Weight & Value, rate 0",
          "Line Tot P.Rate 1000.00, sub_total 1000.00; header tot_piece_rate, bill_value and total_with_tax 1000.00")
    def _():
        r = create(A, header("C001", [piece_line(4, "250")]))
        d, it = r.body, r.body["items"][0]
        vals = [it["tot_piece_rate"], it["sub_total"], d["tot_piece_rate"], d["bill_value"], d["total_with_tax"]]
        return all(D(v) == 1000 for v in vals), f"line tpr/sub, header tpr/bill/total = {vals}", f"purchase id {d['id']}"

    @case("CALC-002", M, "Multiple Piece rows incl. tiny and large rates", "3 @ 199.99, 7 @ 0.01, 1 @ 100000",
          "599.97, 0.07, 100000.00; header Tot P.Rate 100600.04")
    def _():
        r = create(A, header("C002", [piece_line(3, "199.99"), piece_line(7, "0.01"), piece_line(1, "100000")]))
        t = [x["tot_piece_rate"] for x in r.body["items"]]
        ok = [D(x) for x in t] == [D("599.97"), D("0.07"), D("100000.00")] and D(r.body["tot_piece_rate"]) == D("100600.04")
        return ok, f"lines {t}; header {r.body['tot_piece_rate']}", f"purchase id {r.body['id']}"

    def ref_gm(gross, net, purity, touch, calc, wst, wst_type, mc, mc_units, rate, tax_pct, pcs):
        net = D(net) or D(gross)
        tot_wst = {"%": net * D(wst) / 100, "/gm": net * D(wst), "/pcs": D(pcs) * D(wst)}.get(wst_type, D(wst))
        fine = D(touch) if calc in ("Touch in %", "Both") and D(touch) > 0 else D(purity)
        pure = net * fine / 100 + (tot_wst if calc in ("Wastage", "Both") else 0)
        mc_amt = D(mc) * net if mc_units == "gm" else D(mc)
        sub = pure * D(rate) + mc_amt
        tax = sub * D(tax_pct) / 100
        return {"pure_wt": pure.quantize(Q3), "mc_amt": hu(mc_amt), "sub_total": hu(sub), "tax_val": hu(tax), "total_with_tax": hu(sub + tax)}

    @case("CALC-003", M, "Multiple gm rows (touch, wastage 'Both', MC flat and /gm, line tax 1.5%) vs reference",
          "Row1: 10 g 92.5% MC 50 flat @100, tax 1.5%; Row2: 5.555 g touch 91.6 wastage 2% Both MC 12/gm @100",
          "Each derived figure equals the reference calculation with money rounded half-up to 2 dp")
    def _():
        l1 = gm_line(2, "10.000", mc_value="50", mc_units="flat", tax_id=2)
        l2 = gm_line(1, "5.555", touch_pct="91.6", calc_type="Both", wastage="2", wst_type="%", mc_value="12", mc_units="gm")
        r = create(A, header("C003", [l1, l2], bill_value_by="Cash For Purchase"))
        e1 = ref_gm("10.000", "10.000", "92.5", 0, "Touch in %", 0, "%", "50", "flat", "100", "1.5", 2)
        e2 = ref_gm("5.555", "5.555", "92.5", "91.6", "Both", "2", "%", "12", "gm", "100", 0, 1)
        diffs = []
        for exp, it, n in ((e1, r.body["items"][0], 1), (e2, r.body["items"][1], 2)):
            for k, v in exp.items():
                if D(it[k]) != v:
                    diffs.append(f"row{n}.{k}: expected {v} got {it[k]}")
        return not diffs, ("all figures match" if not diffs else "; ".join(diffs)) + f" | row1 {dict((k, r.body['items'][0][k]) for k in e1)} row2 {dict((k, r.body['items'][1][k]) for k in e2)}", f"purchase id {r.body['id']}", \
            "Row1 tax 975.00 x 1.5% = 14.625: half-up gives 14.63" if diffs else ""

    @case("CALC-004", M, "Mixed Piece + gm header totals (Net Weight & Value, current rate 80)",
          "Piece 2 @ 300 + gm 10 g (MC 40 flat)", "bill_value = total net (10.000) x 80 + charges (600 + 40) = 1440.00; total 1440.00")
    def _():
        r = create(A, header("C004", [piece_line(2, "300"), gm_line(1, "10.000", mc_value="40")], current_rate="80"))
        d = r.body
        ok = D(d["net_wt"]) == D("10.000") and D(d["bill_value"]) == D("1440.00") and D(d["total_with_tax"]) == D("1440.00")
        return ok, f"net={d['net_wt']} bill={d['bill_value']} total={d['total_with_tax']} tpr={d['tot_piece_rate']} mc={d['mc_amt']}", f"purchase id {d['id']}"

    @case("CALC-005", M, "Line tax on a Piece row (tax-exclusive line tax)", "Piece 4 @ 250, line tax IGST 3% (id 13)",
          "tax_val 30.00, total_with_tax 1030.00 (line); header tax_amount 30.00, total 1030.00")
    def _():
        r = create(A, header("C005", [piece_line(4, "250", tax_id=13)]))
        it, d = r.body["items"][0], r.body
        ok = D(it["tax_val"]) == 30 and D(it["total_with_tax"]) == 1030 and D(d["tax_amount"]) == 30 and D(d["total_with_tax"]) == 1030
        return ok, f"line tax {it['tax_val']} total {it['total_with_tax']}; header tax {d['tax_amount']} total {d['total_with_tax']}", f"purchase id {d['id']}"

    @case("CALC-006", M, "Header Tax Details on bill value", "Piece 4 @ 250 (no line tax), header tax_detail_id 13 (3%)",
          "tax_amount = 1000 x 3% = 30.00; total 1030.00")
    def _():
        r = create(A, header("C006", [piece_line(4, "250")], tax_detail_id=13))
        d = r.body
        return D(d["tax_amount"]) == 30 and D(d["total_with_tax"]) == 1030, f"tax {d['tax_amount']} total {d['total_with_tax']}", f"purchase id {d['id']}"

    @case("CALC-007", M, "Rounding: half-up at an exact half paisa (Piece line)", "Piece 1 @ 3.00, line tax 1.5% -> 0.045",
          "tax_val 0.05 and total 3.05 (ROUND_HALF_UP)")
    def _():
        r = create(A, header("C007", [piece_line(1, "3.00", tax_id=2)]))
        it = r.body["items"][0]
        ok = D(it["tax_val"]) == D("0.05") and D(it["total_with_tax"]) == D("3.05")
        return ok, f"tax_val={it['tax_val']} total_with_tax={it['total_with_tax']} header tax={r.body['tax_amount']}", f"purchase id {r.body['id']}", \
            "" if ok else "Money is quantized with Python's default ROUND_HALF_EVEN (service._q uses Decimal.quantize without rounding=)"

    @case("CALC-008", M, "Rounding: half-up at an exact half paisa (header Tax Details)", "Piece 1 @ 3.00, header tax 1.5% (id 2)",
          "tax_amount 0.05; total 3.05")
    def _():
        r = create(A, header("C008", [piece_line(1, "3.00")], tax_detail_id=2))
        d = r.body
        ok = D(d["tax_amount"]) == D("0.05") and D(d["total_with_tax"]) == D("3.05")
        return ok, f"tax_amount={d['tax_amount']} total={d['total_with_tax']}", f"purchase id {d['id']}"

    @case("CALC-009", M, "Piece Rate with more than 2 decimals stays consistent", "Piece 2 @ 10.125 (draft), then re-saved unchanged",
          "Either rejected, or rounded once (half-up 10.13 -> 20.26) and identical after an unchanged re-save")
    def _():
        r = create(A, header("C009", [piece_line(2, "10.125")]))
        it = r.body["items"][0]
        g = A.get(f"/purchases/{r.body['id']}").body["items"][0]
        u = A.put(f"/purchases/{r.body['id']}", json=resubmit(A.get(f"/purchases/{r.body['id']}").body))
        it2 = u.body["items"][0] if u.status_code == 200 else {}
        actual = (f"create: piece_rate={it['piece_rate']} tpr={it['tot_piece_rate']}; GET: piece_rate={g['piece_rate']} tpr={g['tot_piece_rate']}; "
                  f"unchanged re-save: piece_rate={it2.get('piece_rate')} tpr={it2.get('tot_piece_rate')}")
        stable = D(it["tot_piece_rate"]) == D(it2.get("tot_piece_rate", -1)) == D(g["tot_piece_rate"])
        consistent = D(g["piece_rate"]) * 2 == D(g["tot_piece_rate"])
        ok = r.status_code == 422 or (stable and consistent)
        return ok, actual, f"purchase id {r.body['id']}", "" if ok else "Rate is stored at 2 dp but the line value was computed from the unrounded input; values change on an unchanged re-save"

    @case("CALC-010", M, "Zero and invalid monetary inputs", "Piece rate 0 (draft) / 'abc' / negative hallmark / TDS slab 101",
          "0: draft 201 with zero totals; 'abc', -1 hallmark, 101% TDS: 422")
    def _():
        r0 = create(A, header("C010a", [piece_line(2, "0")]))
        ra = create(A, header("C010b", [piece_line(2, "abc")]))
        rh = create(A, header("C010c", [piece_line(2, "10")], hallmark_charge="-1"))
        rt = create(A, header("C010d", [piece_line(2, "10")], tds_slab_pct="101"))
        ok = r0.status_code == 201 and D(r0.body["total_with_tax"]) == 0 and ra.status_code == 422 and rh.status_code == 422 and rt.status_code == 422
        return ok, f"0->{r0.status_code} total {r0.body.get('total_with_tax')}; abc->{ra.status_code}; hm -1->{rh.status_code}; tds 101->{rt.status_code}", f"purchase id {r0.body.get('id')}"

    @case("CALC-011", M, "Editing rates after saving a draft recalculates", "Draft Piece 4 @ 250 -> PUT 4 @ 275",
          "Line and header become 1100.00")
    def _():
        r = create(A, header("C011", [piece_line(4, "250")]))
        b = resubmit(r.body); b["items"][0]["piece_rate"] = "275"
        u = A.put(f"/purchases/{r.body['id']}", json=b)
        ok = u.status_code == 200 and D(u.body["items"][0]["tot_piece_rate"]) == 1100 and D(u.body["total_with_tax"]) == 1100
        return ok, f"{short(u)}; line {u.body['items'][0]['tot_piece_rate']} header {u.body['total_with_tax']}", f"purchase id {r.body['id']}"

    @case("CALC-012", M, "Header extras: hallmark + H/M tax, TCS, round-off, TDS -> pay amount", "Piece 10 @ 100 (1000); HM 100 @ 18%; TCS 5; round -0.5; TDS 1000 @ 1%",
          "hm_tax_with_charge 118.00; total 1000+118+5-0.5 = 1122.50; tds 10.00; pay 1112.50")
    def _():
        r = create(A, header("C012", [piece_line(10, "100")], hallmark_charge="100", hm_tax_pct="18", tcs_collected="5",
                             round_off="-0.5", tds_applicable_amt="1000", tds_slab_pct="1"))
        d = r.body
        ok = D(d["hm_tax_with_charge"]) == D("118.00") and D(d["total_with_tax"]) == D("1122.50") and D(d["tds_amount"]) == 10 and D(d["pay_amount"]) == D("1112.50")
        return ok, f"hm={d['hm_tax_with_charge']} total={d['total_with_tax']} tds={d['tds_amount']} pay={d['pay_amount']}", f"purchase id {d['id']}"

    @case("CALC-013", M, "'Bill Value' / 'Bill Value With Tax' adjust types do not change any figure", "Same purchase saved with '', 'Bill Value', 'Bill Value With Tax' (line tax 3%)",
          "Identical bill_value / tax / total for all three (documented: recorded only)")
    def _():
        tots = []
        for adj in ("", "Bill Value", "Bill Value With Tax"):
            r = create(A, header(f"C013{adj[-3:] or 'none'}", [piece_line(4, "250", tax_id=13)], txn_adjust_type=adj))
            tots.append((r.body["bill_value"], r.body["tax_amount"], r.body["total_with_tax"]))
        return len(set(tots)) == 1, f"(bill, tax, total) per adjust type: {tots}", "http log C013*"

    @case("CALC-014", M, "Purchase list summary reconciles with the purchases (cancelled excluded)",
          "All QA purchases of this run (search by run id)", "summary.total_with_tax == sum of non-cancelled rows' total_with_tax")
    def _():
        r = A.get("/purchases", params={"search": RUN, "page_size": 200})
        rows = r.body["items"]
        s = sum((D(x["total_with_tax"]) for x in rows if x["status"] != "cancelled"), D(0))
        ok = r.body["total"] == len(rows) and D(r.body["summary"]["total_with_tax"]) == s
        return ok, f"rows={len(rows)} total={r.body['total']} summary={r.body['summary']['total_with_tax']} recomputed={s}", "GET /purchases?search=<run>"

    record("CALC-015", M, "Tax-inclusive purchase pricing", "—",
           "Undefined — the purchase module only implements tax-exclusive line tax and header Tax Details on bill value",
           "No tax-inclusive mode exists in the API or the form", "BLOCKED", "pricing.py / service._compute_header",
           "BLOCKED — BUSINESS RULE CLARIFICATION REQUIRED: is a tax-inclusive rate entry needed, and how should it be split?",
           method="Code inspection")


# ================================================================== C. PIECE TAGGING
def section_piece_tagging(A, C, C2):
    M = "Piece tagging"
    S = STATE
    acc = create_posted(C, "T-ACC", [piece_line(4, "250")])
    S["acc"] = acc
    L = acc["items"][0]["id"]
    R = acc["receipt_no"]

    @case("TAG-001", M, "Receipt Number loads the correct purchase and Piece line metadata", f"Posted QA Bangles purchase 4 @ 250 ({R})",
          "GET /inventory/receipt: same purchase id, line transaction_type 'piece', Bangles category/subcategory, total 4, pending 4, line value 1000.00")
    def _():
        r = C.get(f"/inventory/receipt/{R}")
        ln = r.body["lines"][0]
        ok = (r.status_code == 200 and r.body["purchase_id"] == acc["id"] and ln["transaction_type"] == "piece"
              and ln["category"]["name"].startswith("Bangles") and ln["subcategory"]["name"].startswith("Bangle")
              and ln["total_qty"] == 4 and ln["pending_qty"] == 4 and D(ln["sub_total"]) == 1000 and D(ln["piece_rate"]) == 250)
        return ok, f"{short(r)}; purchase {r.body.get('purchase_id')} tt={ln['transaction_type']} cat={ln['category']['name']} total={ln['total_qty']} pending={ln['pending_qty']} value={ln['sub_total']}", f"receipt {R}"

    @case("TAG-002", M, "Receipt lookup is case- and whitespace-insensitive", f"'  {R.lower()}  '", "200, same purchase")
    def _():
        r = C.get(f"/inventory/receipt/%20{R.lower()}%20")
        return r.status_code == 200 and r.body["purchase_id"] == acc["id"], short(r), f"receipt {R}"

    @case("TAG-003", M, "Tag 2 pieces (no weight/purity needed)", "Acceptance line, pending 4", "201; 2 assets; pending 2; no weights; purity none")
    def _():
        r, k, _b = tag(C, R, L, qty=2)
        S["acc_first"] = r.body
        ok = r.status_code == 201 and len(r.body["created"]) == 2 and r.body["line"]["pending_qty"] == 2 and n_products(L) == 2
        return ok, f"{short(r)}; created {[c['tag_number'] for c in r.body['created']]}; pending {r.body['line']['pending_qty']}; DB live pieces {n_products(L)}", f"key {k}"

    @case("TAG-004", M, "Tag the remaining 2 pieces", "pending 2", "201; 2 more assets; tagged 4; pending 0")
    def _():
        r, k, _b = tag(C, R, L, qty=2)
        S["acc_second"] = r.body
        ok = r.status_code == 201 and len(r.body["created"]) == 2 and r.body["line"]["pending_qty"] == 0 and r.body["line"]["tagged_qty"] == 4
        return ok, f"{short(r)}; created {[c['tag_number'] for c in r.body['created']]}; tagged {r.body['line']['tagged_qty']} pending {r.body['line']['pending_qty']}", f"key {k}"

    @case("TAG-005", M, "Exactly 4 individual assets with unique Tag Numbers (8 digits + Luhn check digit)", "after TAG-003/004",
          "4 live products on the line; 4 distinct tags; each a valid 8-digit Tag Number")
    def _():
        rows = qa("select tag_number from products where purchase_item_id=? and is_deleted=0", L)
        tags = [x[0] for x in rows]
        ok = len(tags) == 4 and len(set(tags)) == 4 and all(new_tag(t) for t in tags)
        return ok, f"tags {tags}", f"DB products where purchase_item_id={L}"

    @case("TAG-006", M, "Every asset keeps Piece Rate 250, links to the row and receipt, has no weight/purity",
          "4 assets", "pcs=1, pcs_rate=250.00, total_amount=250.00, purchase_rate 0, gross/net/pure 0, purity_id NULL, transaction_type 'piece', receipt_number = receipt, purchase_item_id = line")
    def _():
        rows = qa("select * from products where purchase_item_id=? and is_deleted=0", L)
        bad = [dict(r)["tag_number"] for r in rows if not (
            r["pcs"] == 1 and D(r["pcs_rate"]) == 250 and D(r["total_amount"]) == 250 and D(r["gross_wt"]) == 0
            and D(r["net_wt"]) == 0 and D(r["pure_wt"]) == 0 and r["purity_id"] is None and r["transaction_type"] == "piece"
            and r["receipt_number"] == R and r["purchase_item_id"] == L and r["dealer_id"] == S["dealer_a"])]
        return not bad and len(rows) == 4, f"{len(rows)} assets checked; mismatching: {bad or 'none'}; sample pcs_rate={rows[0]['pcs_rate']} purchase_rate={rows[0]['purchase_rate']}", f"DB products line {L}"

    @case("TAG-007", M, "Purchase total stays 1000 after tagging; sum of asset values = line value", "acceptance purchase",
          "purchase total_with_tax 1000.00 unchanged; sum(total_amount of 4 assets) = 1000.00")
    def _():
        p = C.get(f"/purchases/{acc['id']}").body
        s = q1("select sum(total_amount) from products where purchase_item_id=? and is_deleted=0", L)[0]
        ok = D(p["total_with_tax"]) == 1000 and D(p["items"][0]["tot_piece_rate"]) == 1000 and D(s) == 1000 and p["items"][0]["tagged_qty"] == 4
        return ok, f"purchase total {p['total_with_tax']}; line tagged {p['items'][0]['tagged_qty']} pending {p['items'][0]['pending_qty']}; sum assets {s}", f"purchase {acc['id']}"

    @case("TAG-008", M, "Each tagging is audited once with its key", "after TAG-003/004", "2 'tag' audit rows for the line, listing the created tags")
    def _():
        rows = qa("select after from audit_logs where action='tag' and entity_type='purchase_item' and entity_id=?", L)
        n = len(rows)
        return n == 2, f"{n} tag audit rows: {[json.loads(r[0]).get('tags') for r in rows]}", "audit_logs"

    # ---- edge cases on a second Piece purchase
    e = create_posted(C, "T-EDGE", [piece_line(5, "120.50"), gm_line(2, "10.000")])
    S["edge"] = e
    EL, EG, ER = e["items"][0]["id"], e["items"][1]["id"], e["receipt_no"]

    @case("TAG-009", M, "Tag a single piece", f"Piece line 5 @ 120.50 ({ER})", "201; 1 asset with pcs_rate 120.50; pending 4")
    def _():
        r, k, _ = tag(C, ER, EL, qty=1)
        ok = r.status_code == 201 and len(r.body["created"]) == 1 and D(r.body["created"][0]["pcs_rate"]) == D("120.50") and r.body["line"]["pending_qty"] == 4
        return ok, f"{short(r)}; {r.body['created']}; pending {r.body['line']['pending_qty']}", f"key {k}"

    @case("TAG-010", M, "Quantity 0, negative and fractional are rejected", "pending 4", "422 for 0, -1 and 1.5; nothing created; no key recorded")
    def _():
        out = []
        before = n_products(EL)
        for q in (0, -1, 1.5):
            r, k, _ = tag(C, ER, EL, qty=q)
            out.append((q, r.status_code, n_records(k)))
        ok = all(s == 422 and nr == 0 for _, s, nr in out) and n_products(EL) == before
        return ok, f"(qty, status, key records) {out}; live pieces {before}->{n_products(EL)}", "http log"

    @case("TAG-011", M, "Tag more than the pending quantity", "pending 4; request 5",
          "409 'Only 4 piece(s) pending'; nothing created; details.idempotency_checked true; key not consumed")
    def _():
        r, k, _ = tag(C, ER, EL, qty=5)
        ok = r.status_code == 409 and "Only 4" in str(r.body) and r.body.get("details", {}).get("idempotency_checked") is True and n_records(k) == 0 and n_products(EL) == 1
        return ok, f"{short(r)}; details={r.body.get('details')}; key records {n_records(k)}", f"key {k}"

    @case("TAG-012", M, "Piece line given weight items instead of a quantity", "items=[{gross_wt: 5}]",
          "422 'priced per piece: give the number of pieces'")
    def _():
        r, k, _ = tag(C, ER, EL, items=[{"gross_wt": "5"}])
        return r.status_code == 422 and "priced per piece" in str(r.body), short(r), f"key {k}"

    @case("TAG-013", M, "Piece line request with neither quantity nor items", "{receipt, line} only", "422 'enter how many pieces to tag'")
    def _():
        r, k, _ = tag(C, ER, EL)
        return r.status_code == 422 and "how many pieces" in str(r.body), short(r), f"key {k}"

    @case("TAG-014", M, "Tag all remaining pieces at once", "pending 4", "201; 4 assets; pending 0")
    def _():
        r, k, b = tag(C, ER, EL, qty=4)
        S["edge_all"] = (r.body, k, b)
        ok = r.status_code == 201 and len(r.body["created"]) == 4 and r.body["line"]["pending_qty"] == 0
        return ok, f"{short(r)}; pending {r.body['line']['pending_qty']}", f"key {k}"

    @case("TAG-015", M, "Tag an already fully tagged line", "pending 0", "409 'Only 0 piece(s) pending'; nothing created")
    def _():
        r, k, _ = tag(C, ER, EL, qty=1)
        return r.status_code == 409 and "Only 0" in str(r.body) and n_products(EL) == 5, f"{short(r)}; live pieces {n_products(EL)}", f"key {k}"

    @case("TAG-016", M, "Retry after a successful tagging (same key, same body)", "TAG-014 request",
          "201 with Idempotent-Replayed: true; same 4 tags; no new assets; one key record; one audit row")
    def _():
        body0, k, b = S["edge_all"]
        r = C.post("/inventory/tag", json=b, key=k)
        same = [c["tag_number"] for c in r.body["created"]] == [c["tag_number"] for c in body0["created"]]
        aud = q1("select count(*) from audit_logs where action='tag' and after like ?", f"%{k}%")[0]
        ok = r.status_code == 201 and r.headers.get("Idempotent-Replayed") == "true" and same and n_products(EL) == 5 and n_records(k) == 1 and aud == 1
        return ok, f"{short(r)}; replayed={r.headers.get('Idempotent-Replayed')}; same tags={same}; live pieces {n_products(EL)}; records {n_records(k)}; audits {aud}", f"key {k}"

    @case("TAG-017", M, "Client-sent classification is ignored (derived from the purchase line)",
          "gm line of same receipt; request adds category_id/purity of another type", "201; asset gets the LINE's category/subcategory/purity")
    def _():
        r, k, _ = tag(C, ER, EG, items=[{"gross_wt": "4.000"}], category_id=S["cat_bangles"], subcategory_id=S["sub_bangle"], purity_id=1)
        pid = r.body["created"][0]["id"]
        p = q1("select category_id, subcategory_id, purity_id from products where id=?", pid)
        ok = r.status_code == 201 and p["category_id"] == S["cat_anklets"] and p["subcategory_id"] == S["sub_anklet"] and p["purity_id"] == 3
        return ok, f"{short(r)}; stored cat={p['category_id']} sub={p['subcategory_id']} purity_id={p['purity_id']}", f"product {pid}"

    @case("TAG-018", M, "Void one tagged Piece asset: pending goes back up", "fully tagged Piece line (5/5)",
          "DELETE with reason 204; status voided; line tagged 4 / pending 1; void audit row")
    def _():
        pid = q1("select id from products where purchase_item_id=? and is_deleted=0 order by id limit 1", EL)[0]
        S["edge_voided"] = pid
        x = C.delete(f"/inventory/{pid}", params={"reason": f"{RUN} void test"})
        st = C.get(f"/inventory/receipt/{ER}").body["lines"][0]
        p = q1("select status, is_deleted, void_reason from products where id=?", pid)
        aud = q1("select count(*) from audit_logs where action='void' and entity_type='product' and entity_id=?", pid)[0]
        ok = x.status_code == 204 and p["status"] == "voided" and st["tagged_qty"] == 4 and st["pending_qty"] == 1 and aud == 1
        return ok, f"DELETE {x.status_code}; status={p['status']} deleted={p['is_deleted']}; tagged {st['tagged_qty']} pending {st['pending_qty']}; void audits {aud}", f"product {pid}"

    @case("TAG-019", M, "Retag after voiding: new unique tag, voided tag never reused", "pending 1 after TAG-018",
          "201; new Tag Number different from every earlier tag; voided tag still resolves (status voided)")
    def _():
        vt = q1("select tag_number from products where id=?", S["edge_voided"])[0]
        r, k, _ = tag(C, ER, EL, qty=1)
        nt = r.body["created"][0]["tag_number"]
        dup = q1("select count(*) from products where tag_number=?", nt)[0]
        v = C.get(f"/inventory/asset/{vt}")
        ok = r.status_code == 201 and nt != vt and dup == 1 and v.status_code == 200 and v.body["status"] == "voided"
        return ok, f"{short(r)}; new {nt}; voided {vt} -> GET asset {v.status_code} status {v.body.get('status')}", f"key {k}"

    @case("TAG-020", M, "Cancel the originating purchase: live pieces reversed, voided stays voided", f"{ER} with 5 live pieces + 1 voided",
          "cancel 200; all 6 live pieces (5 Piece + 1 gm) reversed (keep tag + link); voided piece unchanged; 6 'reverse' change-log rows")
    def _():
        c = C.post(f"/purchases/{e['id']}/cancel", json={"reason": f"{RUN} cancel piece"})
        rows = qa("select status, count(*) from products where purchase_item_id in (?,?) group by status", EL, EG)
        rev_logs = q1("select count(*) from purchase_change_logs where purchase_id=? and change_type='reverse'", e["id"])[0]
        st = dict((r[0], r[1]) for r in rows)
        ok = c.status_code == 200 and c.body["status"] == "cancelled" and st.get("reversed") == 6 and st.get("voided") == 1 and st.get("in_stock") is None and rev_logs == 6
        return ok, f"cancel {short(c)}; statuses {st}; reverse log rows {rev_logs}", f"purchase {e['id']}"

    @case("TAG-021", M, "Tagging from a cancelled receipt", "TAG-020 purchase", "422 'is cancelled; only posted purchases can be tagged'; nothing created")
    def _():
        r, k, _ = tag(C, ER, EG, items=[{"gross_wt": "1"}])
        return r.status_code == 422 and "cancelled" in str(r.body) and n_records(k) == 0, short(r), f"key {k}"

    @case("TAG-022", M, "Unknown receipt and draft purchase", "receipt 'NOPE-123'", "404 not_found for status and tag; no key recorded")
    def _():
        g = C.get("/inventory/receipt/NOPE-123")
        r, k, _ = tag(C, "NOPE-123", EL, qty=1)
        return g.status_code == 404 and r.status_code == 404 and n_records(k) == 0 and not (r.body.get("details") or {}).get("idempotency_checked"), \
            f"GET {short(g)}; POST {short(r)} details={r.body.get('details')}", f"key {k}"

    @case("TAG-023", M, "Purchase line from another receipt", "acceptance receipt + edge purchase line id",
          "422 'That purchase line does not belong to this receipt'")
    def _():
        r, k, _ = tag(C, R, EG, items=[{"gross_wt": "1"}])
        return r.status_code == 422 and "does not belong" in str(r.body), short(r), f"key {k}"


# ================================================================== D. GM TAGGING
def section_gm_tagging(A, C):
    M = "gm tagging"
    S = STATE
    g = create_posted(C, "G-MIX", [gm_line(3, "30.000"), gm_line(1, "5.000", purity="91.6"), piece_line(2, "75")])
    S["gm"] = g
    GA, GB, GC, GR = g["items"][0]["id"], g["items"][1]["id"], g["items"][2]["id"], g["receipt_no"]

    @case("GM-001", M, "Standard gm tagging: 2 pieces with different weights", f"gm line 3 pcs 30 g 92.5% ({GR})",
          "201; 2 assets; net = gross; pure = gross x 0.925; purity master 92.5; valid 8-digit tags; transaction_type gm")
    def _():
        r, k, _ = tag(C, GR, GA, items=[{"gross_wt": "10.000", "mc": "5", "mc_type": "/gm"}, {"gross_wt": "12.345"}])
        rows = qa("select tag_number, gross_wt, net_wt, pure_wt, purity_id, transaction_type, net_mc from products where purchase_item_id=? order by id", GA)
        ok = (r.status_code == 201 and len(rows) == 2 and all(new_tag(x[0]) for x in rows)
              and D(rows[0][3]) == D("9.250") and D(rows[1][3]) == D("11.419") and rows[0][4] == 3 and rows[0][5] == "gm"
              and D(rows[0][6]) == D("50.00") and r.body["line"]["pending_qty"] == 1)
        return ok, f"{short(r)}; rows {[tuple(x) for x in rows]}; pending {r.body['line']['pending_qty']} pending_g {r.body['line']['pending_g_wt']}", f"key {k}"

    @case("GM-002", M, "Pending gross weight after partial tagging", "after GM-001", "pending_g_wt = 30.000 - 22.345 = 7.655")
    def _():
        ln = C.get(f"/inventory/receipt/{GR}").body["lines"][0]
        return D(ln["pending_g_wt"]) == D("7.655") and D(ln["tagged_g_wt"]) == D("22.345"), f"tagged_g {ln['tagged_g_wt']} pending_g {ln['pending_g_wt']}", f"receipt {GR}"

    @case("GM-003", M, "Missing / zero / negative / non-numeric piece Gross Wt", "gm line pending 1",
          "422 for each; nothing created")
    def _():
        outs = []
        for it in ({}, {"gross_wt": "0"}, {"gross_wt": "-1"}, {"gross_wt": "x"}):
            r, k, _ = tag(C, GR, GA, items=[it])
            outs.append(r.status_code)
        return outs == [422] * 4 and n_products(GA) == 2, f"statuses {outs}; live pieces {n_products(GA)}", "http log"

    @case("GM-004", M, "Overweight gm tagging is rejected (GM-012, zero tolerance)", "pending 7.655 g; tag 1 piece of 8.000 g",
          "409 tag_weight_exceeded 'Cannot tag 8.000 g. Only 7.655 g is available for tagging against this purchase.'; "
          "nothing created; no key record; refusal carries idempotency_checked")
    def _():
        r, k, _ = tag(C, GR, GA, items=[{"gross_wt": "8.000"}])
        ok = (r.status_code == 409 and r.body.get("code") == "tag_weight_exceeded"
              and r.body.get("message") == "Cannot tag 8.000 g. Only 7.655 g is available for tagging against this purchase."
              and (r.body.get("details") or {}).get("idempotency_checked") is True
              and n_products(GA) == 2 and n_records(k) == 0)
        return ok, f"{short(r)}; live pieces {n_products(GA)}; key records {n_records(k)}", f"key {k}"

    @case("GM-015", M, "Weight within the remaining purchased limit is accepted", "pending 7.655 g; tag exactly 7.655 g",
          "201; line 3/3, tagged 30.000 g, pending 0.000 g; no warning")
    def _():
        r, k, _ = tag(C, GR, GA, items=[{"gross_wt": "7.655"}])
        ln = r.body.get("line") or {}
        ok = (r.status_code == 201 and r.body.get("warnings") == [] and ln.get("pending_qty") == 0
              and D(ln.get("tagged_g_wt", 0)) == D("30.000") and D(ln.get("pending_g_wt", 1)) == D("0.000"))
        return ok, f"{short(r)}; tagged_g {ln.get('tagged_g_wt')} pending_g {ln.get('pending_g_wt')}", f"key {k}"

    @case("GM-005", M, "More weight items than pending pieces", "gm line fully tagged (3/3)", "409 'Only 0 piece(s) pending'")
    def _():
        r, k, _ = tag(C, GR, GA, items=[{"gross_wt": "1"}])
        return r.status_code == 409, short(r), f"key {k}"

    @case("GM-006", M, "Purity lookup: line purity not in the Purity master", "gm line purity 91.6 (no master row for Silver)",
          "422 'purity 91.6% is not in the Purity master'; nothing created; refusal carries idempotency_checked")
    def _():
        r, k, _ = tag(C, GR, GB, items=[{"gross_wt": "5"}])
        ok = r.status_code == 422 and "Purity master" in str(r.body) and n_products(GB) == 0
        return ok, f"{short(r)}; details {r.body.get('details')}", f"key {k}"

    @case("GM-007", M, "gm line given a quantity instead of weights", "gm line", "422 'priced by weight: enter each piece's weight details'")
    def _():
        r, k, _ = tag(C, GR, GB, qty=1)
        return r.status_code == 422 and "priced by weight" in str(r.body), short(r), f"key {k}"

    @case("GM-008", M, "gm line with an empty items list", "gm line", "422 'Enter at least one piece to tag'")
    def _():
        r, k, _ = tag(C, GR, GB, items=[])
        return r.status_code == 422 and "at least one piece" in str(r.body), short(r), f"key {k}"

    @case("GM-009", M, "Mixed receipt: Piece row tagged by quantity in the same receipt", "row 3 Piece 2 @ 75",
          "201; 2 piece assets (valid 8-digit tags, rate 75); gm rows unaffected")
    def _():
        r, k, _ = tag(C, GR, GC, qty=2)
        ok = r.status_code == 201 and all(new_tag(c["tag_number"]) and D(c["pcs_rate"]) == 75 for c in r.body["created"])
        return ok, f"{short(r)}; {[c['tag_number'] for c in r.body['created']]}", f"key {k}"

    @case("GM-010", M, "gm void releases its weight; retag within it", "gm line fully tagged (30.000 g)",
          "void 204 -> pending 1, tagged 22.345 g, pending_g 7.655 g; 7.656 g refused; retag 7.600 g 201")
    def _():
        pid = q1("select id from products where purchase_item_id=? and is_deleted=0 order by id desc limit 1", GA)[0]
        x = C.delete(f"/inventory/{pid}", params={"reason": f"{RUN} gm void"})
        ln = C.get(f"/inventory/receipt/{GR}").body["lines"][0]
        over, _, _ = tag(C, GR, GA, items=[{"gross_wt": "7.656"}])
        r, k, _ = tag(C, GR, GA, items=[{"gross_wt": "7.600"}])
        ok = (x.status_code == 204 and ln["pending_qty"] == 1 and D(ln["tagged_g_wt"]) == D("22.345")
              and D(ln["pending_g_wt"]) == D("7.655") and over.status_code == 409
              and over.body.get("code") == "tag_weight_exceeded" and r.status_code == 201 and r.body["line"]["pending_qty"] == 0)
        return ok, (f"void {x.status_code}; after void pending {ln['pending_qty']} tagged_g {ln['tagged_g_wt']} "
                    f"pending_g {ln['pending_g_wt']}; 7.656 g {short(over)}; retag {short(r)}"), f"product {pid}"

    @case("GM-016", M, "Simultaneous gm taggings that together exceed the available weight (true parallel HTTP)",
          "new gm line 12.000 g / 6 pcs, 7.500 g tagged; two concurrent requests of 3.000 g (different keys)",
          "Exactly one 201 and one 409 tag_weight_exceeded 'Only 1.500 g is available'; tagged 10.500 g <= 12.000 g",
          method="Live concurrent API")
    def _():
        w = create_posted(C, "G-CONC", [gm_line(6, "12.000")])
        WR, WL = w["receipt_no"], w["items"][0]["id"]
        first, _, _ = tag(C, WR, WL, items=[{"gross_wt": "7.500"}])
        ka, kb = new_key("wa"), new_key("wb")
        body = {"receipt_no": WR, "purchase_item_id": WL, "items": [{"gross_wt": "3.000"}]}

        async def go():
            async with httpx.AsyncClient(timeout=60) as c:
                h = {"Authorization": f"Bearer {C.token}"}
                t = []

                async def one(key):
                    t0 = time.time()
                    r = await c.post(f"{BASE}/inventory/tag", json=body, headers={**h, "Idempotency-Key": key})
                    t.append((t0, time.time()))
                    return r
                return await asyncio.gather(one(ka), one(kb)), t
        rs, t = asyncio.run(go())
        overlap = max(a for a, _ in t) < min(b for _, b in t)
        for r in rs:
            if r.status_code == 201:
                STATE["created"].setdefault("tags", []).extend(c["tag_number"] for c in r.json()["created"])
        sts = sorted(r.status_code for r in rs)
        refused = [r.json() for r in rs if r.status_code == 409]
        tagged_g = D(str(q1("select coalesce(sum(gross_wt),0) from products where purchase_item_id=? and is_deleted=0", WL)[0])).quantize(Q3)
        ok = (first.status_code == 201 and sts == [201, 409] and refused and refused[0].get("code") == "tag_weight_exceeded"
              and "Only 1.500 g is available" in refused[0].get("message", "") and tagged_g == D("10.500")
              and n_records(ka) + n_records(kb) == 1)
        return ok, (f"statuses {sts}; refusal {[x.get('message') for x in refused]}; tagged {tagged_g} g of 12.000 g; "
                    f"records {n_records(ka)}+{n_records(kb)}; all requests in flight together={overlap}"), f"receipt {WR}; keys {ka}, {kb}"

    @case("GM-011", M, "Purchase-to-inventory traceability (asset detail overlay)", "a gm asset of this receipt",
          "GET /inventory/{id}: purchase_id, purchase_line_no 1, receipt_number, dealer, invoice (purchase_order_number) all from the purchase")
    def _():
        pid = q1("select id from products where purchase_item_id=? and is_deleted=0 order by id limit 1", GA)[0]
        d = C.get(f"/inventory/{pid}").body
        ok = d["purchase_id"] == g["id"] and d["purchase_line_no"] == 1 and d["receipt_number"] == GR and d["dealer"]["id"] == S["dealer_a"] and d["purchase_order_number"] == g["invoice_no"]
        return ok, f"purchase_id {d['purchase_id']} line {d['purchase_line_no']} receipt {d['receipt_number']} dealer {d['dealer']} invoice {d['purchase_order_number']}", f"product {pid}"


# ================================================================== E. IDEMPOTENCY / CONCURRENCY
def section_idempotency(A, C, C2, R_):
    M = "Idempotency"
    S = STATE
    p = create_posted(C, "I-IDEM", [piece_line(40, "100"), piece_line(3, "50"), gm_line(3, "9.000")])
    S["idem"] = p
    L1, L2, L3, R = p["items"][0]["id"], p["items"][1]["id"], p["items"][2]["id"], p["receipt_no"]
    k1 = new_key("k1")
    b1 = {"receipt_no": R, "purchase_item_id": L1, "quantity": 2}

    @case("IDEM-001", M, "Same key + same payload submitted twice (sequential)", f"Piece line 40 @ 100 ({R})",
          "1st 201 (not replayed); 2nd 201 with Idempotent-Replayed: true and identical body; 2 assets total; 1 key record; 1 audit row")
    def _():
        r1 = C.post("/inventory/tag", json=b1, key=k1)
        STATE["created"].setdefault("tags", []).extend(c["tag_number"] for c in r1.body["created"])
        r2 = C.post("/inventory/tag", json=b1, key=k1)
        aud = q1("select count(*) from audit_logs where action='tag' and after like ?", f"%{k1}%")[0]
        ok = (r1.status_code == 201 and r1.headers.get("Idempotent-Replayed") is None and r2.status_code == 201
              and r2.headers.get("Idempotent-Replayed") == "true" and r1.body == r2.body and n_products(L1) == 2 and n_records(k1) == 1 and aud == 1)
        return ok, f"1st {r1.status_code} replayed={r1.headers.get('Idempotent-Replayed')}; 2nd {r2.status_code} replayed={r2.headers.get('Idempotent-Replayed')}; bodies equal={r1.body == r2.body}; assets {n_products(L1)}; records {n_records(k1)}; audits {aud}", f"key {k1}"

    @case("IDEM-002", M, "Same key + different quantity (same user, same line)", "IDEM-001 key; quantity 3",
          "409 idempotency_conflict; resolution recorded_for_this_line with the recorded result; tagging_performed false; still 2 assets")
    def _():
        r = C.post("/inventory/tag", json={**b1, "quantity": 3}, key=k1)
        d = r.body.get("details") or {}
        ok = r.status_code == 409 and r.body.get("code") == "idempotency_conflict" and d.get("resolution") == "recorded_for_this_line" \
            and d.get("tagging_performed") is False and d.get("recorded", {}).get("created") and n_products(L1) == 2
        return ok, f"{short(r)}; resolution {d.get('resolution')}; recorded tags {[c['tag_number'] for c in d.get('recorded', {}).get('created', [])]}; assets {n_products(L1)}", f"key {k1}"

    @case("IDEM-003", M, "Same key + different purchase line", "IDEM-001 key on line 2",
          "409 idempotency_conflict, resolution not_this_operation; line 2 untouched")
    def _():
        r = C.post("/inventory/tag", json={"receipt_no": R, "purchase_item_id": L2, "quantity": 1}, key=k1)
        d = r.body.get("details") or {}
        ok = r.status_code == 409 and d.get("resolution") == "not_this_operation" and "recorded" not in d and n_products(L2) == 0
        return ok, f"{short(r)}; details {d}", f"key {k1}"

    @case("IDEM-004", M, "Same key + same payload from a different user", "IDEM-001 key, user creator2",
          "409 not_this_operation; no recorded result disclosed; nothing tagged")
    def _():
        r = C2.post("/inventory/tag", json=b1, key=k1)
        d = r.body.get("details") or {}
        ok = r.status_code == 409 and d.get("resolution") == "not_this_operation" and "recorded" not in d and n_products(L1) == 2
        return ok, f"{short(r)}; details {d}", f"key {k1}"

    @case("IDEM-005", M, "Five simultaneous requests with the same key (true parallel HTTP)", "Piece line; quantity 1; 5 concurrent POSTs",
          "Exactly 1 asset created; all 5 answers 201 with the same tag; 4 replayed; 1 key record",
          method="Live concurrent API")
    def _():
        k = new_key("conc")
        body = {"receipt_no": R, "purchase_item_id": L1, "quantity": 1}
        before = n_products(L1)

        async def go():
            async with httpx.AsyncClient(timeout=60) as c:
                h = {"Authorization": f"Bearer {C.token}", "Idempotency-Key": k}
                t = []

                async def one():
                    t0 = time.time()
                    r = await c.post(f"{BASE}/inventory/tag", json=body, headers=h)
                    t.append((t0, time.time()))
                    return r
                rs = await asyncio.gather(*[one() for _ in range(5)])
                return rs, t
        rs, t = asyncio.run(go())
        overlap = max(a for a, _ in t) < min(b for _, b in t)
        tags = {tuple(c["tag_number"] for c in r.json()["created"]) for r in rs if r.status_code == 201}
        rep = sum(1 for r in rs if r.headers.get("Idempotent-Replayed") == "true")
        STATE["created"].setdefault("tags", []).extend(next(iter(tags), ()))
        ok = all(r.status_code == 201 for r in rs) and len(tags) == 1 and rep == 4 and n_products(L1) == before + 1 and n_records(k) == 1
        return ok, f"statuses {[r.status_code for r in rs]}; distinct tag sets {tags}; replayed {rep}; assets {before}->{n_products(L1)}; records {n_records(k)}; all requests in flight together={overlap}", f"key {k}"

    @case("IDEM-006", M, "Two different keys racing for the final pending quantity (parallel)", "line 2 (3 pcs): tag 1, then 2 keys each ask for the last 2 at once",
          "Exactly one 201 and one 409 'Only 0 piece(s) pending'; line ends at 3/3, never 5", method="Live concurrent API")
    def _():
        tag(C, R, L2, qty=1)
        ka, kb = new_key("racea"), new_key("raceb")
        body = {"receipt_no": R, "purchase_item_id": L2, "quantity": 2}

        async def go():
            async with httpx.AsyncClient(timeout=60) as c:
                h = {"Authorization": f"Bearer {C.token}"}
                return await asyncio.gather(c.post(f"{BASE}/inventory/tag", json=body, headers={**h, "Idempotency-Key": ka}),
                                            c.post(f"{BASE}/inventory/tag", json=body, headers={**h, "Idempotency-Key": kb}))
        rs = asyncio.run(go())
        sts = sorted(r.status_code for r in rs)
        for r in rs:
            if r.status_code == 201:
                STATE["created"].setdefault("tags", []).extend(c["tag_number"] for c in r.json()["created"])
        ok = sts == [201, 409] and n_products(L2) == 3 and n_records(ka) + n_records(kb) == 1
        return ok, f"statuses {sts}; messages {[r.json().get('message', '')[:60] for r in rs]}; line 2 live pieces {n_products(L2)}; records {n_records(ka)}+{n_records(kb)}", f"keys {ka}, {kb}"

    @case("IDEM-007", M, "Server commits but the response is lost; client retries with the same key",
          "Client sends, discards the answer (simulated loss after commit), retries", "Retry 201 replayed with the original tags; only 1 asset added")
    def _():
        k = new_key("lost")
        body = {"receipt_no": R, "purchase_item_id": L1, "quantity": 1}
        before = n_products(L1)
        C.post("/inventory/tag", json=body, key=k)  # answer deliberately ignored
        after_first = n_products(L1)
        r = C.post("/inventory/tag", json=body, key=k)
        STATE["created"].setdefault("tags", []).extend(c["tag_number"] for c in r.body["created"])
        ok = r.status_code == 201 and r.headers.get("Idempotent-Replayed") == "true" and after_first == before + 1 and n_products(L1) == before + 1
        return ok, f"assets {before}->{after_first} (first, answer dropped) -> {n_products(L1)} after retry; retry {r.status_code} replayed={r.headers.get('Idempotent-Replayed')}", f"key {k}", \
            "Simulated: the client ignores the committed answer (network loss after commit)."

    @case("IDEM-008", M, "Server never receives the first attempt; retry is processed as new",
          "1st attempt sent to a closed port (connection refused), retry to the real server with the same key",
          "1st attempt: connection error, nothing recorded; retry 201 NOT replayed; 1 asset added")
    def _():
        k = new_key("never")
        body = {"receipt_no": R, "purchase_item_id": L1, "quantity": 1}
        before = n_products(L1)
        try:
            C.post("/inventory/tag", json=body, key=k, base=DEAD, timeout=5)
            first = "unexpected answer"
        except httpx.ConnectError as e:
            first = f"ConnectError ({e.__class__.__name__})"
        rec_after_first = n_records(k)
        r = C.post("/inventory/tag", json=body, key=k)
        STATE["created"].setdefault("tags", []).extend(c["tag_number"] for c in r.body["created"])
        ok = first.startswith("ConnectError") and rec_after_first == 0 and r.status_code == 201 and r.headers.get("Idempotent-Replayed") is None and n_products(L1) == before + 1
        return ok, f"1st: {first}; records after 1st {rec_after_first}; retry {r.status_code} replayed={r.headers.get('Idempotent-Replayed')}; assets {before}->{n_products(L1)}", f"key {k}"

    @case("IDEM-011", M, "Malformed Idempotency-Key values", "keys: 'short', 'has space key', 129 chars, 'bad/slash1', non-ASCII, empty",
          "422 validation_error for each; nothing created; nothing recorded")
    def _():
        before = n_products(L1)
        outs = []
        for k in ("short", "has space key", "x" * 129, "bad/slash1", "ключ-ключ-ключ", ""):
            try:
                r = C.post("/inventory/tag", json={"receipt_no": R, "purchase_item_id": L1, "quantity": 1}, key=k)
                outs.append((k[:12], r.status_code, r.body.get("code") if isinstance(r.body, dict) else None))
            except Exception as e:  # noqa: BLE001 — non-ASCII header refused by the client itself
                outs.append((k[:12], f"client refused: {type(e).__name__}", None))
        sent = [o for o in outs if isinstance(o[1], int)]
        ok = all(o[1] == 422 for o in sent) and n_products(L1) == before
        return ok, f"{outs}; assets {before}->{n_products(L1)}", "http log", "Non-ASCII keys cannot be sent as an HTTP header by the client (rejected before sending)."

    @case("IDEM-012", M, "Missing Idempotency-Key header", "POST /inventory/tag without the header",
          "422 'Idempotency-Key header is required'; nothing created")
    def _():
        before = n_products(L1)
        r = C.post("/inventory/tag", json={"receipt_no": R, "purchase_item_id": L1, "quantity": 1})
        return r.status_code == 422 and "Idempotency-Key" in str(r.body) and n_products(L1) == before, short(r), "http log"

    @case("IDEM-013", M, "Idempotency conflict leaves no trace", "IDEM-002/003/004 conflicts",
          "Still exactly 1 record for the key; no additional audit rows; line counts unchanged")
    def _():
        aud = q1("select count(*) from audit_logs where action='tag' and after like ?", f"%{k1}%")[0]
        return n_records(k1) == 1 and aud == 1, f"records {n_records(k1)}; audits {aud}", f"key {k1}"

    @case("IDEM-015", M, "Status lookup of an existing request (own key)", "IDEM-001 key, same user",
          "200 status 'recorded', receipt, line id and the original result")
    def _():
        r = C.get(f"/inventory/tag-requests/{k1}")
        ok = r.status_code == 200 and r.body["status"] == "recorded" and r.body["purchase_item_id"] == L1 and r.body["receipt_no"] == R and len(r.body["result"]["created"]) == 2
        return ok, f"{short(r)}; {r.body.get('status')} line {r.body.get('purchase_item_id')} created {len(r.body.get('result', {}).get('created', []))}", f"key {k1}"

    @case("IDEM-016", M, "Status lookup of another user's request", "IDEM-001 key, user creator2; compare with a never-used key",
          "404 not_found, details.recorded false — identical to a never-used key (no disclosure)")
    def _():
        a = C2.get(f"/inventory/tag-requests/{k1}")
        b = C2.get(f"/inventory/tag-requests/{new_key('none')}")
        ok = a.status_code == 404 and a.body == b.body and a.body.get("details", {}).get("recorded") is False
        return ok, f"other user's key: {short(a)} {a.body.get('details')}; unused key: {short(b)}; identical={a.body == b.body}", f"key {k1}"

    # ---- 17/18: permission revoked after a committed request with a lost answer, then restored
    cu = S["users"]["creator"]

    def set_perms(perms):
        r = A.put(f"/rbac/users/{cu['id']}", json={"permission_codes": perms})
        assert r.status_code == 200, short(r)

    k17 = new_key("perm")
    body17 = {"receipt_no": R, "purchase_item_id": L1, "quantity": 1}

    @case("IDEM-017", M, "Permission revoked after a committed request whose answer was lost",
          "creator tags (answer dropped); admin removes inventory:create; creator retries same key; then status lookup",
          "Retry 403 permission_denied WITHOUT idempotency_checked (stays unresolved); status lookup 200 'recorded' (inventory:read); asset count +1 only")
    def _():
        before = n_products(L1)
        C.post("/inventory/tag", json=body17, key=k17)  # answer dropped
        set_perms([x for x in cu["perms"] if x != "inventory:create"])
        r = C.post("/inventory/tag", json=body17, key=k17)
        s = C.get(f"/inventory/tag-requests/{k17}")
        d = r.body.get("details") if isinstance(r.body, dict) else None
        ok = r.status_code == 403 and not (d or {}).get("idempotency_checked") and s.status_code == 200 and s.body["status"] == "recorded" and n_products(L1) == before + 1
        return ok, f"retry {short(r)} details={d}; status lookup {s.status_code} {s.body.get('status')}; assets {before}->{n_products(L1)}", f"key {k17}"

    @case("IDEM-018", M, "Permission restored, then the same request is retried", "after IDEM-017; admin restores inventory:create",
          "201 replayed (Idempotent-Replayed: true), same tag as recorded; no new asset")
    def _():
        set_perms(cu["perms"])
        before = n_products(L1)
        r = C.post("/inventory/tag", json=body17, key=k17)
        s = C.get(f"/inventory/tag-requests/{k17}")
        STATE["created"].setdefault("tags", []).extend(c["tag_number"] for c in r.body["created"])
        same = r.body["created"] == s.body["result"]["created"]
        ok = r.status_code == 201 and r.headers.get("Idempotent-Replayed") == "true" and same and n_products(L1) == before
        return ok, f"{short(r)} replayed={r.headers.get('Idempotent-Replayed')}; same as recorded={same}; assets {before}->{n_products(L1)}", f"key {k17}"

    @case("IDEM-025", M, "Retry with extra undeclared fields / different key order counts as the same request", "IDEM-001 key; body re-ordered + 'category_id' added",
          "201 replayed (fingerprint covers declared fields only); no new asset")
    def _():
        before = n_products(L1)
        body = {"quantity": 2, "category_id": 999, "purchase_item_id": L1, "receipt_no": R}
        r = C.post("/inventory/tag", json=body, key=k1)
        ok = r.status_code == 201 and r.headers.get("Idempotent-Replayed") == "true" and n_products(L1) == before
        return ok, f"{short(r)} replayed={r.headers.get('Idempotent-Replayed')}; assets {before}->{n_products(L1)}", f"key {k1}"

    @case("IDEM-026", M, "Keys are case-sensitive (opaque)", "upper-case variant of IDEM-001 key, same body",
          "Treated as a different key: processed as a new tagging (201, not replayed)")
    def _():
        before = n_products(L1)
        r = C.post("/inventory/tag", json=b1, key=k1.upper())
        if r.status_code == 201:
            STATE["created"].setdefault("tags", []).extend(c["tag_number"] for c in r.body["created"])
        ok = r.status_code == 201 and r.headers.get("Idempotent-Replayed") is None and n_products(L1) == before + 2
        return ok, f"{short(r)} replayed={r.headers.get('Idempotent-Replayed')}; assets {before}->{n_products(L1)}", f"key {k1.upper()}", "Documented: keys are client-generated and opaque; case differences make a new key."

    @case("IDEM-027", M, "Refusals before the key check carry no idempotency_checked marker; after it they do",
          "unknown receipt (before lock) vs over-quantity (after lock)", "404 without marker; 409 with details.idempotency_checked = true")
    def _():
        a, _, _ = tag(C, "NOPE-XYZ", L1, qty=1)
        b, _, _ = tag(C, R, L2, qty=1)
        ok = a.status_code == 404 and not (a.body.get("details") or {}).get("idempotency_checked") and b.status_code == 409 and b.body["details"].get("idempotency_checked") is True
        return ok, f"before lock: {short(a)} {a.body.get('details')}; after lock: {short(b)} {b.body.get('details')}", "http log"

    @case("IDEM-028", M, "A refused request does not consume its key", "key used for an over-quantity request (409), then for a valid request",
          "First 409 (no record); second with same key but valid body 201 processed new")
    def _():
        k = new_key("reuse")
        a = C.post("/inventory/tag", json={"receipt_no": R, "purchase_item_id": L1, "quantity": 999}, key=k)
        b = C.post("/inventory/tag", json={"receipt_no": R, "purchase_item_id": L1, "quantity": 1}, key=k)
        if b.status_code == 201:
            STATE["created"].setdefault("tags", []).extend(c["tag_number"] for c in b.body["created"])
        ok = a.status_code == 409 and b.status_code == 201 and b.headers.get("Idempotent-Replayed") is None and n_records(k) == 1
        return ok, f"1st {short(a)}; 2nd {b.status_code} replayed={b.headers.get('Idempotent-Replayed')}; records {n_records(k)}", f"key {k}"

    record("IDEM-014-API", M, "Undetermined conflict resolution (same user/line, record without a stored result)", "Cannot be produced through the API (every committed record stores its result)",
           "409 resolution 'undetermined', tagging_performed false", "Not reproducible live without tampering with the DB; covered by code inspection only",
           "NOT RUN", "tagging._conflict (resolution 'undetermined')", "Would require writing an inconsistent row into inventory_tag_requests — not done on the dev DB.", method="—")


# ================================================================== F. LIFECYCLE / AMENDMENTS
def section_lifecycle(A, C, NA):
    M = "Amend/lifecycle"
    S = STATE
    p = create_posted(C, "L-LIFE", [piece_line(4, "250"), gm_line(2, "20.000"), piece_line(2, "10")])
    S["life"] = p
    L1, L2, L3, R = p["items"][0]["id"], p["items"][1]["id"], p["items"][2]["id"], p["receipt_no"]
    tag(C, R, L1, qty=3)
    tag(C, R, L2, items=[{"gross_wt": "9.000"}])

    def cur():
        return C.get(f"/purchases/{p['id']}").body

    def amend(body_over=None, line_over=None, reason=f"{RUN} amendment", who=None):
        d = cur()
        b = resubmit(d, reason=reason)
        for idx, ov in (line_over or {}).items():
            b["items"][idx].update(ov)
        b.update(body_over or {})
        return (who or C).put(f"/purchases/{p['id']}/amend", json=b)

    @case("LIFE-001", M, "Amendment needs a reason (5-500 chars after trimming)", f"Posted {R}", "no reason 422; '  abc  ' 422; nothing changed")
    def _():
        d = cur(); b = resubmit(d, remark="changed")
        a = C.put(f"/purchases/{p['id']}/amend", json=b)
        c = C.put(f"/purchases/{p['id']}/amend", json={**b, "reason": "  abc  "})
        return a.status_code == 422 and c.status_code == 422 and cur()["remark"] == RUN, f"no reason {a.status_code}; short {c.status_code}", f"purchase {p['id']}"

    @case("LIFE-002", M, "Amendment with no changes", "unchanged body + reason", "422 'No changes to amend.'")
    def _():
        r = amend()
        return r.status_code == 422 and "No changes" in str(r.body), short(r), f"purchase {p['id']}"

    @case("LIFE-003", M, "Switch a tagged Piece row to gm", "line 1 has 3 tagged pieces",
          "409 'Transaction Type cannot change — 3 piece(s) are already tagged'")
    def _():
        r = amend(line_over={0: {"transaction_type": "gm", "piece_rate": "0", "gross_wt": "10", "net_wt": "10", "purity": "92.5"}})
        return r.status_code == 409 and "Transaction Type cannot change" in str(r.body), short(r), f"line {L1}"

    @case("LIFE-004", M, "Switch a tagged gm row to Piece", "line 2 has 1 tagged piece", "409 'Transaction Type cannot change'")
    def _():
        r = amend(line_over={1: {"transaction_type": "piece", "piece_rate": "10", "gross_wt": "0", "net_wt": "0", "purity": "0", "rate_per_gram": "0"}})
        return r.status_code == 409 and "Transaction Type cannot change" in str(r.body), short(r), f"line {L2}"

    @case("LIFE-005", M, "Switch an UNTAGGED posted row Piece -> gm", "line 3 (Piece, 0 tagged)",
          "200; line becomes gm; change log row for Transaction Type with old 'Piece'/new 'gm' and the reason")
    def _():
        r = amend(line_over={2: {"transaction_type": "gm", "piece_rate": "0", "gross_wt": "4.000", "net_wt": "4.000", "purity": "92.5", "rate_per_gram": "100"}})
        logs = qa("select field, old_value, new_value, reason from purchase_change_logs where purchase_id=? and purchase_item_id=? and field='transaction_type'", p["id"], L3)
        ok = r.status_code == 200 and r.body["items"][2]["transaction_type"] == "gm" and len(logs) == 1
        return ok, f"{short(r)}; logs {[tuple(x) for x in logs]}", f"line {L3}"

    @case("LIFE-006", M, "Change Category on a tagged line", "line 1 tagged", "409 'Category cannot change'")
    def _():
        r = amend(line_over={0: {"category_id": S["cat_anklets"], "subcategory_id": S["sub_anklet"]}})
        return r.status_code == 409 and "cannot change" in str(r.body), short(r), f"line {L1}"

    @case("LIFE-007", M, "Piece Rate amendment propagates to in-stock pieces only; voided keeps its rate",
          "line 1: 3 tagged; void 1; amend rate 250 -> 275",
          "200; 2 in-stock pieces pcs_rate/total 275; voided piece still 250; 2 'purchase_rate_amend' audits; line value 4x275=1100")
    def _():
        vid = q1("select id from products where purchase_item_id=? and is_deleted=0 order by id limit 1", L1)[0]
        S["life_voided"] = vid
        C.delete(f"/inventory/{vid}", params={"reason": f"{RUN} void before rerate"})
        r = amend(line_over={0: {"piece_rate": "275"}})
        rows = qa("select id, status, pcs_rate, total_amount from products where purchase_item_id=? order by id", L1)
        live = [x for x in rows if x["status"] == "in_stock"]
        void = [x for x in rows if x["status"] == "voided"]
        aud = qa("select entity_id, before, after from audit_logs where action='purchase_rate_amend' and entity_id in (%s)" % ",".join(str(x["id"]) for x in rows))
        ok = (r.status_code == 200 and len(live) == 2 and all(D(x["pcs_rate"]) == 275 and D(x["total_amount"]) == 275 for x in live)
              and len(void) == 1 and D(void[0]["pcs_rate"]) == 250 and len(aud) == 2 and D(r.body["items"][0]["tot_piece_rate"]) == 1100)
        return ok, f"{short(r)}; pieces {[tuple(x) for x in rows]}; rate audits {len(aud)}; line value {r.body['items'][0]['tot_piece_rate']}", f"line {L1}"

    @case("LIFE-008", M, "Quantity below the active tagged quantity", "line 1: 2 live tagged (1 voided)", "pcs 1 -> 409 'must be >= Tagged Qty'")
    def _():
        r = amend(line_over={0: {"pcs": 1}})
        return r.status_code == 409 and "Tagged Qty" in str(r.body), short(r), f"line {L1}"

    @case("LIFE-009", M, "Quantity equal to the active tagged quantity (after voiding)", "line 1: 2 live tagged; pcs 4 -> 2",
          "200; Purchased 2 = Tagged 2; Pending 0; line value 2 x 275 = 550")
    def _():
        r = amend(line_over={0: {"pcs": 2}})
        it = r.body["items"][0] if r.status_code == 200 else {}
        ok = r.status_code == 200 and it["pcs"] == 2 and it["tagged_qty"] == 2 and it["pending_qty"] == 0 and D(it["tot_piece_rate"]) == 550
        return ok, f"{short(r)}; pcs {it.get('pcs')} tagged {it.get('tagged_qty')} pending {it.get('pending_qty')} value {it.get('tot_piece_rate')}", f"line {L1}"

    @case("LIFE-010", M, "gm Gross Wt below the weight already tagged", "line 2: 9.000 g tagged; gross 20 -> 8",
          "409 'Gross Wt 8 would be less than the 9.000g already tagged'")
    def _():
        r = amend(line_over={1: {"gross_wt": "8.000", "net_wt": "8.000"}})
        return r.status_code == 409 and "already tagged" in str(r.body), short(r), f"line {L2}"

    @case("LIFE-011", M, "Dealer amendment carries to live pieces only", "dealer A -> B; line 1 has 2 live + 1 voided",
          "200; live pieces dealer B; voided piece keeps dealer A; change log dealer old/new")
    def _():
        r = amend(body_over={"dealer_id": S["dealer_b"]})
        rows = qa("select status, dealer_id from products where purchase_item_id in (?,?)", L1, L2)
        ok = r.status_code == 200 and all(x["dealer_id"] == S["dealer_b"] for x in rows if x["status"] == "in_stock") \
            and all(x["dealer_id"] == S["dealer_a"] for x in rows if x["status"] == "voided")
        return ok, f"{short(r)}; pieces (status, dealer) {[tuple(x) for x in rows]}", f"purchase {p['id']}"

    @case("LIFE-012", M, "Section amendment moves live pieces (and floor)", "line 1 section 3 -> 9",
          "200; live pieces section 9 (+ its floor); voided piece keeps section 3")
    def _():
        r = amend(line_over={0: {"section_id": 9}})
        rows = qa("select status, section_id, floor_id from products where purchase_item_id=?", L1)
        ok = r.status_code == 200 and all(x["section_id"] == 9 and x["floor_id"] == 71 for x in rows if x["status"] == "in_stock") \
            and all(x["section_id"] == 3 for x in rows if x["status"] == "voided")
        return ok, f"{short(r)}; pieces {[tuple(x) for x in rows]}", f"line {L1}"

    @case("LIFE-013", M, "Product Type change after posting", "posted purchase", "409 'cannot be changed after posting'")
    def _():
        r = amend(body_over={"product_type_id": 8})
        return r.status_code == 409 and "after posting" in str(r.body), short(r), f"purchase {p['id']}"

    @case("LIFE-014", M, "Transaction Date moved to another financial year", "date -> 2025-03-31", "409 'must stay in financial year 2627'")
    def _():
        r = amend(body_over={"transaction_date": "2025-03-31"})
        return r.status_code == 409 and "financial year" in str(r.body), short(r), f"purchase {p['id']}"

    @case("LIFE-015", M, "Remove a tagged line", "drop line 1 from the amendment", "409 'cannot be removed — pieces are already tagged'")
    def _():
        d = cur(); b = resubmit(d, reason=f"{RUN} remove line"); b["items"] = b["items"][1:]
        r = C.put(f"/purchases/{p['id']}/amend", json=b)
        return r.status_code == 409 and "cannot be removed" in str(r.body), short(r), f"line {L1}"

    @case("LIFE-016", M, "Amendment that would break a posting rule (R6)", "line 3 (gm) purity -> 0", "422 'Cannot amend this purchase: ... Purity % is required'")
    def _():
        r = amend(line_over={2: {"purity": "0"}})
        return r.status_code == 422 and "Cannot amend" in str(r.body), short(r), f"line {L3}"

    @case("LIFE-017", M, "Unauthorised amendment and cancellation", "user without purchase:amend / purchase:cancel",
          "403 for both; purchase unchanged")
    def _():
        d = cur()
        a = NA.put(f"/purchases/{p['id']}/amend", json=resubmit(d, remark="x", reason=f"{RUN} unauthorised"))
        c = NA.post(f"/purchases/{p['id']}/cancel", json={"reason": f"{RUN} unauthorised"})
        return a.status_code == 403 and c.status_code == 403 and cur()["status"] == "posted", f"amend {a.status_code}; cancel {c.status_code}", f"purchase {p['id']}"

    @case("LIFE-018", M, "Audit history is complete and ordered", "after LIFE-005..012",
          "GET history: post (amendment 0) + one amendment_no per successful amendment (5), each with reason and old/new values; refused attempts leave no rows")
    def _():
        h = C.get(f"/purchases/{p['id']}/history").body
        nos = sorted({x["amendment_no"] for x in h})
        has_reason = all(x["reason"] for x in h)
        rate = [x for x in h if x["field"] in ("Piece Rate", "piece_rate")]
        ok = nos == [0, 1, 2, 3, 4, 5] and has_reason and rate and D(rate[0]["old_value"]) == 250 and D(rate[0]["new_value"]) == 275
        return ok, f"amendment numbers {nos}; rows {len(h)}; piece-rate row {[(x['old_value'], x['new_value']) for x in rate]}", f"purchase {p['id']} history"

    @case("LIFE-019", M, "Historical values are not silently rewritten", "after amendments",
          "Change log keeps old values; voided piece keeps rate 250, dealer A, section 3; tag audits unchanged")
    def _():
        v = q1("select pcs_rate, dealer_id, section_id, status from products where id=?", S["life_voided"])
        ok = D(v["pcs_rate"]) == 250 and v["dealer_id"] == S["dealer_a"] and v["section_id"] == 3 and v["status"] == "voided"
        return ok, f"voided piece {tuple(v)}", f"product {S['life_voided']}"

    @case("LIFE-020", M, "Cancel a Piece purchase", "life purchase (Piece + gm, live + voided pieces)",
          "200 cancelled; live pieces reversed; voided unchanged; 'cancel' + 'reverse' log rows; excluded from list totals")
    def _():
        c = C.post(f"/purchases/{p['id']}/cancel", json={"reason": f"{RUN} cancel life"})
        st = dict(qa("select status, count(*) from products where purchase_item_id in (?,?,?) group by status", L1, L2, L3))
        ok = c.status_code == 200 and c.body["status"] == "cancelled" and st.get("in_stock") is None and st.get("reversed") == 3 and st.get("voided") == 1
        return ok, f"{short(c)}; product statuses {st}", f"purchase {p['id']}"

    @case("LIFE-021", M, "Cancel a gm-only purchase with tagged pieces", "new gm purchase, 1 piece tagged",
          "200 cancelled; piece reversed")
    def _():
        g = create_posted(C, "L-GMC", [gm_line(2, "6.000")])
        tag(C, g["receipt_no"], g["items"][0]["id"], items=[{"gross_wt": "3.000"}])
        c = C.post(f"/purchases/{g['id']}/cancel", json={"reason": f"{RUN} cancel gm"})
        st = q1("select status from products where purchase_item_id=?", g["items"][0]["id"])[0]
        return c.status_code == 200 and st == "reversed", f"{short(c)}; piece {st}", f"purchase {g['id']} {g['receipt_no']}"

    @case("LIFE-022", M, "Cancellation reason validation", "posted purchase; reason 'abc'", "422; still posted")
    def _():
        g = create_posted(C, "L-CR", [piece_line(1, "5")])
        c = C.post(f"/purchases/{g['id']}/cancel", json={"reason": "abc"})
        return c.status_code == 422 and C.get(f"/purchases/{g['id']}").body["status"] == "posted", short(c), f"purchase {g['id']}"

    @case("LIFE-023", M, "Concurrent tagging and quantity amendment never over-tag (parallel)",
          "Piece line 4, 2 tagged; at once: tag 2 more AND amend pcs 4 -> 2", "Exactly one succeeds; final tagged <= purchased; pending >= 0",
          method="Live concurrent API")
    def _():
        g = create_posted(C, "L-CONC", [piece_line(4, "40")])
        Lc, Rc = g["items"][0]["id"], g["receipt_no"]
        tag(C, Rc, Lc, qty=2)
        d = C.get(f"/purchases/{g['id']}").body
        b = resubmit(d, reason=f"{RUN} concurrent qty"); b["items"][0]["pcs"] = 2
        k = new_key("cc")

        async def go():
            async with httpx.AsyncClient(timeout=60) as c:
                h = {"Authorization": f"Bearer {C.token}"}
                return await asyncio.gather(
                    c.post(f"{BASE}/inventory/tag", json={"receipt_no": Rc, "purchase_item_id": Lc, "quantity": 2}, headers={**h, "Idempotency-Key": k}),
                    c.put(f"{BASE}/purchases/{g['id']}/amend", json=b, headers=h))
        t, a = asyncio.run(go())
        if t.status_code == 201:
            STATE["created"].setdefault("tags", []).extend(c["tag_number"] for c in t.json()["created"])
        fin = C.get(f"/purchases/{g['id']}").body["items"][0]
        ok = sorted([t.status_code, a.status_code]) in ([200, 409], [201, 409]) and fin["tagged_qty"] <= fin["pcs"] and fin["pending_qty"] >= 0
        return ok, f"tag {t.status_code}, amend {a.status_code}; final pcs {fin['pcs']} tagged {fin['tagged_qty']} pending {fin['pending_qty']}", f"purchase {g['id']} key {k}"


# ================================================================== G. INVENTORY
def section_inventory(A, C, RD):
    M = "Inventory"
    S = STATE
    acc = S["acc"]

    @case("INV-001", M, "Piece asset fields in the inventory list", "acceptance assets (search by receipt)",
          "transaction_type 'piece', pcs_rate 250.00, purchase_rate 0, weights 0, purity null")
    def _():
        r = C.get("/inventory", params={"search": acc["receipt_no"], "page_size": 50})
        rows = r.body["items"]
        ok = r.status_code == 200 and len(rows) == 4 and all(x["transaction_type"] == "piece" and D(x["pcs_rate"]) == 250 and D(x["purchase_rate"]) == 0 and D(x["gross_wt"]) == 0 and x["purity"] is None for x in rows)
        return ok, f"{len(rows)} rows; sample {dict((k, rows[0][k]) for k in ('tag_number', 'transaction_type', 'pcs_rate', 'purchase_rate', 'gross_wt', 'purity'))}", "GET /inventory?search=<receipt>"

    @case("INV-002", M, "gm asset fields", "gm assets of the G-MIX receipt", "transaction_type 'gm', weights > 0, purity label 92.5")
    def _():
        r = C.get("/inventory", params={"search": S["gm"]["receipt_no"], "page_size": 50})
        gms = [x for x in r.body["items"] if x["transaction_type"] == "gm"]
        ok = len(gms) >= 2 and all(D(x["gross_wt"]) > 0 and x["purity"]["label"] == "92.5" for x in gms)
        return ok, f"{len(gms)} gm rows; sample {dict((k, gms[0][k]) for k in ('tag_number', 'gross_wt', 'net_wt', 'pure_wt', 'purity'))}", "GET /inventory"

    @case("INV-003", M, "Legacy inventory with empty Transaction Type (read-only check of existing rows)", "existing non-QA products",
          "Listed with transaction_type null; detail loads 200")
    def _():
        row = q1("select id from products where transaction_type is null and is_deleted=0 and name not like 'MANUAL-QA%' order by id limit 1")
        d = C.get(f"/inventory/{row[0]}")
        ok = d.status_code == 200 and d.body["transaction_type"] is None
        return ok, f"product {row[0]}: {short(d)} tt={d.body.get('transaction_type')} purchase_rate={d.body.get('purchase_rate')}", f"product {row[0]} (read only)"

    @case("INV-004", M, "Non-Tag Entry asset via API (valid)", "QA name, Silver / QA category / sub / purity 92.5 / section 8, gross 4.5",
          "201; auto tag; transaction_type null; no receipt; net 4.500; pure 4.162 (weights keep the 3-dp rule, CALC-016 open)")
    def _():
        r = C.post("/inventory", json={"name": f"{RUN} NonTag", "product_type_id": 12, "category_id": S["cat_anklets"], "subcategory_id": S["sub_anklet"],
                                       "purity_id": 3, "section_id": 8, "floor_id": 71, "gross_wt": "4.5", "pcs": 1, "pcs_rate": "0", "purchase_rate": "120"})
        if r.status_code == 201:
            STATE["created"].setdefault("nontag_products", []).append(r.body["id"]); S["nontag"] = r.body
            STATE["created"].setdefault("tags", []).append(r.body["tag_number"])
        ok = r.status_code == 201 and r.body["transaction_type"] is None and r.body["receipt_number"] == "" and D(r.body["net_wt"]) == D("4.500") and D(r.body["pure_wt"]) == D("4.162")
        return ok, f"{short(r)}; tag {r.body.get('tag_number')} tt {r.body.get('transaction_type')} net {r.body.get('net_wt')} pure {r.body.get('pure_wt')}", f"product {r.body.get('id')}"

    @case("INV-005", M, "Non-Tag Entry cannot claim a Receipt Number", "receipt_number set", "422 'Receipt Number cannot be entered on a direct entry'")
    def _():
        r = C.post("/inventory", json={"name": f"{RUN} NT-R", "receipt_number": acc["receipt_no"], "gross_wt": "1"})
        return r.status_code == 422 and "Receipt Number" in str(r.body), short(r), "http log"

    @case("INV-006", M, "Find the Asset by tag (case-insensitive)", "a piece tag in lower case", "200 with that asset; transaction_type piece")
    def _():
        t = S["acc_first"]["created"][0]["tag_number"]
        r = C.get(f"/inventory/asset/{t.lower()}")
        return r.status_code == 200 and r.body["tag_number"] == t, f"{short(r)}; {r.body.get('tag_number')}", f"tag {t}"

    @case("INV-007", M, "Piece asset detail links to purchase row and receipt", "acceptance asset",
          "purchase_id, purchase_line_no 1, receipt_number, purchase_date, dealer from the purchase")
    def _():
        pid = S["acc_first"]["created"][0]["id"]
        d = C.get(f"/inventory/{pid}").body
        ok = d["purchase_id"] == acc["id"] and d["purchase_line_no"] == 1 and d["receipt_number"] == acc["receipt_no"] and d["purchase_date"] == acc["transaction_date"]
        return ok, f"purchase {d['purchase_id']} line {d['purchase_line_no']} receipt {d['receipt_number']} date {d['purchase_date']} dealer {d['dealer']}", f"product {pid}"

    @case("INV-008", M, "Void validation: reason required; second void refused", "an acceptance asset is NOT voided; use a G-MIX piece",
          "reason '' -> 422; reason 'abc' -> 422; valid -> 204; second void -> 409")
    def _():
        g = create_posted(C, "V-VOID", [piece_line(1, "5")])
        r, k, _ = tag(C, g["receipt_no"], g["items"][0]["id"], qty=1)
        pid = r.body["created"][0]["id"]
        a = C.delete(f"/inventory/{pid}")
        b = C.delete(f"/inventory/{pid}", params={"reason": "abc"})
        c = C.delete(f"/inventory/{pid}", params={"reason": f"{RUN} void"})
        d = C.delete(f"/inventory/{pid}", params={"reason": f"{RUN} void again"})
        ok = [a.status_code, b.status_code, c.status_code, d.status_code] == [422, 422, 204, 409]
        return ok, f"statuses {[a.status_code, b.status_code, c.status_code, d.status_code]}", f"product {pid}"

    @case("INV-009", M, "Invalid asset access", "ids 999999999, 'abc'; tag 'NO-SUCH-TAG'", "404, 422, 404")
    def _():
        a = C.get("/inventory/999999999"); b = C.get("/inventory/abc"); c = C.get("/inventory/asset/NO-SUCH-TAG")
        return [a.status_code, b.status_code, c.status_code] == [404, 422, 404], f"{a.status_code}, {b.status_code}, {c.status_code}", "http log"

    @case("INV-010", M, "Tagged inventory is read-only (Admin, who holds inventory:update)", "an acceptance asset", "PUT 409, PATCH 409, POST image 409")
    def _():
        pid = S["acc_first"]["created"][0]["id"]
        a = A.put(f"/inventory/{pid}", json={}); b = A.req("PATCH", f"/inventory/{pid}", json={}); c = A.post(f"/inventory/{pid}/image")
        return [a.status_code, b.status_code, c.status_code] == [409, 409, 409], f"{a.status_code}, {b.status_code}, {c.status_code}", f"product {pid}"

    @case("INV-011", M, "Search, filters and status filter", "QA run data",
          "f_tag_number exact tag -> 1 row; search by run name prefix finds the Non-Tag item; status=reversed lists reversed QA pieces; default list excludes reversed/voided")
    def _():
        t = S["acc_first"]["created"][0]["tag_number"]
        a = C.get("/inventory", params={"f_tag_number": t}).body
        b = C.get("/inventory", params={"search": f"{RUN} NonTag"}).body
        c = C.get("/inventory", params={"status": "reversed", "search": S["edge"]["receipt_no"], "page_size": 50}).body
        dflt = C.get("/inventory", params={"search": S["edge"]["receipt_no"], "page_size": 50}).body
        ok = a["total"] == 1 and b["total"] == 1 and c["total"] == 6 and dflt["total"] == 0
        return ok, f"by tag {a['total']}; by name {b['total']}; reversed {c['total']}; default(in_stock) {dflt['total']}", "GET /inventory"

    try:
        r = C.get("/inventory", params={"status": "voided", "search": RUN, "page_size": 50}).body
        record("INV-012", M, "Voided pieces in the inventory list (status=voided)", "QA voided pieces exist",
               "Not defined: docs state voided pieces are reachable via Find the Asset and GET /inventory/{id}",
               f"status=voided returns {r['total']} rows (the list always excludes soft-deleted rows)", "BLOCKED",
               "GET /inventory?status=voided", "BLOCKED — BUSINESS RULE CLARIFICATION REQUIRED: should the list offer voided pieces?")
    except Exception as e:  # noqa: BLE001
        record("INV-012", M, "Voided pieces in list", "-", "-", f"Harness exception {e}", "BLOCKED", traceback.format_exc()[-800:])

    @case("INV-013", M, "List summary totals match the rows", "search by acceptance receipt", "summary.count 4, total_pcs 4, total_amount 1000.00")
    def _():
        r = C.get("/inventory", params={"search": acc["receipt_no"]}).body
        s = r["summary"]
        return s["count"] == 4 and s["total_pcs"] == 4 and D(s["total_amount"]) == 1000, f"summary {s}", "GET /inventory"

    @case("INV-014", M, "No duplicate Tag Numbers across all inventory (DB)", "whole products table", "0 duplicate tag_number groups")
    def _():
        n = q1("select count(*) from (select lower(tag_number) t from products group by t having count(*)>1)")[0]
        return n == 0, f"{n} duplicate groups", "DB"


# ================================================================== I. SECURITY
def section_security(A, C, RD, NI, NM):
    M = "Security"
    S = STATE
    R, L = S["idem"]["receipt_no"], S["idem"]["items"][0]["id"]

    @case("SEC-001", M, "Unauthenticated access", "no token", "401 on receipt, tag, tag-requests, inventory list, purchases")
    def _():
        X = Api(None, "anon")
        cs = [X.get(f"/inventory/receipt/{R}").status_code, X.post("/inventory/tag", json={}, key=new_key("anon")).status_code,
              X.get(f"/inventory/tag-requests/{new_key('x')}").status_code, X.get("/inventory").status_code, X.get("/purchases").status_code]
        return cs == [401] * 5, f"{cs}", "http log"

    @case("SEC-002", M, "Tampered / garbage bearer token", "token with altered signature", "401")
    def _():
        t = C.token[:-4] + ("AAAA" if not C.token.endswith("AAAA") else "BBBB")
        X = Api(t, "tampered")
        cs = [X.get("/inventory").status_code, Api("garbage", "garbage").get("/inventory").status_code]
        return cs == [401, 401], f"{cs}", "http log"

    @case("SEC-003", M, "Admin (superuser) can perform every tagging operation", "dev_admin", "receipt 200, tag 201, status 200")
    def _():
        a = A.get(f"/inventory/receipt/{R}")
        r, k, _ = tag(A, R, L, qty=1)
        s = A.get(f"/inventory/tag-requests/{k}")
        return [a.status_code, r.status_code, s.status_code] == [200, 201, 200], f"{a.status_code}, {r.status_code}, {s.status_code}", f"key {k}"

    @case("SEC-004", M, "User with inventory:read only", "reader", "receipt 200; tag 403; status lookup (own, none) 404; void 403; create purchase 403; Non-Tag create 403")
    def _():
        pid = S["acc_first"]["created"][0]["id"]
        cs = [RD.get(f"/inventory/receipt/{R}").status_code, RD.post("/inventory/tag", json={"receipt_no": R, "purchase_item_id": L, "quantity": 1}, key=new_key("rd")).status_code,
              RD.get(f"/inventory/tag-requests/{new_key('rd')}").status_code, RD.delete(f"/inventory/{pid}", params={"reason": "reader void"}).status_code,
              RD.post("/purchases", json=header("SEC4", [piece_line(1, "1")])).status_code, RD.post("/inventory", json={"name": f"{RUN} x", "gross_wt": "1"}).status_code]
        return cs == [200, 403, 404, 403, 403, 403], f"{cs}", "http log"

    @case("SEC-005", M, "User without inventory permissions", "noinv (purchase:read only)", "receipt 403; inventory list 403; tag 403; status 403; asset 403")
    def _():
        t = S["acc_first"]["created"][0]["tag_number"]
        cs = [NI.get(f"/inventory/receipt/{R}").status_code, NI.get("/inventory").status_code,
              NI.post("/inventory/tag", json={"receipt_no": R, "purchase_item_id": L, "quantity": 1}, key=new_key("ni")).status_code,
              NI.get(f"/inventory/tag-requests/{new_key('ni')}").status_code, NI.get(f"/inventory/asset/{t}").status_code]
        return cs == [403] * 5, f"{cs}", "http log"

    @case("SEC-006", M, "User without product_meta:read can still tag via API (classification is server-derived)", "nometa (inventory:create, no product_meta:read)",
          "receipt 200; tag 201; category list 403")
    def _():
        a = NM.get(f"/inventory/receipt/{R}")
        r, k, _ = tag(NM, R, L, qty=1)
        c = NM.get("/product-categories")
        return [a.status_code, r.status_code, c.status_code] == [200, 201, 403], f"{a.status_code}, {r.status_code}, {c.status_code}", f"key {k}"

    @case("SEC-007", M, "Tampered request keys in the status path", "'../../etc/passwd', \"x' OR '1'='1\", 300 chars", "422 / 404, never 200 or 500")
    def _():
        outs = []
        for k in ("..%2F..%2Fetc%2Fpasswd", "x'%20OR%20'1'='1", "a" * 300):
            r = C.get(f"/inventory/tag-requests/{k}")
            outs.append(r.status_code)
        return all(s in (404, 422) for s in outs), f"{outs}", "http log"

    @case("SEC-008", M, "Non-admin cannot manage users", "creator (no user:manage)", "GET/POST /rbac/users 403")
    def _():
        cs = [C.get("/rbac/users").status_code, C.post("/rbac/users", json={"username": "qa_x_escalate", "password": secrets.token_urlsafe(12), "role_id": 1}).status_code]
        return cs == [403, 403], f"{cs}", "http log"

    @case("SEC-009", M, "Deactivated user: token refused on next request and login refused", "QA 'inactive' user logs in, admin deactivates",
          "after deactivation: request 401; login 401/403")
    def _():
        u = S["users"]["inactive"]
        tok = login(u["username"], u["_pw"])
        before = Api(tok, "inactive").get("/inventory").status_code
        A.put(f"/rbac/users/{u['id']}", json={"is_active": False})
        after = Api(tok, "inactive").get("/inventory").status_code
        lg = httpx.post(BASE + "/auth/login", data={"username": u["username"], "password": u["_pw"]}).status_code
        return before == 200 and after == 401 and lg in (401, 403), f"before {before}; after {after}; login {lg}", f"user {u['id']}"

    @case("SEC-010", M, "Unauthorised receipt and asset access by a non-inventory user is not disclosed", "noinv",
          "403 without purchase or tag details in the body")
    def _():
        r = NI.get(f"/inventory/receipt/{R}")
        return r.status_code == 403 and R not in json.dumps(r.body), short(r), "http log"


# ================================================================== J. RATES (read-only live)
def section_rates(A):
    M = "Silver rates"

    @case("RATE-001", M, "Lower purities derive from the 99.9 base (preview, nothing saved)", "base 250",
          "99.9 = 250.00 (not x0.999); 92.5 = 231.25; 80 = 200.00; 65 = 162.50; daily_rates row count unchanged")
    def _():
        before = q1("select count(*) from daily_rates")[0]
        r = A.post("/metal-rates/daily/preview", json={"base_rate": "250"})
        m = {(x["rate_group_id"], float(x["purity_value"])): D(x["rate_per_gram"]) for x in r.body}
        ok = m[(12, 99.9)] == D("250.00") and m[(12, 92.5)] == D("231.25") and m[(12, 80.0)] == D("200.00") and m[(12, 65.0)] == D("162.50") and q1("select count(*) from daily_rates")[0] == before
        return ok, f"{short(r)}; silver {[(k[1], str(v)) for k, v in m.items() if k[0] == 12]}", "POST /metal-rates/daily/preview"

    @case("RATE-002", M, "Calculated rates round half-up to 2 dp", "base 250.10", "65% -> 162.565 -> 162.57; 92.5% -> 231.3425 -> 231.34")
    def _():
        r = A.post("/metal-rates/daily/preview", json={"base_rate": "250.10"})
        m = {(x["rate_group_id"], float(x["purity_value"])): D(x["rate_per_gram"]) for x in r.body}
        ok = m[(12, 65.0)] == D("162.57") and m[(12, 92.5)] == D("231.34")
        return ok, f"65 -> {m[(12, 65.0)]}; 92.5 -> {m[(12, 92.5)]}", "preview"

    @case("RATE-003", M, "Invalid base rates rejected", "0, -1, 'abc', missing", "422 each")
    def _():
        cs = [A.post("/metal-rates/daily/preview", json=b).status_code for b in ({"base_rate": "0"}, {"base_rate": "-1"}, {"base_rate": "abc"}, {})]
        return cs == [422] * 4, f"{cs}", "preview"

    @case("RATE-004", M, "Only rate managers may preview/set rates", "reader (no metal_rate:manage)", "preview 403; PUT 403")
    def _():
        RD = Api(login(STATE["users"]["reader"]["username"], STATE["users"]["reader"]["_pw"]), "reader")
        cs = [RD.post("/metal-rates/daily/preview", json={"base_rate": "250"}).status_code,
              RD.put("/metal-rates/daily", json={"rate_date": TODAY.isoformat(), "base_rate": "250"}).status_code]
        return cs == [403, 403], f"{cs}", "http log"


# ================================================================== main
def main():
    sections = sys.argv[2].split(",") if len(sys.argv) > 2 else None
    A = setup()
    S = STATE
    C = Api(login(S["users"]["creator"]["username"], S["users"]["creator"]["_pw"]), "creator")
    C2 = Api(login(S["users"]["creator2"]["username"], S["users"]["creator2"]["_pw"]), "creator2")
    RD = Api(login(S["users"]["reader"]["username"], S["users"]["reader"]["_pw"]), "reader")
    NI = Api(login(S["users"]["noinv"]["username"], S["users"]["noinv"]["_pw"]), "noinv")
    NM = Api(login(S["users"]["nometa"]["username"], S["users"]["nometa"]["_pw"]), "nometa")
    NA = Api(login(S["users"]["noamend"]["username"], S["users"]["noamend"]["_pw"]), "noamend")
    t0 = time.time()
    section_purchases(A)
    section_calc(A)
    section_piece_tagging(A, C, C2)
    section_gm_tagging(A, C)
    section_idempotency(A, C, C2, RD)
    section_lifecycle(A, C, NA)
    section_inventory(A, C, RD)
    section_security(A, C, RD, NI, NM)
    section_rates(A)
    elapsed = time.time() - t0
    clean_state = json.loads(json.dumps(STATE, default=str))
    for u in clean_state.get("users", {}).values():
        u.pop("_pw", None)
    json.dump({"run": RUN, "elapsed_s": round(elapsed, 1), "finished": dt.datetime.now().isoformat(),
               "results": RESULTS, "state": clean_state}, open(RESULTS_FILE, "w", encoding="utf-8"), indent=1, default=str)
    from collections import Counter
    print(Counter(r["status"] for r in RESULTS), f"{elapsed:.1f}s")


if __name__ == "__main__":
    main()
