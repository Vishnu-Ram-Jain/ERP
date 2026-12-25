"""gst_foundation: GST registration, rate reference, import records and tax snapshots (GST Phase 1A)

Owner approval 2026-12-25 (docs/proposals/GST_PHASE_1A.md §1). Additive, and no table is rebuilt:

* new tables ``gst_registrations``, ``gst_rates`` and ``import_records``;
* 20 new columns on ``customers``, ``dealers``, ``purchases``, ``taxes``, ``hsn_codes`` and ``product_categories``;
* master corrections: 15 unused tax rows and the wrong HSN rows are switched off, never deleted; codes 7114, 7106 and
  7118 are added; every category gets its own code; the six reference codes are entered.

No bill, purchase, ledger or stock figure is read or written, and nothing is worked out for an existing purchase.

THE UPGRADE CHECKS THE MASTERS FIRST and stops with a list, before anything changes, unless every row is exactly the
expected one. The expected rows are written in this file, so the DOWNGRADE restores them from here and not from the
audit log. A row this migration switched off is recognised by its own ``note``; one that was already off is left alone
in both directions. Every changed or added row is also written to the audit log, complete, before and after.

DOWNGRADE IS REFUSED, before anything changes, once GST information has been entered that it would lose.

Revision ID: c7f2a9e4d1b8
Revises: b8e4d1f6a3c7
Create Date: 2026-12-25 23:00:00
"""
import datetime as dt
from decimal import Decimal
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'c7f2a9e4d1b8'
down_revision: Union[str, None] = 'b8e4d1f6a3c7'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

ACTION_UP, ACTION_DOWN = f"migration:{revision}", f"migration:{revision}:down"

# (column type, rate, purpose); the label of every row is "TYPE - rate (purpose)".
TAXES_KEPT = (("CGST", "1.5", "Purchase"), ("SGST", "1.5", "Purchase"), ("IGST", "3", "Purchase"),
              ("CGST", "1.5", "Sale"), ("SGST", "1.5", "Sale"), ("IGST", "3", "Sale_Others"),
              ("CGST", "9", "Repair"), ("SGST", "9", "Repair"), ("IGST", "18", "Repair_Others"))
TAXES_OFF = (("CGST", "14", "Gift Articles"), ("SGST", "14", "Gift Articles"), ("IGST", "28", "Gift Articles_Others"),
             ("IGST", "28", "Gift_Articles_Others"), ("CGST", "0.75", "Stone"), ("IGST", "1.5", "Stone_Others"),
             ("CGST", "1.5", "Karigar"), ("SGST", "1.5", "Karigar"), ("IGST", "3", "Karigar"),
             ("CGST", "9", "Accessories"), ("SGST", "9", "Accessories"), ("IGST", "18", "Accessories_Others"),
             ("CGST", "1.5", "Expense"), ("SGST", "1.5", "Expense"), ("IGST", "3", "Expense"))
TAX_NOTE = "Switched off by the GST Phase 1A release: no workflow uses it"

# (code, name, product type, hsn type, tax pct) -> the note of a row that is switched off, None for one that stays.
HSN_ROWS = {("711311", "Silver Jewellery", "Silver", "Receipt", "3"): None,
            ("71061000", "SILVER ARTICLES", "Silver Articles", "Receipt", "3"):
                "Switched off by the GST Phase 1A release: silver powder; articles are 7114",
            ("71061000", "SILVER ARTICLES", "Silver Articles", "Issue", "3"):
                "Switched off by the GST Phase 1A release: silver powder; articles are 7114",
            ("71069100", "Bar Silver", "Bar-Silver", "Issue", "3"):
                "Switched off by the GST Phase 1A release: replaced by 7106",
            ("000000", "Gifts", "Non Sale Purchase", "Issue", "3"):
                "Switched off by the GST Phase 1A release: not a real code",
            ("71131910", "Gold Jewellery", "Gold", "Issue", "1.5"):
                "Switched off by the GST Phase 1A release: the shop sells no gold"}
MAY_BE_DELETED = ("71061000", "SILVER ARTICLES", "Silver Articles", "Issue", "3")
# (code, name, product type or None)
HSN_ADDED = (("7114", "Silver Articles", "Silver Articles"), ("7106", "Silver Bars and Bullion", None),
             ("7118", "Silver Coins", None))
ADDED_NOTE = "Added by the GST Phase 1A release"

# category -> (product type, its own code)
CATEGORIES = {"BAR SILVER": ("Silver", "7106"), "SILVER COIN": ("Non Sale Purchase", "7118"),
              "SILVER PHOTO FRAME": ("Silver Articles", "7114"), "AGARBATHI STANDS": ("Silver Articles", "7114"),
              "LINKS": ("Silver", "711311"), "HOOKS": ("Silver", "711311"), "Rings": ("Silver", "711311")}

# (code, kind, description, unit, rate, the notification's own date or None when it is not confirmed, reference)
_START, _GOODS = dt.date(2025, 9, 22), "Notification 9/2025-Integrated Tax (Rate), Schedule IV"
RATES = (("711311", "HSN", "Silver jewellery and its parts", "", "3", _START, _GOODS),
         ("7114", "HSN", "Silver articles, utensils, idols and photo frames", "", "3", _START, _GOODS),
         ("7118", "HSN", "Silver coins", "", "3", _START, _GOODS),
         ("7106", "HSN", "Silver bars, bullion and refined silver", "GMS", "3", _START, _GOODS),
         ("7112", "HSN", "Unrefined silver scrap and melting waste", "GMS", "3", _START, _GOODS),
         ("9987", "SAC", "Repair services", "", "18", None,
          "Notification 11/2017-Central Tax (Rate), entry 25; current text to be confirmed"))

_MONEY, _RATE = "NUMERIC(14, 2)", "NUMERIC(6, 3)"
COLUMNS = (
    ("customers", "state_code", "VARCHAR(2)"), ("customers", "gst_reg_type", "VARCHAR(20)"),
    ("dealers", "state_code", "VARCHAR(2)"), ("dealers", "gst_reg_type", "VARCHAR(20)"),
    ("purchases", "supplier_invoice_date", "DATE"),
    ("purchases", "supplier_gstin", "VARCHAR(15) DEFAULT '' NOT NULL"),
    ("purchases", "supplier_state_code", "VARCHAR(2) DEFAULT '' NOT NULL"),
    ("purchases", "supplier_reg_type", "VARCHAR(20) DEFAULT '' NOT NULL"),
    ("purchases", "cgst_rate", _RATE), ("purchases", "sgst_rate", _RATE), ("purchases", "igst_rate", _RATE),
    ("purchases", "cgst", _MONEY), ("purchases", "sgst", _MONEY), ("purchases", "igst", _MONEY),
    ("purchases", "tax_source", "VARCHAR(12) DEFAULT '' NOT NULL CONSTRAINT ck_purchases_tax_source_valid "
                                "CHECK (tax_source IN ('', 'saved', 'amended', 'imported', 'derived'))"),
    ("taxes", "valid_from", "DATE"), ("taxes", "valid_to", "DATE"),
    ("taxes", "note", "VARCHAR(200) DEFAULT '' NOT NULL"),
    ("hsn_codes", "note", "VARCHAR(200) DEFAULT '' NOT NULL"),
    ("product_categories", "hsn_id", "INTEGER CONSTRAINT fk_product_categories_hsn_id_hsn_codes REFERENCES hsn_codes (id)"),
)

_audit = sa.table("audit_logs", sa.column("action", sa.String), sa.column("entity_type", sa.String),
                  sa.column("entity_id", sa.Integer), sa.column("before", sa.JSON), sa.column("after", sa.JSON))
_rates = sa.table("gst_rates", *(sa.column(n, t) for n, t in (
    ("code", sa.String), ("variant", sa.String), ("kind", sa.String), ("description", sa.String),
    ("unit_code", sa.String), ("treatment", sa.String), ("rate", sa.Numeric), ("valid_from", sa.Date),
    ("valid_to", sa.Date), ("statutory_from", sa.Date), ("reference", sa.String))))


# ------------------------------------------------------------------ helpers
def _q(sql: str, **kw):
    return op.get_bind().execute(sa.text(sql), kw)


def _rows(table: str) -> list[dict]:
    return [dict(r) for r in _q(f"SELECT * FROM {table} ORDER BY id").mappings()]


def _row(table: str, row_id: int) -> dict:
    return dict(_q(f"SELECT * FROM {table} WHERE id = :i", i=row_id).mappings().one())


def _json(row: dict | None) -> dict | None:
    return None if row is None else {k: v if v is None or isinstance(v, (bool, int, float, str)) else str(v)
                                     for k, v in row.items()}


def _record(action: str, table: str, row_id: int, before: dict | None, after: dict | None) -> None:
    op.get_bind().execute(_audit.insert().values(action=action, entity_type=table, entity_id=row_id,
                                                 before=_json(before), after=_json(after)))


def _change(action: str, table: str, before: dict, **values) -> None:
    """Only the named columns of one row; ``updated_at`` stays, so the row can be restored exactly."""
    _q(f"UPDATE {table} SET {', '.join(f'{k} = :{k}' for k in values)} WHERE id = :row_id", row_id=before["id"], **values)
    _record(action, table, before["id"], before, _row(table, before["id"]))


def _rate(v) -> Decimal:
    return Decimal(str(v or 0)).normalize()


def _tax_key(r: dict) -> tuple:
    return r["tax_type"], _rate(r["rate"]), r["purpose"], r["label"]


def _tax(expected: tuple[str, str, str]) -> tuple:
    kind, rate, purpose = expected
    return kind, _rate(rate), purpose, f"{kind} - {rate} ({purpose})"


def _type_names() -> dict[int, str]:
    return {r["id"]: r["name"] for r in _rows("product_types")}


def _hsn_key(r: dict, types: dict[int, str]) -> tuple:
    return (r["hsn_code"], r["hsn_name"], types.get(r["product_type_id"]), r["hsn_type"], _rate(r["tax_pct"]))


def _hsn(expected: tuple) -> tuple:
    return (*expected[:4], _rate(expected[4]))


# ------------------------------------------------------------------ upgrade
def _is_new() -> bool:
    """A new installation: no HSN code and no category yet (the seed enters the corrected lists). The three Repair
    tax rows come from the migration c4e7a1d9b2f6."""
    if _rows("hsn_codes") or _rows("product_categories"):
        return False
    return {_tax_key(r) for r in _rows("taxes")} <= {_tax(t) for t in TAXES_KEPT if t[2].startswith("Repair")}


def _check() -> tuple[list[dict], list[tuple[dict, str]]]:
    """The rows to switch off, after every row was found to be the expected one. Reads only."""
    problems: list[str] = []

    def match(name: str, rows: list[dict], key, expected, unit: str) -> dict:
        found: dict[tuple, dict] = {}
        for r in rows:
            k = key(r)
            shown = " / ".join(str(x) for x in k)
            if k not in expected:
                problems.append(f"{name} row {r['id']} is not in the approved list: {shown}")
            elif k in found:
                problems.append(f"{name} row {r['id']} is a duplicate of row {found[k]['id']}: {shown}")
            else:
                found[k] = r
        problems.extend(f"{name}: the expected {unit} is missing: {' / '.join(str(x) for x in k)}"
                        for k in expected if k not in found)
        return found

    live = [r for r in _rows("taxes") if not r["is_deleted"]]
    kept, off = {_tax(t) for t in TAXES_KEPT}, {_tax(t) for t in TAXES_OFF}
    taxes = match("Tax Master", live, _tax_key, sorted(kept | off), "tax")
    problems.extend(f"Tax Master row {r['id']} must be active: {r['label']}"
                    for k, r in taxes.items() if k in kept and not r["is_active"])

    types = _type_names()
    expected = {_hsn(k): note for k, note in HSN_ROWS.items()}
    optional = _hsn(MAY_BE_DELETED)
    every = _rows("hsn_codes")
    rows = [r for r in every if not r["is_deleted"]]
    needed = {k: v for k, v in expected.items()
              if k != optional or not any(_hsn_key(r, types) == k and r["is_deleted"] for r in every)}
    codes = match("HSN Code", rows, lambda r: _hsn_key(r, types), needed, "code")
    problems.extend(f"HSN Code row {r['id']} must be active: {r['hsn_code']}"
                    for k, r in codes.items() if needed[k] is None and not r["is_active"])

    cats = [r for r in _rows("product_categories") if not r["is_deleted"]]
    match("Category", cats, lambda r: (r["name"], types.get(r["product_type_id"])),
          [(name, t) for name, (t, _) in CATEGORIES.items()], "category")

    if problems:
        raise RuntimeError(
            "GST Phase 1A: the master data is not what was approved, so NOTHING WAS CHANGED:\n  - "
            + "\n  - ".join(problems)
            + "\nCorrect these rows in the previous version of the application, or have the mapping approved again.")
    already = [f"tax {r['label']}" for k, r in taxes.items() if k in off and not r["is_active"]]
    already += [f"HSN {r['hsn_code']}" for k, r in codes.items() if needed[k] and not r["is_active"]]
    if already:
        print("GST Phase 1A: already switched off, kept as they are: " + ", ".join(already))
    return ([r for k, r in taxes.items() if k in off and r["is_active"]],
            [(r, needed[k]) for k, r in codes.items() if needed[k] and r["is_active"]])


def upgrade() -> None:
    new = _is_new()
    taxes, codes = ([], []) if new else _check()

    op.create_table(
        "gst_registrations",
        sa.Column("legal_name", sa.String(150), nullable=False),
        sa.Column("trade_name", sa.String(150), nullable=False),
        sa.Column("gstin", sa.String(15), nullable=False),
        sa.Column("address", sa.Text(), nullable=False),
        sa.Column("pincode", sa.String(6), nullable=False),
        sa.Column("state_code", sa.String(2), nullable=False),
        sa.Column("registration_type", sa.String(20), server_default="regular", nullable=False),
        sa.Column("registered_on", sa.Date(), nullable=False),
        sa.Column("filing_frequency", sa.String(10), server_default="monthly", nullable=False),
        sa.Column("status", sa.String(12), server_default="active", nullable=False),
        sa.Column("valid_from", sa.Date(), nullable=False),
        sa.Column("valid_to", sa.Date(), nullable=True),
        sa.Column("change_reason", sa.Text(), server_default="", nullable=False),
        *_common("gst_registrations"),
        sa.CheckConstraint("registration_type IN ('regular', 'composition')",
                           name=op.f("ck_gst_registrations_registration_type_valid")),
        sa.CheckConstraint("filing_frequency IN ('monthly', 'quarterly')",
                           name=op.f("ck_gst_registrations_filing_frequency_valid")),
        sa.CheckConstraint("status IN ('active', 'suspended', 'cancelled')",
                           name=op.f("ck_gst_registrations_status_valid")),
        sa.CheckConstraint("valid_to IS NULL OR valid_to >= valid_from",
                           name=op.f("ck_gst_registrations_dates_in_order")),
        sa.UniqueConstraint("valid_from", name=op.f("uq_gst_registrations_valid_from")),
    )
    _one_current("gst_registrations", "ux_gst_registrations_current", "((valid_to IS NULL))")

    op.create_table(
        "gst_rates",
        sa.Column("code", sa.String(8), nullable=False),
        sa.Column("variant", sa.String(30), server_default="", nullable=False),
        sa.Column("kind", sa.String(3), nullable=False),
        sa.Column("description", sa.String(200), nullable=False),
        sa.Column("unit_code", sa.String(10), server_default="", nullable=False),
        sa.Column("treatment", sa.String(12), server_default="taxable", nullable=False),
        sa.Column("rate", sa.Numeric(6, 3), nullable=False),
        sa.Column("valid_from", sa.Date(), nullable=False),
        sa.Column("valid_to", sa.Date(), nullable=True),
        sa.Column("statutory_from", sa.Date(), nullable=True),
        sa.Column("reference", sa.String(200), server_default="", nullable=False),
        *_common("gst_rates"),
        sa.CheckConstraint("kind IN ('HSN', 'SAC')", name=op.f("ck_gst_rates_kind_valid")),
        sa.CheckConstraint("treatment IN ('taxable', 'nil', 'exempt', 'non_gst')",
                           name=op.f("ck_gst_rates_treatment_valid")),
        sa.CheckConstraint("rate >= 0 AND rate <= 100 AND (treatment = 'taxable' OR rate = 0)",
                           name=op.f("ck_gst_rates_rate_valid")),
        sa.CheckConstraint("valid_to IS NULL OR valid_to >= valid_from", name=op.f("ck_gst_rates_dates_in_order")),
        sa.UniqueConstraint("code", "variant", "valid_from", name=op.f("uq_gst_rates_code")),
    )
    _one_current("gst_rates", "ux_gst_rates_current", "(code, variant)")

    op.create_table(
        "import_records",
        sa.Column("source_system", sa.String(20), nullable=False),
        sa.Column("entity_type", sa.String(30), nullable=False),
        sa.Column("entity_id", sa.Integer(), nullable=False),
        sa.Column("source_ref", sa.String(80), nullable=False),
        sa.Column("source_doc_no", sa.String(60), server_default="", nullable=False),
        sa.Column("source_doc_date", sa.Date(), nullable=True),
        sa.Column("batch", sa.String(40), nullable=False),
        sa.Column("gst_status", sa.String(20), nullable=False),
        sa.Column("note", sa.Text(), server_default="", nullable=False),
        *_common("import_records"),
        sa.CheckConstraint(
            "(entity_type IN ('sale', 'purchase', 'purchase_return', 'credit_note', 'debit_note') AND "
            "gst_status IN ('review', 'reported_elsewhere', 'reportable')) OR "
            "(entity_type NOT IN ('sale', 'purchase', 'purchase_return', 'credit_note', 'debit_note') AND "
            "gst_status = 'not_applicable')", name=op.f("ck_import_records_gst_status_valid")),
        sa.CheckConstraint("source_ref <> ''", name=op.f("ck_import_records_source_ref_given")),
        sa.UniqueConstraint("source_system", "entity_type", "source_ref", name=op.f("uq_import_records_source_system")),
    )
    op.create_index("ix_import_records_entity", "import_records", ["entity_type", "entity_id"])
    op.create_index("ix_import_records_source_doc_no", "import_records", ["source_doc_no"])
    op.execute("CREATE UNIQUE INDEX ux_import_records_document ON import_records (entity_type, entity_id) "
               "WHERE entity_type IN ('sale', 'purchase', 'purchase_return', 'credit_note', 'debit_note')")

    # Plain ALTER TABLE: nothing is rebuilt (batch mode would copy the whole table on SQLite).
    for table, column, definition in COLUMNS:
        op.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")

    if not new:
        _correct(taxes, codes)


def _common(table: str) -> list:
    return [sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("(CURRENT_TIMESTAMP)"), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("(CURRENT_TIMESTAMP)"), nullable=False),
            sa.Column("created_by", sa.Integer(), nullable=True), sa.Column("updated_by", sa.Integer(), nullable=True),
            sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{table}"))]


def _one_current(table: str, name: str, columns: str) -> None:
    op.execute(f"CREATE UNIQUE INDEX {name} ON {table} {columns} WHERE valid_to IS NULL")


def _correct(taxes: list[dict], codes: list[tuple[dict, str]]) -> None:
    for r in taxes:
        _change(ACTION_UP, "taxes", _row("taxes", r["id"]), is_active=False, note=TAX_NOTE)
    for r, note in codes:
        _change(ACTION_UP, "hsn_codes", _row("hsn_codes", r["id"]), is_active=False, note=note)
    types = {name: i for i, name in _type_names().items()}
    ids = {r["hsn_code"]: r["id"] for r in _rows("hsn_codes") if r["is_active"] and not r["is_deleted"]}
    for code, name, type_name in HSN_ADDED:
        _q("INSERT INTO hsn_codes (hsn_name, hsn_code, hsn_type, tax_pct, product_type_id, note, is_active, is_deleted) "
           "VALUES (:n, :c, 'Issue', 3, :t, :note, :a, :d)", n=name, c=code, t=types.get(type_name),
           note=ADDED_NOTE, a=True, d=False)
        ids[code] = _q("SELECT max(id) FROM hsn_codes WHERE hsn_code = :c", c=code).scalar()
        _record(ACTION_UP, "hsn_codes", ids[code], None, _row("hsn_codes", ids[code]))
    for r in _rows("product_categories"):
        if not r["is_deleted"]:
            _change(ACTION_UP, "product_categories", r, hsn_id=ids[CATEGORIES[r["name"]][1]])
    for code, kind, description, unit, rate, since, reference in RATES:
        op.get_bind().execute(_rates.insert().values(
            code=code, variant="", kind=kind, description=description, unit_code=unit, treatment="taxable",
            rate=Decimal(rate), valid_from=_START, statutory_from=since, reference=reference))


# ------------------------------------------------------------------ downgrade
def _blockers() -> list[str]:
    """What the downgrade would lose or could not restore exactly. Reads only."""
    out: list[str] = []

    def count(what: str, sql: str) -> None:
        if n := _q(sql).scalar():
            out.append(f"{n} {what}")

    count("GST registration(s) of the shop", "SELECT count(*) FROM gst_registrations")
    count("import record(s)", "SELECT count(*) FROM import_records")
    for table, name in (("customers", "customer(s)"), ("dealers", "dealer(s)")):
        count(f"{name} with GST details", f"SELECT count(*) FROM {table} WHERE state_code IS NOT NULL OR gst_reg_type IS NOT NULL")
    count("purchase(s) with a saved tax or supplier details",
          "SELECT count(*) FROM purchases WHERE tax_source <> '' OR supplier_gstin <> '' OR supplier_state_code <> '' "
          "OR supplier_reg_type <> '' OR supplier_invoice_date IS NOT NULL")

    off = {_tax(t) for t in TAXES_OFF}
    for r in _rows("taxes"):
        ours = r["note"] == TAX_NOTE and not r["is_active"] and not r["is_deleted"] and _tax_key(r) in off
        if r["valid_from"] or r["valid_to"] or (r["note"] and not ours):
            out.append(f"tax row {r['id']} ({r['label']}) was changed after the release")

    types, notes = _type_names(), {_hsn(k): v for k, v in HSN_ROWS.items() if v}
    added = {(code, name, t, "Issue", _rate(3)) for code, name, t in HSN_ADDED}
    rows = _rows("hsn_codes")
    for r in rows:
        key = _hsn_key(r, types)
        ours = not r["is_deleted"] and ((r["note"] == notes.get(key) and not r["is_active"])
                                        or (r["note"] == ADDED_NOTE and key in added and r["is_active"]))
        if r["note"] and not ours:
            out.append(f"HSN row {r['id']} ({r['hsn_code']}) was changed after the release")
        elif r["note"] == ADDED_NOTE:
            n = _q("SELECT count(*) FROM purchase_items WHERE hsn_id = :i", i=r["id"]).scalar()
            if n:
                out.append(f"{n} purchase line(s) on the new code {r['hsn_code']}")

    codes = {r["id"]: r["hsn_code"] for r in rows}
    for r in _rows("product_categories"):
        if r["hsn_id"] is not None and codes.get(r["hsn_id"]) != CATEGORIES.get(r["name"], (None, None))[1]:
            out.append(f"the code of category {r['name']} was changed after the release")

    expected = {(code, "", kind, text, unit, "taxable", _rate(rate), str(_START), None, None if since is None else str(since), ref)
                for code, kind, text, unit, rate, since, ref in RATES}
    for r in _rows("gst_rates"):
        now = (r["code"], r["variant"], r["kind"], r["description"], r["unit_code"], r["treatment"], _rate(r["rate"]),
               str(r["valid_from"]), None if r["valid_to"] is None else str(r["valid_to"]),
               None if r["statutory_from"] is None else str(r["statutory_from"]), r["reference"])
        if now not in expected:
            out.append(f"GST rate {r['code']} was entered or changed after the release")
    return out


def downgrade() -> None:
    if blockers := _blockers():
        raise RuntimeError(
            "Downgrade refused, nothing was changed. It would lose GST information entered since the release:\n  - "
            + "\n  - ".join(blockers)
            + f"\nRestore the backup taken before revision {revision} instead (owner approval).")
    _q("UPDATE product_categories SET hsn_id = NULL WHERE hsn_id IS NOT NULL")
    for r in _rows("taxes"):
        if r["note"] == TAX_NOTE:
            _change(ACTION_DOWN, "taxes", r, is_active=True, note="")
    for r in _rows("hsn_codes"):
        if r["note"] == ADDED_NOTE:
            _record(ACTION_DOWN, "hsn_codes", r["id"], r, None)
            _q("DELETE FROM hsn_codes WHERE id = :i", i=r["id"])
        elif r["note"]:
            _change(ACTION_DOWN, "hsn_codes", r, is_active=True, note="")
    for table, column, _ in reversed(COLUMNS):
        op.execute(f"ALTER TABLE {table} DROP COLUMN {column}")
    for table in ("import_records", "gst_rates", "gst_registrations"):
        op.drop_table(table)
