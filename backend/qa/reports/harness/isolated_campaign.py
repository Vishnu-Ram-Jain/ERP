"""Silvix ERP QA campaign — ISOLATED harness (test-only).

Runs the FastAPI app in-process (httpx ASGITransport, no server) against a throw-away
COPY of the development database, so destructive / tampering / restart scenarios never
touch backend/silvix.db or the running backend.

    python isolated_campaign.py prepare <copy.db>          # copy dev DB with the sqlite backup API
    python isolated_campaign.py phase1  <copy.db> <out.json>   # process 1: tag + other checks
    python isolated_campaign.py phase2  <copy.db> <out.json>   # process 2 (fresh interpreter = restarted server)

The admin credentials of the copied database come from the environment
(SILVIX_QA_ADMIN_USERNAME / SILVIX_QA_ADMIN_PASSWORD or SILVIX_QA_ADMIN_PASSWORD_FILE;
see qa_secrets.py and README.md). Output files are redacted.
"""
import asyncio
import json
import os
import secrets
import sqlite3
import sys
import tempfile

MODE, COPY = sys.argv[1], os.path.abspath(sys.argv[2])
HERE = os.path.dirname(os.path.abspath(__file__))
BACKEND = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
REAL = os.path.realpath(os.path.join(BACKEND, "silvix.db"))
assert os.path.realpath(COPY) != REAL, "refusing to run against the development database"

if MODE == "prepare":
    src = sqlite3.connect(f"file:{REAL}?mode=ro", uri=True)
    dst = sqlite3.connect(COPY)
    src.backup(dst)
    dst.close(); src.close()
    print("copied to", COPY)
    sys.exit(0)

OUT = sys.argv[3]
os.environ["DATABASE_URL"] = f"sqlite+aiosqlite:///{COPY}"
os.environ["STORAGE_DIR"] = tempfile.mkdtemp(prefix="silvix_qa_iso_")
sys.path.insert(0, BACKEND)
os.chdir(BACKEND)

from httpx import ASGITransport, AsyncClient  # noqa: E402

from app.core.config import settings  # noqa: E402
from app.main import app  # noqa: E402

assert os.path.realpath(settings.database_url.split("///", 1)[1]) == os.path.realpath(COPY)

sys.path.insert(1, HERE)
from qa_secrets import admin_credentials, redact  # noqa: E402

ADMIN, PW = admin_credentials()
RUN = "MANUAL-QA-AUTO-20261130-ISO"


async def main():
    results = {}
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://iso") as c:
        tok = (await c.post("/api/auth/login", data={"username": ADMIN, "password": PW})).json()["access_token"]
        h = {"Authorization": f"Bearer {tok}"}
        state_file = COPY + ".state.json"
        if MODE == "phase1":
            today = __import__("datetime").date.today().isoformat()
            cat = (await c.post("/api/product-categories", json={"name": f"Bangles {RUN}", "product_type_id": 12}, headers=h)).json()["id"]
            body = {"invoice_no": f"{RUN}-RST", "dealer_id": 1, "product_type_id": 12, "transaction_date": today, "credit_date": today,
                    "items": [{"transaction_type": "piece", "category_id": cat, "section_id": 3, "pcs": 6, "piece_rate": "99", "piece_rate_units": "flat"}]}
            p = (await c.post("/api/purchases", json=body, headers=h)).json()
            p = (await c.post(f"/api/purchases/{p['id']}/post", headers=h)).json()
            line = p["items"][0]["id"]
            key = "qa-iso-restart-" + secrets.token_hex(6)
            tb = {"receipt_no": p["receipt_no"], "purchase_item_id": line, "quantity": 2}
            r = await c.post("/api/inventory/tag", json=tb, headers={**h, "Idempotency-Key": key})
            json.dump({"key": key, "body": tb, "line": line, "first": r.json(), "status": r.status_code, "pid": os.getpid()}, open(state_file, "w"))
            results["phase1_tag"] = {"status": r.status_code, "tags": [x["tag_number"] for x in r.json()["created"]], "pid": os.getpid()}

            # ---- IDEM-014: undetermined resolution (record without a stored result), tampered COPY only
            ukey = "qa-iso-undet-" + secrets.token_hex(6)
            uid = (await c.get("/api/auth/me", headers=h)).json()["id"]
            con = sqlite3.connect(COPY)
            con.execute("insert into inventory_tag_requests (idempotency_key, actor_user_id, purchase_item_id, receipt_no, request_hash, response, created_at, updated_at) "
                        "values (?,?,?,?,?,NULL,datetime('now'),datetime('now'))", (ukey, uid, line, p["receipt_no"], "0" * 64))
            con.commit(); con.close()
            r = await c.post("/api/inventory/tag", json={**tb, "quantity": 1}, headers={**h, "Idempotency-Key": ukey})
            results["undetermined"] = {"status": r.status_code, "body": r.json()}

            # ---- Non-Tag Entry server-side validation (H)
            good = {"name": f"{RUN} NT", "product_type_id": 12, "category_id": 5, "subcategory_id": None, "purity_id": 3,
                    "section_id": 8, "gross_wt": "4.000", "pcs": 1}
            variants = {
                "missing_product_type": {**good, "product_type_id": None},
                "missing_category": {**good, "category_id": None},
                "missing_subcategory": {**good, "subcategory_id": None},
                "missing_purity": {**good, "purity_id": None},
                "missing_section": {**good, "section_id": None},
                "gross_zero": {**good, "gross_wt": "0"},
                "gross_negative": {**good, "gross_wt": "-2"},
                "less_more_than_gross": {**good, "less_wt": "5"},
                "empty_body": {},
                "dealer_and_label_absent": {**good, "subcategory_id": 3, "category_id": 7},
                "invalid_purity_id": {**good, "purity_id": 999999},
            }
            nt = {}
            for name, b in variants.items():
                r = await c.post("/api/inventory", json=b, headers=h)
                j = r.json()
                nt[name] = {"status": r.status_code, "net_wt": j.get("net_wt"), "gross_wt": j.get("gross_wt"), "msg": j.get("message") or j.get("detail")}
            results["non_tag_validation"] = nt
        else:  # phase2: a fresh interpreter = the server process restarted
            st = json.load(open(state_file))
            r = await c.post("/api/inventory/tag", json=st["body"], headers={**h, "Idempotency-Key": st["key"]})
            con = sqlite3.connect(f"file:{COPY}?mode=ro", uri=True)
            n = con.execute("select count(*) from products where purchase_item_id=? and is_deleted=0", (st["line"],)).fetchone()[0]
            recs = con.execute("select count(*) from inventory_tag_requests where idempotency_key=?", (st["key"],)).fetchone()[0]
            results["phase2_replay"] = {"status": r.status_code, "replayed": r.headers.get("Idempotent-Replayed"),
                                        "same_body": r.json() == st["first"], "assets_on_line": n, "records": recs,
                                        "pid_phase1": st["pid"], "pid_phase2": os.getpid()}
    json.dump(redact(results), open(OUT, "w"), indent=1, default=str)
    print(json.dumps(results, indent=1, default=str)[:4000])


asyncio.run(main())
