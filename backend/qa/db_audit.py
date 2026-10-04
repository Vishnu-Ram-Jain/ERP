"""READ-ONLY database integrity audit for Silvix.

Opens the SQLite file in read-only mode (``mode=ro``) — it cannot modify data.

    python -m qa.db_audit [path/to/silvix.db]

Each check prints PASS / FAIL / WARN with a count and up to 5 sample rows.
FAIL = violates a schema/business invariant. WARN = suspicious or legacy data
that the current rules would reject but which pre-dates them.
"""
import sqlite3
import sys
from decimal import Decimal

DB = sys.argv[1] if len(sys.argv) > 1 else "silvix.db"
TOL = Decimal("0.050")  # tagging weight tolerance (tagging._WT_TOLERANCE)
results: list[tuple[str, str, int]] = []


def conn():
    c = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    c.row_factory = sqlite3.Row
    return c


def check(name: str, sql: str, level: str = "FAIL", params=()):
    rows = c.execute(sql, params).fetchall()
    status = "PASS" if not rows else level
    results.append((name, status, len(rows)))
    print(f"[{status:4}] {name}: {len(rows)}")
    for r in rows[:5]:
        print("        ", dict(r))
    return rows


def D(v) -> Decimal:
    return Decimal(str(v or 0))


c = conn()
print(f"== Silvix DB integrity audit :: {DB}\n")

print("-- Engine-level")
fk = c.execute("pragma foreign_key_check").fetchall()
results.append(("SQLite foreign_key_check", "PASS" if not fk else "FAIL", len(fk)))
print(f"[{'PASS' if not fk else 'FAIL':4}] SQLite foreign_key_check: {len(fk)}")
ic = c.execute("pragma integrity_check").fetchone()[0]
results.append(("SQLite integrity_check", "PASS" if ic == "ok" else "FAIL", 0 if ic == "ok" else 1))
print(f"[{'PASS' if ic == 'ok' else 'FAIL':4}] SQLite integrity_check: {ic}")
print("   alembic:", c.execute("select version_num from alembic_version").fetchone()[0])

print("\n-- Uniqueness")
check("Duplicate Tag Numbers (case-insensitive, incl. voided)",
      "select lower(tag_number) t, count(*) n from products group by lower(tag_number) having n>1")
check("Duplicate Receipt Numbers (case-insensitive)",
      "select lower(receipt_no) r, count(*) n from purchases where receipt_no is not null group by r having n>1")
check("Tag Numbers still in '__pending__' placeholder state",
      "select id, tag_number from products where tag_number like '__pending__%'")
check("Live dealers sharing a short code (case-insensitive)",
      "select lower(short_code) s, count(*) n from dealers where is_deleted=0 group by s having n>1")
check("Live customers sharing a code",
      "select code, count(*) n from customers where is_deleted=0 group by code having n>1")
check("Live employees sharing a code",
      "select code, count(*) n from employees where is_deleted=0 group by code having n>1")

print("\n-- Purchase -> Purchase Item -> Inventory relationships")
check("Purchase Items without an existing Purchase",
      "select i.id, i.purchase_id from purchase_items i left join purchases p on p.id=i.purchase_id where p.id is null")
check("Active Purchase Items under a deleted Purchase",
      "select i.id, p.id pid from purchase_items i join purchases p on p.id=i.purchase_id "
      "where i.is_deleted=0 and p.is_deleted=1")
check("Inventory pointing to a missing purchase_item_id",
      "select pr.id, pr.tag_number, pr.purchase_item_id from products pr left join purchase_items i "
      "on i.id=pr.purchase_item_id where pr.purchase_item_id is not null and i.id is null")
check("Live inventory pointing to a deleted Purchase Item / Purchase",
      "select pr.id, pr.tag_number, i.is_deleted item_del, p.is_deleted pur_del from products pr "
      "join purchase_items i on i.id=pr.purchase_item_id join purchases p on p.id=i.purchase_id "
      "where pr.is_deleted=0 and (i.is_deleted=1 or p.is_deleted=1)")
check("Inventory Receipt Number != its purchase's Receipt Number",
      "select pr.id, pr.tag_number, pr.receipt_number, p.receipt_no from products pr "
      "join purchase_items i on i.id=pr.purchase_item_id join purchases p on p.id=i.purchase_id "
      "where pr.receipt_number != coalesce(p.receipt_no,'')")
check("Inventory claiming a Receipt Number without a purchase link (false association)",
      "select id, tag_number, receipt_number from products where purchase_item_id is null and receipt_number != ''")
check("Inventory tagged from a purchase that is not posted/cancelled",
      "select pr.id, pr.tag_number, p.status from products pr join purchase_items i on i.id=pr.purchase_item_id "
      "join purchases p on p.id=i.purchase_id where p.status not in ('posted','cancelled')")

print("\n-- Quantities & weights per purchase line (live inventory only)")
lines = c.execute(
    "select i.id, i.purchase_id, i.line_no, i.pcs, i.gross_wt, p.receipt_no, p.status, "
    "(select count(*) from products pr where pr.purchase_item_id=i.id and pr.is_deleted=0) tq, "
    "(select coalesce(sum(gross_wt),0) from products pr where pr.purchase_item_id=i.id and pr.is_deleted=0) tg "
    "from purchase_items i join purchases p on p.id=i.purchase_id where i.is_deleted=0 and p.is_deleted=0"
).fetchall()
over_q = [dict(r) for r in lines if r["tq"] > r["pcs"]]
over_g = [dict(r) for r in lines if r["tq"] and D(r["tg"]) > D(r["gross_wt"]) + TOL]
for name, rows, lvl in (("Tagged Qty > Purchased Qty (negative pending qty)", over_q, "FAIL"),
                        ("Tagged G.Wt > Purchased G.Wt + tolerance (negative pending wt)", over_g, "WARN")):
    st = "PASS" if not rows else lvl
    results.append((name, st, len(rows)))
    print(f"[{st:4}] {name}: {len(rows)}")
    for r in rows[:5]:
        print("        ", r)

print("\n-- Status combinations")
check("Draft with a Receipt No / Posted or Cancelled without one",
      "select id, status, receipt_no from purchases where is_deleted=0 and "
      "((status='draft' and receipt_no is not null) or (status in ('posted','cancelled') and receipt_no is null))")
check("Unknown purchase status", "select id, status from purchases where status not in ('draft','posted','cancelled')")
check("Posted/Cancelled without posted_at", "select id, status from purchases where status!='draft' and posted_at is null")
check("Cancelled without cancelled_at / reason",
      "select id from purchases where status='cancelled' and (cancelled_at is null or cancel_reason='')")
check("Non-cancelled purchase carrying cancellation data",
      "select id, status from purchases where status!='cancelled' and cancelled_at is not null")
check("Cancelled purchase with pieces still in stock",
      "select pr.id, pr.tag_number from products pr join purchase_items i on i.id=pr.purchase_item_id "
      "join purchases p on p.id=i.purchase_id where p.status='cancelled' and pr.is_deleted=0 and pr.status='in_stock'")
check("'reversed' piece whose purchase is not cancelled",
      "select pr.id, pr.tag_number, p.status from products pr join purchase_items i on i.id=pr.purchase_item_id "
      "join purchases p on p.id=i.purchase_id where pr.status='reversed' and p.status!='cancelled'")
check("Unknown inventory status",
      "select id, status from products where status not in ('in_stock','reversed','voided','sold')")
check("Voided piece that is still live stock (status voided but not soft-deleted)",
      "select id, tag_number from products where status='voided' and is_deleted=0")
check("Removed piece with no void record (deleted but status not 'voided')",
      "select id, tag_number, status from products where is_deleted=1 and status!='voided' "
      "and tag_number not like '\_\_pending\_\_%' escape '\'")
check("Voided piece missing who/when",
      "select id, tag_number from products where status='voided' and (voided_at is null or voided_by is null)")
check("Voided piece without a reason",
      "select id, tag_number from products where status='voided' and trim(coalesce(void_reason,''))=''", level="WARN")
check("Voided Tag Number reused by another piece (case-insensitive)",
      "select v.tag_number, o.id as other_id from products v join products o on lower(o.tag_number)=lower(v.tag_number) "
      "and o.id!=v.id where v.status='voided'")
check("Piece floor differs from its section's floor",
      "select pr.id, pr.tag_number, pr.floor_id, s.floor_id as section_floor from products pr "
      "join product_sections s on s.id=pr.section_id where pr.is_deleted=0 "
      "and coalesce(pr.floor_id,-1)!=coalesce(s.floor_id,-1)", level="WARN")
check("Deleted (voided) purchase that was posted", "select id, receipt_no, status from purchases where is_deleted=1 and status!='draft'")

print("\n-- Classification consistency (tagged piece vs its purchase line)")
check("Category differs from purchase line",
      "select pr.id, pr.tag_number, pr.category_id, i.category_id from products pr join purchase_items i "
      "on i.id=pr.purchase_item_id where coalesce(pr.category_id,-1)!=coalesce(i.category_id,-1)")
check("Subcategory differs from purchase line",
      "select pr.id, pr.tag_number from products pr join purchase_items i on i.id=pr.purchase_item_id "
      "where coalesce(pr.subcategory_id,-1)!=coalesce(i.subcategory_id,-1)")
check("Product Type differs from purchase",
      "select pr.id, pr.tag_number from products pr join purchase_items i on i.id=pr.purchase_item_id "
      "join purchases p on p.id=i.purchase_id where coalesce(pr.product_type_id,-1)!=coalesce(p.product_type_id,-1)")
# Amendments carry Dealer/Invoice to LIVE pieces only; a voided piece keeps its as-of-void
# copy (Find the Asset shows the current value from the purchase line).
check("Dealer differs from purchase (live pieces)",
      "select pr.id, pr.tag_number from products pr join purchase_items i on i.id=pr.purchase_item_id "
      "join purchases p on p.id=i.purchase_id where pr.status!='voided' "
      "and coalesce(pr.dealer_id,-1)!=coalesce(p.dealer_id,-1)")
check("Voided piece keeps an as-of-void dealer copy (informational)",
      "select pr.id, pr.tag_number from products pr join purchase_items i on i.id=pr.purchase_item_id "
      "join purchases p on p.id=i.purchase_id where pr.status='voided' "
      "and coalesce(pr.dealer_id,-1)!=coalesce(p.dealer_id,-1)", level="WARN")
check("Tagged piece purity (master) != purchase line purity",
      "select pr.id, pr.tag_number, pu.value, i.purity from products pr join purchase_items i on i.id=pr.purchase_item_id "
      "join purities pu on pu.id=pr.purity_id where abs(pu.value - i.purity) > 0.0005")
check("Tagged piece with no purity although its line has one",
      "select pr.id, pr.tag_number, i.purity from products pr join purchase_items i on i.id=pr.purchase_item_id "
      "where pr.purity_id is null and i.purity > 0", level="WARN")
check("Purchase line subcategory not under its category",
      "select i.id, i.category_id, s.category_id sub_cat from purchase_items i join product_subcategories s "
      "on s.id=i.subcategory_id where s.category_id is not null and s.category_id!=i.category_id", level="WARN")
check("Posted purchase line with HSN of another product type (drafts are validated at posting)",
      "select i.id, p.product_type_id, h.product_type_id hsn_type from purchase_items i join purchases p on p.id=i.purchase_id "
      "join hsn_codes h on h.id=i.hsn_id where p.status!='draft' and i.is_deleted=0 "
      "and h.product_type_id is not null and h.product_type_id!=p.product_type_id")
check("Posted line violating current posting rules (pcs/gross/purity/category)",
      "select i.id, p.receipt_no, i.line_no, i.pcs, i.gross_wt, i.purity, i.category_id from purchase_items i "
      "join purchases p on p.id=i.purchase_id where p.status='posted' and p.is_deleted=0 and i.is_deleted=0 "
      "and (i.pcs<=0 or i.gross_wt<=0 or i.purity<=0 or i.category_id is null)", level="WARN")

print("\n-- Stored arithmetic")
bad_calc = []
for r in c.execute("select id, tag_number, gross_wt, less_wt, net_wt, pure_wt, hm_charge, hm_tax_pct, hm_with_tax, "
                   "(select value from purities where id=purity_id) pv from products where is_deleted=0"):
    net = D(r["gross_wt"]) - D(r["less_wt"])
    pure = (net * D(r["pv"]) / 100).quantize(Decimal("0.001")) if r["pv"] else Decimal(0)
    hm = (D(r["hm_charge"]) * (1 + D(r["hm_tax_pct"]) / 100)).quantize(Decimal("0.01"))
    if abs(net - D(r["net_wt"])) > Decimal("0.0005") or abs(pure - D(r["pure_wt"])) > Decimal("0.0015") \
            or abs(hm - D(r["hm_with_tax"])) > Decimal("0.005"):
        bad_calc.append({"id": r["id"], "tag": r["tag_number"], "net": str(r["net_wt"]), "exp_net": str(net),
                         "pure": str(r["pure_wt"]), "exp_pure": str(pure), "hm": str(r["hm_with_tax"]), "exp_hm": str(hm)})
st = "PASS" if not bad_calc else "FAIL"
results.append(("Inventory N.Wt / Pure.Wt / HM-with-tax arithmetic", st, len(bad_calc)))
print(f"[{st:4}] Inventory N.Wt / Pure.Wt / HM-with-tax arithmetic: {len(bad_calc)}")
for r in bad_calc[:5]:
    print("        ", r)

bad_tot = []
for p in c.execute("select id, receipt_no, total_pcs, gross_wt, net_wt, pure_wt, mc_amt from purchases where is_deleted=0"):
    s = c.execute("select coalesce(sum(pcs),0), coalesce(sum(gross_wt),0), coalesce(sum(net_wt),0), "
                  "coalesce(sum(pure_wt),0), coalesce(sum(mc_amt),0) from purchase_items where purchase_id=? and is_deleted=0",
                  (p["id"],)).fetchone()
    if int(s[0]) != p["total_pcs"] or any(abs(D(a) - D(b)) > Decimal("0.0015") for a, b in
                                          zip(s[1:], (p["gross_wt"], p["net_wt"], p["pure_wt"], p["mc_amt"]))):
        bad_tot.append({"id": p["id"], "receipt": p["receipt_no"], "hdr_pcs": p["total_pcs"], "sum_pcs": s[0],
                        "hdr_g": p["gross_wt"], "sum_g": s[1]})
st = "PASS" if not bad_tot else "FAIL"
results.append(("Purchase header totals == sum of active lines", st, len(bad_tot)))
print(f"[{st:4}] Purchase header totals == sum of active lines: {len(bad_tot)}")
for r in bad_tot[:5]:
    print("        ", r)

print("\n-- Audit / history")
check("Change-log rows pointing to a missing purchase / line",
      "select l.id from purchase_change_logs l left join purchases p on p.id=l.purchase_id "
      "left join purchase_items i on i.id=l.purchase_item_id where p.id is null or (l.purchase_item_id is not null and i.id is null)")
check("Amendment log rows without a reason",
      "select id, purchase_id, field from purchase_change_logs where change_type in "
      "('update','add_line','remove_line','cancel','reverse','image') and trim(reason)=''")
check("Posted purchases with no 'post' history entry (pre-lifecycle legacy)",
      "select p.id, p.receipt_no from purchases p where p.status!='draft' and not exists "
      "(select 1 from purchase_change_logs l where l.purchase_id=p.id and l.change_type='post')", level="WARN")
check("Voided pieces without a 'void' audit entry",
      "select pr.id, pr.tag_number from products pr where pr.is_deleted=1 and not exists (select 1 from audit_logs a "
      "where a.entity_type='product' and a.entity_id=pr.id and a.action in ('void','delete'))")
check("Active logins whose employee is inactive/deleted (blocked at sign-in)",
      "select u.id, u.username from users u join employees e on e.id=u.employee_id "
      "where u.is_active=1 and u.is_deleted=0 and (e.is_active=0 or e.is_deleted=1)", level="WARN")
check("No active Admin login",
      "select 1 where not exists (select 1 from users u join roles r on r.id=u.role_id "
      "where r.is_superuser=1 and u.is_active=1 and u.is_deleted=0)")
check("Audit actors that are not users",
      "select distinct a.actor_user_id from audit_logs a left join users u on u.id=a.actor_user_id "
      "where a.actor_user_id is not null and u.id is null")

print("\n-- Soft-deleted masters still referenced by live records")
for label, col, table in (("category", "category_id", "product_categories"), ("subcategory", "subcategory_id", "product_subcategories"),
                          ("section", "section_id", "product_sections"), ("purity", "purity_id", "purities"),
                          ("dealer", "dealer_id", "dealers"), ("product type", "product_type_id", "product_types")):
    check(f"Live inventory referencing a deleted {label}",
          f"select pr.id, pr.tag_number from products pr join {table} m on m.id=pr.{col} "
          f"where pr.is_deleted=0 and m.is_deleted=1", level="WARN")

fails = sum(1 for _, s, _ in results if s == "FAIL")
warns = sum(1 for _, s, _ in results if s == "WARN")
print(f"\n== {len(results)} checks :: {len(results) - fails - warns} PASS, {fails} FAIL, {warns} WARN")
