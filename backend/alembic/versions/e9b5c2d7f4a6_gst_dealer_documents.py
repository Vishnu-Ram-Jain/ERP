"""gst_dealer_documents: GST on silver to and from dealers, dealer credit notes, the gift register (GST Phase 1B, batch 2)

Owner approval 2026-12-26 (docs/proposals/GST_PHASE_1B.md section 4). Additive:

* new tables ``gift_items``, ``dealer_transaction_gst`` and ``purchase_return_credit_notes``, all empty;
* new columns ``purchases.metal_two_supply``, ``purchases.reverse_charge`` and ``dealer_transactions.metal_two_supply``
  (plain ALTER TABLE: neither table is rebuilt);
* ``dealer_transaction_allocations``: ``value_by_gst``, ``gst_txn_id`` and the target ``metal_gst``;
* ``scheme_gift_issues``: a gift may belong to a sale bill instead of a chit, and names its gift item or tagged piece,
  code, cost and GST rate.

SQLite rebuilds the last two tables. Every row and every total is compared before and after; a difference stops the
upgrade and nothing is changed. No existing value changes.

DOWNGRADE IS REFUSED, before anything changes, once any GST record of this release exists (of this or the first batch).

Revision ID: e9b5c2d7f4a6
Revises: d6e3b9f2a5c1
Create Date: 2026-12-26 13:30:00
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'e9b5c2d7f4a6'
down_revision: Union[str, None] = 'd6e3b9f2a5c1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLES = ("gift_items", "dealer_transaction_gst", "purchase_return_credit_notes")
_A, _G = "dealer_transaction_allocations", "scheme_gift_issues"

_OLD_TARGETS = "target IN ('opening', 'purchase', 'sale', 'purchase_return', 'sale_credit')"
_OLD_MATCH = ("(target = 'opening' AND purchase_id IS NULL AND sale_id IS NULL AND purchase_return_id IS NULL) OR "
              "(target IN ('sale', 'sale_credit') AND sale_id IS NOT NULL AND purchase_id IS NULL "
              "AND purchase_return_id IS NULL) OR "
              "(target = 'purchase' AND purchase_id IS NOT NULL AND sale_id IS NULL AND purchase_return_id IS NULL) OR "
              "(target = 'purchase_return' AND purchase_return_id IS NOT NULL AND purchase_id IS NULL "
              "AND sale_id IS NULL)")
_OLD_AMOUNTS = "value_by_money >= 0 AND value_by_metal >= 0 AND metal_by_metal >= 0 AND metal_by_money >= 0"
_NEW_TARGETS = "target IN ('opening', 'purchase', 'sale', 'purchase_return', 'sale_credit', 'metal_gst')"
_NEW_MATCH = ("(target = 'opening' AND purchase_id IS NULL AND sale_id IS NULL AND purchase_return_id IS NULL "
              "AND gst_txn_id IS NULL) OR "
              "(target IN ('sale', 'sale_credit') AND sale_id IS NOT NULL AND purchase_id IS NULL "
              "AND purchase_return_id IS NULL AND gst_txn_id IS NULL) OR "
              "(target = 'purchase' AND purchase_id IS NOT NULL AND sale_id IS NULL AND purchase_return_id IS NULL "
              "AND gst_txn_id IS NULL) OR "
              "(target = 'purchase_return' AND purchase_return_id IS NOT NULL AND purchase_id IS NULL "
              "AND sale_id IS NULL AND gst_txn_id IS NULL) OR "
              "(target = 'metal_gst' AND gst_txn_id IS NOT NULL AND purchase_id IS NULL AND sale_id IS NULL "
              "AND purchase_return_id IS NULL)")
_NEW_AMOUNTS = _OLD_AMOUNTS + " AND value_by_gst >= 0"
_GIFT_LINKS = (("sale_id", "sales"), ("gift_item_id", "gift_items"), ("product_id", "products"))
_GIFT_COLUMNS = ("sale_id", "gift_item_id", "product_id", "hsn_code", "recipient_name", "unit_cost", "gst_rate",
                 "gst_amount")
_GIFT_CHECKS = (
    ("one_source", "(chit_id IS NULL) <> (sale_id IS NULL)"),
    ("one_piece", "product_id IS NULL OR (quantity = 1 AND gift_item_id IS NULL)"),
    ("amounts_not_negative", "(unit_cost IS NULL OR unit_cost >= 0) AND (gst_rate IS NULL OR gst_rate >= 0) "
                             "AND (gst_amount IS NULL OR gst_amount >= 0)"),
)


# ------------------------------------------------------------------ what the database refuses (a frozen copy)
def changed(*columns: str) -> str:
    return " OR ".join(f"CAST(OLD.{c} AS TEXT) {{ne}} CAST(NEW.{c} AS TEXT)" for c in columns)

# (table, trigger name, WHEN condition or None for "every update", message)
REFUSED_UPDATES: tuple[tuple[str, str, str | None, str], ...] = (
    ("dealer_transaction_gst", "fixed",
     changed("transaction_id", "version", "kind", "hsn_code", "pure_wt", "rate_per_gram", "tax_rate", "supply", "taxable",
             "cgst", "sgst", "igst", "round_off", "ledger_entry_id", "created_at", "created_by")
     + " OR (OLD.supplier_invoice_no <> '' AND (" + changed("supplier_invoice_no") + "))"
     + " OR (OLD.supplier_invoice_date IS NOT NULL AND (" + changed("supplier_invoice_date") + "))",
     "The GST record of a silver entry cannot be changed"),
)
LOOKUPS: tuple = ()
NO_DELETE = ("dealer_transaction_gst",)


def statements(dialect: str, table: str, refused, lookups, no_delete) -> list[str]:
    """The triggers of one table."""
    out = []
    if dialect == "sqlite":
        for t, name, when, message in refused:
            if t == table:
                cond = f"WHEN {when.format(ne='IS NOT')} " if when else ""
                out.append(f"CREATE TRIGGER {t}_{name} BEFORE UPDATE ON {t} {cond}"
                           f"BEGIN SELECT RAISE(ABORT, '{message}'); END")
        for t, name, what, when, message in lookups:
            if t == table:
                out.append(f"CREATE TRIGGER {t}_{name} BEFORE {what} ON {t} "
                           f"BEGIN SELECT RAISE(ABORT, '{message}') WHERE {when}; END")
        if table in no_delete:
            out.append(f"CREATE TRIGGER {table}_no_delete BEFORE DELETE ON {table} "
                       f"BEGIN SELECT RAISE(ABORT, '{table} rows cannot be deleted'); END")
    elif dialect == "postgresql":
        out.append("CREATE OR REPLACE FUNCTION gst_refuse() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN "
                   "RAISE EXCEPTION USING MESSAGE = TG_ARGV[0], ERRCODE = 'integrity_constraint_violation'; END $$")
        for t, name, when, message in refused:
            if t == table:
                cond = f"WHEN ({when.format(ne='IS DISTINCT FROM')}) " if when else ""
                out.append(f"CREATE TRIGGER {t}_{name} BEFORE UPDATE ON {t} FOR EACH ROW {cond}"
                           f"EXECUTE FUNCTION gst_refuse('{message}')")
        for t, name, what, when, message in lookups:
            if t == table:
                out.append(f"CREATE OR REPLACE FUNCTION {t}_{name}() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN "
                           f"IF {when} THEN RAISE EXCEPTION USING MESSAGE = '{message}', "
                           f"ERRCODE = 'integrity_constraint_violation'; END IF; RETURN NEW; END $$")
                out.append(f"CREATE TRIGGER {t}_{name} BEFORE {what} ON {t} FOR EACH ROW EXECUTE FUNCTION {t}_{name}()")
        if table in no_delete:
            for what, each in (("DELETE", "ROW"), ("TRUNCATE", "STATEMENT")):
                out.append(f"CREATE TRIGGER {table}_no_{what.lower()} BEFORE {what} ON {table} FOR EACH {each} "
                           f"EXECUTE FUNCTION gst_refuse('{table} rows cannot be deleted')")
    return out


def _content(table: str, columns: list[str]) -> tuple:
    """Every row of a table, as text, in the order of its ids."""
    cols = ", ".join(f"CAST({c} AS TEXT)" for c in columns)
    return tuple(op.get_bind().exec_driver_sql(f"SELECT {cols} FROM {table} ORDER BY id").fetchall())


def _same(table: str, columns: list[str], before: tuple) -> None:
    if _content(table, columns) != before:
        raise RuntimeError(f"Stopped: the records of {table} are not the same after the change. Nothing is kept: "
                           "the database is still at the revision before.")


def _columns(table: str) -> list[str]:
    return [c["name"] for c in sa.inspect(op.get_bind()).get_columns(table)]


def _allocation_checks(batch_op, targets: str, match: str, amounts: str) -> None:
    for name, sql in (("target_valid", targets), ("target_matches_source", match), ("amounts_not_negative", amounts)):
        batch_op.drop_constraint(batch_op.f(f"ck_{_A}_{name}"), type_="check")
        batch_op.create_check_constraint(name, sql)


def upgrade() -> None:
    op.create_table(
        "gift_items",
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("hsn_code", sa.String(8), nullable=False),
        sa.Column("gst_rate", sa.Numeric(6, 3), nullable=False),
        sa.Column("usual_cost", sa.Numeric(14, 2), nullable=True),
        sa.Column("is_active", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False),
        sa.Column("created_by", sa.Integer(), nullable=True),
        sa.Column("updated_by", sa.Integer(), nullable=True),
        sa.CheckConstraint("trim(name) <> ''", name=op.f("ck_gift_items_name_given")),
        sa.CheckConstraint("gst_rate >= 0 AND gst_rate <= 100", name=op.f("ck_gift_items_gst_rate_range")),
        sa.CheckConstraint("usual_cost IS NULL OR usual_cost >= 0", name=op.f("ck_gift_items_cost_not_negative")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_gift_items"))
    )
    op.create_index("ux_gift_items_name", "gift_items", [sa.text("lower(name)")], unique=True)

    op.create_table(
        "dealer_transaction_gst",
        sa.Column("transaction_id", sa.Integer(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(8), nullable=False),
        sa.Column("hsn_code", sa.String(8), nullable=False),
        sa.Column("pure_wt", sa.Numeric(12, 3), nullable=False),
        sa.Column("rate_per_gram", sa.Numeric(12, 2), nullable=False),
        sa.Column("tax_rate", sa.Numeric(6, 3), nullable=False),
        sa.Column("supply", sa.String(5), nullable=False),
        sa.Column("taxable", sa.Numeric(14, 2), nullable=False),
        sa.Column("cgst", sa.Numeric(14, 2), nullable=False),
        sa.Column("sgst", sa.Numeric(14, 2), nullable=False),
        sa.Column("igst", sa.Numeric(14, 2), nullable=False),
        sa.Column("round_off", sa.Numeric(14, 2), server_default="0", nullable=False),
        sa.Column("supplier_invoice_no", sa.String(60), server_default="", nullable=False),
        sa.Column("supplier_invoice_date", sa.Date(), nullable=True),
        sa.Column("ledger_entry_id", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False),
        sa.Column("created_by", sa.Integer(), nullable=False),
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.CheckConstraint("(supply = 'intra' AND igst = 0) OR (supply = 'inter' AND cgst = 0 AND sgst = 0)",
                           name=op.f("ck_dealer_transaction_gst_tax_matches_supply")),
        sa.CheckConstraint("kind = 'received' OR (round_off = 0 AND supplier_invoice_no = '' AND "
                           "supplier_invoice_date IS NULL)",
                           name=op.f("ck_dealer_transaction_gst_supplier_details_on_received")),
        sa.CheckConstraint("kind IN ('given', 'received')", name=op.f("ck_dealer_transaction_gst_kind_valid")),
        sa.CheckConstraint("round_off >= -1 AND round_off <= 1",
                           name=op.f("ck_dealer_transaction_gst_round_off_small")),
        sa.CheckConstraint("tax_rate >= 0 AND tax_rate <= 100", name=op.f("ck_dealer_transaction_gst_tax_rate_range")),
        sa.CheckConstraint("taxable >= 0 AND cgst >= 0 AND sgst >= 0 AND igst >= 0",
                           name=op.f("ck_dealer_transaction_gst_amounts_not_negative")),
        sa.CheckConstraint("version >= 1 AND pure_wt > 0 AND rate_per_gram > 0",
                           name=op.f("ck_dealer_transaction_gst_silver_positive")),
        sa.ForeignKeyConstraint(["ledger_entry_id"], ["dealer_ledger_entries.id"],
            name=op.f("fk_dealer_transaction_gst_ledger_entry_id_dealer_ledger_entries")),
        sa.ForeignKeyConstraint(["transaction_id"], ["dealer_transactions.id"],
            name=op.f("fk_dealer_transaction_gst_transaction_id_dealer_transactions")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_dealer_transaction_gst")),
        sa.UniqueConstraint("ledger_entry_id", name=op.f("uq_dealer_transaction_gst_ledger_entry_id")),
        sa.UniqueConstraint("transaction_id", "version", name=op.f("uq_dealer_transaction_gst_transaction_id"))
    )
    op.create_index("ix_dealer_transaction_gst_supplier_invoice_no", "dealer_transaction_gst", ["supplier_invoice_no"])

    op.create_table(
        "purchase_return_credit_notes",
        sa.Column("purchase_return_id", sa.Integer(), nullable=False),
        sa.Column("note_no", sa.String(60), nullable=False),
        sa.Column("note_date", sa.Date(), nullable=False),
        sa.Column("received_on", sa.Date(), nullable=False),
        sa.Column("taxable", sa.Numeric(14, 2), nullable=False),
        sa.Column("cgst", sa.Numeric(14, 2), nullable=False),
        sa.Column("sgst", sa.Numeric(14, 2), nullable=False),
        sa.Column("igst", sa.Numeric(14, 2), nullable=False),
        sa.Column("status", sa.String(10), server_default="active", nullable=False),
        sa.Column("reason", sa.Text(), server_default="", nullable=False),
        sa.Column("cancel_reason", sa.Text(), server_default="", nullable=False),
        sa.Column("cancelled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("cancelled_by", sa.Integer(), nullable=True),
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False),
        sa.Column("created_by", sa.Integer(), nullable=True),
        sa.Column("updated_by", sa.Integer(), nullable=True),
        sa.CheckConstraint("(status = 'cancelled') = (cancelled_at IS NOT NULL)",
                           name=op.f("ck_purchase_return_credit_notes_cancelled_when_cancelled")),
        sa.CheckConstraint("status IN ('active', 'cancelled')",
                           name=op.f("ck_purchase_return_credit_notes_status_valid")),
        sa.CheckConstraint("trim(note_no) <> ''", name=op.f("ck_purchase_return_credit_notes_note_no_given")),
        sa.CheckConstraint("taxable >= 0 AND cgst >= 0 AND sgst >= 0 AND igst >= 0",
                           name=op.f("ck_purchase_return_credit_notes_amounts_not_negative")),
        sa.ForeignKeyConstraint(["purchase_return_id"], ["purchase_returns.id"],
            name=op.f("fk_purchase_return_credit_notes_purchase_return_id_purchase_returns")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_purchase_return_credit_notes"))
    )
    op.create_index("ix_purchase_return_credit_notes_purchase_return_id", "purchase_return_credit_notes",
        ["purchase_return_id"])
    op.create_index("ux_purchase_return_credit_notes_active", "purchase_return_credit_notes",
        ["purchase_return_id", sa.text("lower(note_no)")], unique=True, sqlite_where=sa.text("status = 'active'"),
        postgresql_where=sa.text("status = 'active'"))

    pg = op.get_bind().dialect.name == "postgresql"
    op.execute("ALTER TABLE purchases ADD COLUMN metal_two_supply BOOLEAN")
    op.execute(f"ALTER TABLE purchases ADD COLUMN reverse_charge BOOLEAN NOT NULL DEFAULT {'false' if pg else '0'}")
    op.execute("ALTER TABLE dealer_transactions ADD COLUMN metal_two_supply BOOLEAN")

    columns = _columns(_A)
    before = _content(_A, columns)
    with op.batch_alter_table(_A, schema=None) as batch_op:
        batch_op.add_column(sa.Column("value_by_gst", sa.Numeric(14, 2), server_default="0", nullable=False))
        batch_op.add_column(sa.Column("gst_txn_id", sa.Integer(), nullable=True))
        batch_op.create_foreign_key(batch_op.f(f"fk_{_A}_gst_txn_id_dealer_transactions"), "dealer_transactions",
                                    ["gst_txn_id"], ["id"])
        _allocation_checks(batch_op, _NEW_TARGETS, _NEW_MATCH, _NEW_AMOUNTS)
    op.create_index(f"ix_{_A}_gst_txn_id", _A, ["gst_txn_id"])
    _same(_A, columns, before)

    columns = _columns(_G)
    before = _content(_G, columns)
    with op.batch_alter_table(_G, schema=None) as batch_op:
        batch_op.alter_column("chit_id", existing_type=sa.Integer(), nullable=True)
        batch_op.add_column(sa.Column("sale_id", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("gift_item_id", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("product_id", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("hsn_code", sa.String(8), server_default="", nullable=False))
        batch_op.add_column(sa.Column("recipient_name", sa.String(200), server_default="", nullable=False))
        batch_op.add_column(sa.Column("unit_cost", sa.Numeric(14, 2), nullable=True))
        batch_op.add_column(sa.Column("gst_rate", sa.Numeric(6, 3), nullable=True))
        batch_op.add_column(sa.Column("gst_amount", sa.Numeric(14, 2), nullable=True))
        for column, table in _GIFT_LINKS:
            batch_op.create_foreign_key(batch_op.f(f"fk_{_G}_{column}_{table}"), table, [column], ["id"])
        for name, sql in _GIFT_CHECKS:
            batch_op.create_check_constraint(name, sql)
    for column, _ in _GIFT_LINKS:
        op.create_index(f"ix_{_G}_{column}", _G, [column])
    op.create_index("ux_scheme_gift_issues_piece", _G, ["product_id"], unique=True,
                    sqlite_where=sa.text("status = 'issued'"), postgresql_where=sa.text("status = 'issued'"))
    _same(_G, columns, before)

    for table in TABLES:
        for statement in statements("postgresql" if pg else "sqlite", table, REFUSED_UPDATES, LOOKUPS, NO_DELETE):
            op.get_bind().exec_driver_sql(statement)


def _blockers() -> list[str]:
    """What the downgrade would lose, in this and the first batch: they are one release. Reads only."""
    out = []
    for what, sql in (
            ("GST option(s)", "SELECT count(*) FROM gst_options"),
            ("tax document(s)", "SELECT count(*) FROM gst_documents"),
            ("GST month(s)", "SELECT count(*) FROM gst_periods"),
            ("document number series", "SELECT count(*) FROM gst_document_series"),
            ("customer detail(s) added to a tax document", "SELECT count(*) FROM gst_document_details"),
            ("bill(s) with delivery or place of supply details",
             "SELECT count(*) FROM sales WHERE buyer_state_code IS NOT NULL OR delivery_mode IS NOT NULL OR "
             "delivery_address <> '' OR delivery_state_code IS NOT NULL OR supply_rule <> '' OR supply_reason <> '' OR "
             "supply_date IS NOT NULL"),
            ("silver entry GST record(s)", "SELECT count(*) FROM dealer_transaction_gst"),
            ("gift item(s)", "SELECT count(*) FROM gift_items"),
            ("credit note(s) of a dealer", "SELECT count(*) FROM purchase_return_credit_notes"),
            ("gift(s) recorded with GST or bill details",
             "SELECT count(*) FROM scheme_gift_issues WHERE chit_id IS NULL OR sale_id IS NOT NULL OR gift_item_id IS NOT "
             "NULL OR product_id IS NOT NULL OR hsn_code <> '' OR recipient_name <> '' OR unit_cost IS NOT NULL OR gst_rate "
             "IS NOT NULL OR gst_amount IS NOT NULL"),
            ("piece(s) given as gifts", "SELECT count(*) FROM products WHERE status = 'gifted'"),
            ("purchase(s) with a GST choice of this release",
             "SELECT count(*) FROM purchases WHERE metal_two_supply IS NOT NULL OR reverse_charge"),
            ("Dealer Transaction(s) with a GST choice of this release",
             "SELECT count(*) FROM dealer_transactions WHERE metal_two_supply IS NOT NULL"),
            ("settlement(s) of GST on silver",
             "SELECT count(*) FROM dealer_transaction_allocations WHERE value_by_gst <> 0 OR gst_txn_id IS NOT NULL")):
        if n := op.get_bind().exec_driver_sql(sql).scalar():
            out.append(f"{n} {what}")
    return out


def downgrade() -> None:
    if blockers := _blockers():
        raise RuntimeError(
            "Downgrade refused, nothing was changed. It would lose GST records entered since the release:\n  - "
            + "\n  - ".join(blockers)
            + f"\nRestore the backup taken before revision {revision} instead (owner approval).")
    old = [c for c in _columns(_G) if c not in _GIFT_COLUMNS]
    before = _content(_G, old)
    op.drop_index("ux_scheme_gift_issues_piece", table_name=_G)
    for column, _ in _GIFT_LINKS:
        op.drop_index(f"ix_{_G}_{column}", table_name=_G)
    with op.batch_alter_table(_G, schema=None) as batch_op:
        for name, _ in _GIFT_CHECKS:
            batch_op.drop_constraint(batch_op.f(f"ck_{_G}_{name}"), type_="check")
        for column, table in _GIFT_LINKS:
            batch_op.drop_constraint(batch_op.f(f"fk_{_G}_{column}_{table}"), type_="foreignkey")
        for column in _GIFT_COLUMNS:
            batch_op.drop_column(column)
        batch_op.alter_column("chit_id", existing_type=sa.Integer(), nullable=False)
    _same(_G, old, before)

    old = [c for c in _columns(_A) if c not in ("value_by_gst", "gst_txn_id")]
    before = _content(_A, old)
    op.drop_index(f"ix_{_A}_gst_txn_id", table_name=_A)
    with op.batch_alter_table(_A, schema=None) as batch_op:
        batch_op.drop_constraint(batch_op.f(f"fk_{_A}_gst_txn_id_dealer_transactions"), type_="foreignkey")
        _allocation_checks(batch_op, _OLD_TARGETS, _OLD_MATCH, _OLD_AMOUNTS)
        batch_op.drop_column("gst_txn_id")
        batch_op.drop_column("value_by_gst")
    _same(_A, old, before)

    for table, column in (("dealer_transactions", "metal_two_supply"), ("purchases", "reverse_charge"),
                          ("purchases", "metal_two_supply")):
        op.execute(f"ALTER TABLE {table} DROP COLUMN {column}")
    for table in reversed(TABLES):
        op.drop_table(table)
