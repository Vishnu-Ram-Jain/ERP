"""itc_register: GST bills, the input credit register and GSTR-2B (GST Phase 2, batch 1)

Owner approval 2026-12-26 (docs/proposals/GST_PHASE_2.md section 12). Six new, empty tables. ``products`` and
``gst_documents`` get one empty column each (the GST bill of a Non-Tag Entry, and of a Self-Invoice for an expense), and
``gst_options`` accepts the new dated settings. No existing row is read or changed, and none is created for an earlier
purchase, expense or return.

DOWNGRADE IS REFUSED, before anything changes, once any record of GST Phase 2 exists.

Revision ID: b7d2f4a9c6e1
Revises: f1a6d3c8e5b7
Create Date: 2026-12-26 18:00:00
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'b7d2f4a9c6e1'
down_revision: Union[str, None] = 'f1a6d3c8e5b7'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLES = ("gstr2b_imports", "gstr2b_documents", "supplier_bills", "itc_documents", "itc_entries", "itc_matches")
_O, _D = "gst_options", "gst_documents"
_OLD_KEYS = ("register", "metal_two_supply", "reverse_charge", "job_work", "cash_limit", "metal_invoice_hsn")
_NEW_KEYS = ("rcm_rent", "rcm_transport", "rcm_advocate", "rcm_security", "match_tolerance", "annual_return",
             "interest_method", "reversal_interest", "note_table", "late_interest", "late_fee_day", "late_fee_nil_day",
             "late_fee_cap")
_OLD_SOURCE = ("(CASE WHEN sale_id IS NULL THEN 0 ELSE 1 END) + (CASE WHEN dealer_transaction_id IS NULL THEN 0 ELSE 1 END) + "
               "(CASE WHEN purchase_id IS NULL THEN 0 ELSE 1 END) = 1")
_NEW_SOURCE = ("(CASE WHEN sale_id IS NULL THEN 0 ELSE 1 END) + (CASE WHEN dealer_transaction_id IS NULL THEN 0 ELSE 1 END) + "
               "(CASE WHEN purchase_id IS NULL THEN 0 ELSE 1 END) + (CASE WHEN supplier_bill_id IS NULL THEN 0 ELSE 1 END) = 1")
_OLD_PARTY, _NEW_PARTY = "party_type IN ('customer', 'dealer')", "party_type IN ('customer', 'dealer', 'supplier')"


# ------------------------------------------------------------------ what the database refuses (a frozen copy)
def changed(*columns: str) -> str:
    return " OR ".join(f"CAST(OLD.{c} AS TEXT) {{ne}} CAST(NEW.{c} AS TEXT)" for c in columns)


_ENTRY_FIXED = ("document_id", "kind", "period", "entry_date", "from_state", "to_state", "cause", "cgst", "sgst", "igst",
                "credit_note_id", "reason", "calculation", "interest_proposed", "reverses_id", "created_at", "created_by")
_ENTRY_OPEN = ("status", "report_table", "interest", "filing_id")
_MATCH_FIXED = ("gstr2b_document_id", "itc_document_id", "decision", "result", "automatic", "diff_taxable", "diff_cgst",
                "diff_sgst", "diff_igst", "reason", "created_at", "created_by")
_IMPORT_FIXED = ("period", "version", "sha256", "file_key", "format", "layout", "parts", "generated_on", "document_count",
                 "totals", "created_at", "created_by")

REFUSED_UPDATES: tuple[tuple[str, str, str | None, str], ...] = (
    ("itc_entries", "fixed", changed(*_ENTRY_FIXED) + " OR (OLD.status <> 'planned' AND (" + changed(*_ENTRY_OPEN) + "))",
     "An entry of the credit register cannot be changed: add a new one"),
    ("itc_documents", "source_fixed", changed("purchase_id", "dealer_transaction_id", "supplier_bill_id", "credit_note_id",
                                              "before_erp", "created_at", "created_by"),
     "The source of a credit register row cannot be changed"),
    ("gstr2b_documents", "no_update", None, "A GSTR-2B line cannot be changed"),
    ("gstr2b_imports", "fixed", changed(*_IMPORT_FIXED) + " OR (OLD.status = 'superseded' AND NEW.status <> 'superseded')",
     "An uploaded GSTR-2B cannot be changed: upload the newer file"),
    ("itc_matches", "fixed", changed(*_MATCH_FIXED) + " OR OLD.status = 'undone'",
     "A matching decision cannot be changed: undo it and decide again"),
    ("gst_documents", "bill_fixed", changed("supplier_bill_id"), "An issued tax document cannot be changed"),
)
NO_DELETE = ("itc_entries", "itc_documents", "gstr2b_documents", "gstr2b_imports", "itc_matches", "supplier_bills")
LOOKUPS: tuple[tuple[str, str, str, str, str], ...] = (
    # A movement planned for a month whose GSTR-3B is recorded would never be reported.
    ("itc_entries", "month_open", "INSERT",
     "NEW.status = 'planned' AND EXISTS (SELECT 1 FROM gst_periods p WHERE p.period = NEW.period AND p.status = 'gstr3b_filed')",
     "The GSTR-3B of this month is already filed"),
)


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


def _keys(keys: tuple[str, ...]) -> str:
    return "option_key IN (" + ", ".join(f"'{k}'" for k in keys) + ")"


def _content(table: str, columns: list[str]) -> tuple:
    """Every row of a table, as text, in the order of its ids."""
    cols = ", ".join(f"CAST({c} AS TEXT)" for c in columns)
    return tuple(op.get_bind().exec_driver_sql(f"SELECT {cols} FROM {table} ORDER BY id").fetchall())


def _columns(table: str) -> list[str]:
    return [c["name"] for c in sa.inspect(op.get_bind()).get_columns(table)]


def _same(table: str, columns: list[str], before: tuple) -> None:
    if _content(table, columns) != before:
        raise RuntimeError(f"Stopped: the records of {table} are not the same after the change. Nothing is kept: "
                           "the database is still at the revision before.")


def _held_triggers() -> list[str]:
    """SQLite rebuilds a table to change its rules, which drops its triggers and trips over those of other tables that
    read it. They are taken out as they are and put back unchanged. PostgreSQL needs none of this."""
    if op.get_bind().dialect.name != "sqlite":
        return []
    rows = op.get_bind().exec_driver_sql("SELECT name, sql FROM sqlite_master WHERE type = 'trigger' AND "
                                         "sql LIKE '%gst_documents%' ORDER BY name").fetchall()
    for name, _ in rows:
        op.get_bind().exec_driver_sql(f"DROP TRIGGER {name}")
    return [sql for _, sql in rows]


def _rules(batch_op, table: str, **checks: str) -> None:
    for name, sql in checks.items():
        batch_op.drop_constraint(batch_op.f(f"ck_{table}_{name}"), type_="check")
        batch_op.create_check_constraint(name, sql)


def upgrade() -> None:
    op.create_table('gstr2b_imports',
        sa.Column('period', sa.String(length=7), nullable=False),
        sa.Column('version', sa.Integer(), nullable=False),
        sa.Column('sha256', sa.String(length=64), nullable=False),
        sa.Column('file_key', sa.String(length=255), nullable=False),
        sa.Column('format', sa.String(length=10), server_default='json', nullable=False),
        sa.Column('layout', sa.String(length=10), server_default='', nullable=False),
        sa.Column('parts', sa.Integer(), server_default='1', nullable=False),
        sa.Column('generated_on', sa.Date(), nullable=True),
        sa.Column('document_count', sa.Integer(), nullable=False),
        sa.Column('totals', sa.JSON(), nullable=False),
        sa.Column('status', sa.String(length=10), server_default='current', nullable=False),
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('(CURRENT_TIMESTAMP)'),
            nullable=False),
        sa.Column('created_by', sa.Integer(), nullable=False),
        sa.CheckConstraint("status IN ('current', 'superseded')", name=op.f('ck_gstr2b_imports_status_valid')),
        sa.CheckConstraint('length(period) = 7', name=op.f('ck_gstr2b_imports_period_length')),
        sa.CheckConstraint('length(sha256) = 64', name=op.f('ck_gstr2b_imports_hash_length')),
        sa.CheckConstraint('version >= 1 AND parts >= 1 AND document_count >= 0',
            name=op.f('ck_gstr2b_imports_counts_valid')),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_gstr2b_imports')),
        sa.UniqueConstraint('period', 'version', name=op.f('uq_gstr2b_imports_period')),
        sa.UniqueConstraint('sha256', name=op.f('uq_gstr2b_imports_sha256'))
    )
    op.create_index('ux_gstr2b_imports_current', 'gstr2b_imports', ['period'], unique=True,
        sqlite_where=sa.text("status = 'current'"), postgresql_where=sa.text("status = 'current'"))

    op.create_table('gstr2b_documents',
        sa.Column('import_id', sa.Integer(), nullable=False),
        sa.Column('line_no', sa.Integer(), nullable=False),
        sa.Column('section', sa.String(length=10), nullable=False),
        sa.Column('list', sa.String(length=12), nullable=False),
        sa.Column('doc_type', sa.String(length=3), nullable=False),
        sa.Column('supplier_gstin', sa.String(length=15), nullable=False),
        sa.Column('supplier_name', sa.String(length=200), server_default='', nullable=False),
        sa.Column('doc_no', sa.String(length=60), nullable=False),
        sa.Column('doc_key', sa.String(length=60), nullable=False),
        sa.Column('doc_date', sa.Date(), nullable=False),
        sa.Column('value', sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column('place_of_supply', sa.String(length=2), server_default='', nullable=False),
        sa.Column('reverse_charge', sa.Boolean(), server_default=sa.text('0'), nullable=False),
        sa.Column('taxable', sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column('cgst', sa.Numeric(precision=14, scale=2), server_default='0', nullable=False),
        sa.Column('sgst', sa.Numeric(precision=14, scale=2), server_default='0', nullable=False),
        sa.Column('igst', sa.Numeric(precision=14, scale=2), server_default='0', nullable=False),
        sa.Column('cess', sa.Numeric(precision=14, scale=2), server_default='0', nullable=False),
        sa.Column('reason_code', sa.String(length=10), server_default='', nullable=False),
        sa.Column('original_no', sa.String(length=60), server_default='', nullable=False),
        sa.Column('original_date', sa.Date(), nullable=True),
        sa.Column('supplier_filed_on', sa.Date(), nullable=True),
        sa.Column('supplier_period', sa.String(length=7), server_default='', nullable=False),
        sa.Column('portal_action', sa.String(length=10), server_default='', nullable=False),
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.CheckConstraint("doc_type IN ('INV', 'CN', 'DN')", name=op.f('ck_gstr2b_documents_doc_type_valid')),
        sa.CheckConstraint("list IN ('available', 'unavailable', 'rejected', 'reversed')",
            name=op.f('ck_gstr2b_documents_list_valid')),
        sa.CheckConstraint('taxable >= 0 AND value >= 0 AND cess >= 0 AND cgst >= 0 AND sgst >= 0 AND igst >= 0',
            name=op.f('ck_gstr2b_documents_amounts_not_negative')),
        sa.ForeignKeyConstraint(['import_id'], ['gstr2b_imports.id'],
            name=op.f('fk_gstr2b_documents_import_id_gstr2b_imports')),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_gstr2b_documents')),
        sa.UniqueConstraint('import_id', 'line_no', name=op.f('uq_gstr2b_documents_import_id'))
    )
    op.create_index('ix_gstr2b_documents_supplier', 'gstr2b_documents', ['supplier_gstin', 'doc_key'])

    op.create_table('supplier_bills',
        sa.Column('kind', sa.String(length=8), nullable=False),
        sa.Column('expense_id', sa.Integer(), nullable=True),
        sa.Column('acquisition_id', sa.Integer(), nullable=True),
        sa.Column('version', sa.Integer(), server_default='1', nullable=False),
        sa.Column('supplier_name', sa.String(length=200), nullable=False),
        sa.Column('supplier_gstin', sa.String(length=15), server_default='', nullable=False),
        sa.Column('state_code', sa.String(length=2), server_default='', nullable=False),
        sa.Column('invoice_no', sa.String(length=60), nullable=False),
        sa.Column('invoice_date', sa.Date(), nullable=False),
        sa.Column('fy', sa.String(length=4), nullable=False),
        sa.Column('hsn_code', sa.String(length=8), server_default='', nullable=False),
        sa.Column('taxable', sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column('rate', sa.Numeric(precision=6, scale=3), nullable=False),
        sa.Column('cgst', sa.Numeric(precision=14, scale=2), server_default='0', nullable=False),
        sa.Column('sgst', sa.Numeric(precision=14, scale=2), server_default='0', nullable=False),
        sa.Column('igst', sa.Numeric(precision=14, scale=2), server_default='0', nullable=False),
        sa.Column('round_off', sa.Numeric(precision=14, scale=2), server_default='0', nullable=False),
        sa.Column('total', sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column('claim', sa.String(length=4), nullable=False),
        sa.Column('claim_cgst', sa.Numeric(precision=14, scale=2), server_default='0', nullable=False),
        sa.Column('claim_sgst', sa.Numeric(precision=14, scale=2), server_default='0', nullable=False),
        sa.Column('claim_igst', sa.Numeric(precision=14, scale=2), server_default='0', nullable=False),
        sa.Column('reason', sa.Text(), server_default='', nullable=False),
        sa.Column('reverse_charge_case', sa.String(length=20), server_default='', nullable=False),
        sa.Column('received_on', sa.Date(), nullable=True),
        sa.Column('time_of_supply', sa.Date(), nullable=True),
        sa.Column('time_rule', sa.String(length=20), server_default='', nullable=False),
        sa.Column('paid_on', sa.Date(), nullable=True),
        sa.Column('status', sa.String(length=10), server_default='active', nullable=False),
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('(CURRENT_TIMESTAMP)'),
            nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('(CURRENT_TIMESTAMP)'),
            nullable=False),
        sa.Column('created_by', sa.Integer(), nullable=True),
        sa.Column('updated_by', sa.Integer(), nullable=True),
        sa.CheckConstraint("(kind = 'expense') = (expense_id IS NOT NULL) AND (kind = 'order') = (acquisition_id "
                           "IS NOT NULL)", name=op.f('ck_supplier_bills_source_matches_kind')),
        sa.CheckConstraint("(reverse_charge_case = '') = (time_of_supply IS NULL)",
            name=op.f('ck_supplier_bills_reverse_charge_dated')),
        sa.CheckConstraint("claim IN ('yes', 'no', 'part')", name=op.f('ck_supplier_bills_claim_valid')),
        sa.CheckConstraint("kind IN ('expense', 'order', 'stock')", name=op.f('ck_supplier_bills_kind_valid')),
        sa.CheckConstraint("status IN ('active', 'cancelled')", name=op.f('ck_supplier_bills_status_valid')),
        sa.CheckConstraint("trim(supplier_name) <> '' AND trim(invoice_no) <> ''",
            name=op.f('ck_supplier_bills_supplier_given')),
        sa.CheckConstraint('cgst = sgst AND (igst = 0 OR cgst = 0)', name=op.f('ck_supplier_bills_tax_matches_supply')),
        sa.CheckConstraint("claim_cgst >= 0 AND claim_sgst >= 0 AND claim_igst >= 0 AND claim_cgst <= cgst AND "
                           "claim_sgst <= sgst AND claim_igst <= igst",
            name=op.f('ck_supplier_bills_claim_within_tax')),
        sa.CheckConstraint('round_off >= -1 AND round_off <= 1', name=op.f('ck_supplier_bills_round_off_small')),
        sa.CheckConstraint("taxable >= 0 AND total >= 0 AND rate >= 0 AND rate <= 100 AND cgst >= 0 AND sgst >= 0 "
                           "AND igst >= 0", name=op.f('ck_supplier_bills_amounts_not_negative')),
        sa.ForeignKeyConstraint(['acquisition_id'], ['product_order_acquisitions.id'],
            name=op.f('fk_supplier_bills_acquisition_id_product_order_acquisitions')),
        sa.ForeignKeyConstraint(['expense_id'], ['expenses.id'], name=op.f('fk_supplier_bills_expense_id_expenses')),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_supplier_bills'))
    )
    op.create_index('ux_supplier_bills_acquisition', 'supplier_bills', ['acquisition_id'], unique=True,
        sqlite_where=sa.text("status = 'active'"), postgresql_where=sa.text("status = 'active'"))
    op.create_index('ux_supplier_bills_expense', 'supplier_bills', ['expense_id'], unique=True,
        sqlite_where=sa.text("status = 'active'"), postgresql_where=sa.text("status = 'active'"))

    op.create_index("ux_supplier_bills_invoice", "supplier_bills", ["supplier_gstin", sa.text("lower(invoice_no)"), "fy"],
                    unique=True, sqlite_where=sa.text("status = 'active' AND supplier_gstin <> ''"),
                    postgresql_where=sa.text("status = 'active' AND supplier_gstin <> ''"))

    op.create_table('itc_documents',
        sa.Column('purchase_id', sa.Integer(), nullable=True),
        sa.Column('dealer_transaction_id', sa.Integer(), nullable=True),
        sa.Column('supplier_bill_id', sa.Integer(), nullable=True),
        sa.Column('credit_note_id', sa.Integer(), nullable=True),
        sa.Column('dealer_id', sa.Integer(), nullable=True),
        sa.Column('doc_type', sa.String(length=3), nullable=False),
        sa.Column('source_ref', sa.String(length=40), server_default='', nullable=False),
        sa.Column('entry_date', sa.Date(), nullable=False),
        sa.Column('supplier_gstin', sa.String(length=15), server_default='', nullable=False),
        sa.Column('supplier_name', sa.String(length=200), nullable=False),
        sa.Column('supplier_type', sa.String(length=20), server_default='', nullable=False),
        sa.Column('doc_no', sa.String(length=60), server_default='', nullable=False),
        sa.Column('doc_key', sa.String(length=60), server_default='', nullable=False),
        sa.Column('doc_date', sa.Date(), nullable=True),
        sa.Column('fy', sa.String(length=4), server_default='', nullable=False),
        sa.Column('route', sa.String(length=15), server_default='other', nullable=False),
        sa.Column('taxable', sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column('cgst', sa.Numeric(precision=14, scale=2), server_default='0', nullable=False),
        sa.Column('sgst', sa.Numeric(precision=14, scale=2), server_default='0', nullable=False),
        sa.Column('igst', sa.Numeric(precision=14, scale=2), server_default='0', nullable=False),
        sa.Column('last_day_180', sa.Date(), nullable=True),
        sa.Column('claim_limit', sa.Date(), nullable=True),
        sa.Column('liability_period', sa.String(length=7), nullable=True),
        sa.Column('before_erp', sa.Boolean(), server_default=sa.text('0'), nullable=False),
        sa.Column('status', sa.String(length=10), server_default='active', nullable=False),
        sa.Column('version', sa.Integer(), server_default='1', nullable=False),
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('(CURRENT_TIMESTAMP)'),
            nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('(CURRENT_TIMESTAMP)'),
            nullable=False),
        sa.Column('created_by', sa.Integer(), nullable=True),
        sa.Column('updated_by', sa.Integer(), nullable=True),
        sa.CheckConstraint("doc_type IN ('INV', 'CN', 'DN')", name=op.f('ck_itc_documents_doc_type_valid')),
        sa.CheckConstraint("route IN ('other', 'reverse_charge')", name=op.f('ck_itc_documents_route_valid')),
        sa.CheckConstraint("status IN ('active', 'cancelled')", name=op.f('ck_itc_documents_status_valid')),
        sa.CheckConstraint("(CASE WHEN purchase_id IS NULL THEN 0 ELSE 1 END) + (CASE WHEN dealer_transaction_id "
                           "IS NULL THEN 0 ELSE 1 END) + (CASE WHEN supplier_bill_id IS NULL THEN 0 ELSE 1 END) + "
                           "(CASE WHEN credit_note_id IS NULL THEN 0 ELSE 1 END) = 1",
            name=op.f('ck_itc_documents_one_source')),
        sa.CheckConstraint('taxable >= 0 AND cgst >= 0 AND sgst >= 0 AND igst >= 0',
            name=op.f('ck_itc_documents_amounts_not_negative')),
        sa.CheckConstraint('version >= 1', name=op.f('ck_itc_documents_version_positive')),
        sa.ForeignKeyConstraint(['credit_note_id'], ['purchase_return_credit_notes.id'],
            name=op.f('fk_itc_documents_credit_note_id_purchase_return_credit_notes')),
        sa.ForeignKeyConstraint(['dealer_id'], ['dealers.id'], name=op.f('fk_itc_documents_dealer_id_dealers')),
        sa.ForeignKeyConstraint(['dealer_transaction_id'], ['dealer_transactions.id'],
            name=op.f('fk_itc_documents_dealer_transaction_id_dealer_transactions')),
        sa.ForeignKeyConstraint(['purchase_id'], ['purchases.id'], name=op.f('fk_itc_documents_purchase_id_purchases')),
        sa.ForeignKeyConstraint(['supplier_bill_id'], ['supplier_bills.id'],
            name=op.f('fk_itc_documents_supplier_bill_id_supplier_bills')),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_itc_documents'))
    )
    op.create_index('ix_itc_documents_claim_limit', 'itc_documents', ['claim_limit'])
    op.create_index('ix_itc_documents_last_day_180', 'itc_documents', ['last_day_180'])
    op.create_index('ix_itc_documents_supplier', 'itc_documents', ['supplier_gstin', 'doc_key'])
    op.create_index('ux_itc_documents_credit_note_id', 'itc_documents', ['credit_note_id'], unique=True,
        sqlite_where=sa.text("status = 'active'"), postgresql_where=sa.text("status = 'active'"))
    op.create_index('ux_itc_documents_dealer_transaction_id', 'itc_documents', ['dealer_transaction_id'], unique=True,
        sqlite_where=sa.text("status = 'active'"), postgresql_where=sa.text("status = 'active'"))
    op.create_index('ux_itc_documents_purchase_id', 'itc_documents', ['purchase_id'], unique=True,
        sqlite_where=sa.text("status = 'active'"), postgresql_where=sa.text("status = 'active'"))
    op.create_index('ux_itc_documents_supplier_bill_id', 'itc_documents', ['supplier_bill_id'], unique=True,
        sqlite_where=sa.text("status = 'active'"), postgresql_where=sa.text("status = 'active'"))

    op.create_table('itc_entries',
        sa.Column('document_id', sa.Integer(), nullable=False),
        sa.Column('kind', sa.String(length=6), server_default='move', nullable=False),
        sa.Column('period', sa.String(length=7), nullable=False),
        sa.Column('entry_date', sa.Date(), nullable=False),
        sa.Column('from_state', sa.String(length=20), nullable=True),
        sa.Column('to_state', sa.String(length=20), nullable=False),
        sa.Column('cause', sa.String(length=20), nullable=False),
        sa.Column('cgst', sa.Numeric(precision=14, scale=2), server_default='0', nullable=False),
        sa.Column('sgst', sa.Numeric(precision=14, scale=2), server_default='0', nullable=False),
        sa.Column('igst', sa.Numeric(precision=14, scale=2), server_default='0', nullable=False),
        sa.Column('credit_note_id', sa.Integer(), nullable=True),
        sa.Column('report_table', sa.String(length=10), nullable=True),
        sa.Column('reason', sa.Text(), server_default='', nullable=False),
        sa.Column('calculation', sa.JSON(), nullable=True),
        sa.Column('interest_proposed', sa.Numeric(precision=14, scale=2), nullable=True),
        sa.Column('interest', sa.Numeric(precision=14, scale=2), nullable=True),
        sa.Column('filing_id', sa.Integer(), nullable=True),
        sa.Column('reverses_id', sa.Integer(), nullable=True),
        sa.Column('status', sa.String(length=10), server_default='posted', nullable=False),
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('(CURRENT_TIMESTAMP)'),
            nullable=False),
        sa.Column('created_by', sa.Integer(), nullable=False),
        sa.CheckConstraint("(kind = 'move' AND cgst + sgst + igst > 0 AND (from_state IS NULL OR from_state <> "
                           "to_state)) OR (kind = 'reason' AND from_state IS NULL AND to_state = "
                           "'temporarily_reversed')", name=op.f('ck_itc_entries_kind_complete')),
        sa.CheckConstraint("cause IN ('recorded', 'amended', 'confirmed', 'filed', 'unpaid_180', "
                           "'supplier_not_filed', 'not_received', 'mistake', 'cured', 'credit_note', "
                           "'correction', 'gift', 'personal', 'time_limit', 'place_of_supply', 'blocked_by_law', "
                           "'on_the_bill')", name=op.f('ck_itc_entries_cause_valid')),
        sa.CheckConstraint("filing_id IS NULL OR status = 'posted'", name=op.f('ck_itc_entries_filed_when_posted')),
        sa.CheckConstraint("from_state IN ('pending', 'eligible', 'claimed', 'blocked', 'temporarily_reversed', "
                           "'permanently_reversed', 'reduced', 'removed')",
            name=op.f('ck_itc_entries_from_state_valid')),
        sa.CheckConstraint("kind IN ('move', 'reason')", name=op.f('ck_itc_entries_kind_valid')),
        sa.CheckConstraint("status IN ('planned', 'posted', 'withdrawn')", name=op.f('ck_itc_entries_status_valid')),
        sa.CheckConstraint("to_state IN ('pending', 'eligible', 'claimed', 'blocked', 'temporarily_reversed', "
                           "'permanently_reversed', 'reduced', 'removed')",
            name=op.f('ck_itc_entries_to_state_valid')),
        sa.CheckConstraint("(interest IS NULL OR interest >= 0) AND (interest_proposed IS NULL OR "
                           "interest_proposed >= 0)", name=op.f('ck_itc_entries_interest_not_negative')),
        sa.CheckConstraint('cgst >= 0 AND sgst >= 0 AND igst >= 0', name=op.f('ck_itc_entries_amounts_not_negative')),
        sa.CheckConstraint('length(period) = 7', name=op.f('ck_itc_entries_period_length')),
        sa.ForeignKeyConstraint(['credit_note_id'], ['purchase_return_credit_notes.id'],
            name=op.f('fk_itc_entries_credit_note_id_purchase_return_credit_notes')),
        sa.ForeignKeyConstraint(['document_id'], ['itc_documents.id'],
            name=op.f('fk_itc_entries_document_id_itc_documents')),
        sa.ForeignKeyConstraint(['filing_id'], ['gst_period_filings.id'],
            name=op.f('fk_itc_entries_filing_id_gst_period_filings')),
        sa.ForeignKeyConstraint(['reverses_id'], ['itc_entries.id'],
            name=op.f('fk_itc_entries_reverses_id_itc_entries')),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_itc_entries'))
    )
    op.create_index('ix_itc_entries_document_id', 'itc_entries', ['document_id'])
    op.create_index('ix_itc_entries_period', 'itc_entries', ['period', 'status'])
    op.create_index('ux_itc_entries_credit_note', 'itc_entries',
        ['credit_note_id', 'document_id', 'from_state', 'to_state'], unique=True,
        sqlite_where=sa.text("status <> 'withdrawn' AND credit_note_id IS NOT NULL"),
        postgresql_where=sa.text("status <> 'withdrawn' AND credit_note_id IS NOT NULL"))
    op.create_index('ux_itc_entries_reverses', 'itc_entries', ['reverses_id'], unique=True,
        sqlite_where=sa.text("status <> 'withdrawn' AND reverses_id IS NOT NULL"),
        postgresql_where=sa.text("status <> 'withdrawn' AND reverses_id IS NOT NULL"))

    op.create_table('itc_matches',
        sa.Column('gstr2b_document_id', sa.Integer(), nullable=False),
        sa.Column('itc_document_id', sa.Integer(), nullable=True),
        sa.Column('decision', sa.String(length=10), nullable=False),
        sa.Column('result', sa.String(length=12), server_default='', nullable=False),
        sa.Column('automatic', sa.Boolean(), server_default=sa.text('0'), nullable=False),
        sa.Column('diff_taxable', sa.Numeric(precision=14, scale=2), server_default='0', nullable=False),
        sa.Column('diff_cgst', sa.Numeric(precision=14, scale=2), server_default='0', nullable=False),
        sa.Column('diff_sgst', sa.Numeric(precision=14, scale=2), server_default='0', nullable=False),
        sa.Column('diff_igst', sa.Numeric(precision=14, scale=2), server_default='0', nullable=False),
        sa.Column('reason', sa.Text(), server_default='', nullable=False),
        sa.Column('status', sa.String(length=10), server_default='active', nullable=False),
        sa.Column('undone_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('undone_by', sa.Integer(), nullable=True),
        sa.Column('undo_reason', sa.Text(), server_default='', nullable=False),
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('(CURRENT_TIMESTAMP)'),
            nullable=False),
        sa.Column('created_by', sa.Integer(), nullable=False),
        sa.CheckConstraint("(decision = 'linked') = (itc_document_id IS NOT NULL)",
            name=op.f('ck_itc_matches_linked_to_document')),
        sa.CheckConstraint("(status = 'undone') = (undone_at IS NOT NULL)",
            name=op.f('ck_itc_matches_undone_when_undone')),
        sa.CheckConstraint("decision IN ('linked', 'not_ours', 'hold')", name=op.f('ck_itc_matches_decision_valid')),
        sa.CheckConstraint("result IN ('', 'exact', 'difference', 'probable', 'amended', 'later', 'duplicate')",
            name=op.f('ck_itc_matches_result_valid')),
        sa.CheckConstraint("status IN ('active', 'undone')", name=op.f('ck_itc_matches_status_valid')),
        sa.ForeignKeyConstraint(['gstr2b_document_id'], ['gstr2b_documents.id'],
            name=op.f('fk_itc_matches_gstr2b_document_id_gstr2b_documents')),
        sa.ForeignKeyConstraint(['itc_document_id'], ['itc_documents.id'],
            name=op.f('fk_itc_matches_itc_document_id_itc_documents')),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_itc_matches'))
    )
    op.create_index('ix_itc_matches_gstr2b_document_id', 'itc_matches', ['gstr2b_document_id'])
    op.create_index('ux_itc_matches_document', 'itc_matches', ['itc_document_id'], unique=True,
        sqlite_where=sa.text("status = 'active'"), postgresql_where=sa.text("status = 'active'"))
    op.create_index('ux_itc_matches_undecided', 'itc_matches', ['gstr2b_document_id'], unique=True,
        sqlite_where=sa.text("status = 'active' AND decision <> 'linked'"),
        postgresql_where=sa.text("status = 'active' AND decision <> 'linked'"))

    pg = op.get_bind().dialect.name == "postgresql"
    if pg:
        op.add_column("products", sa.Column("supplier_bill_id", sa.Integer(), nullable=True))
        op.create_foreign_key(op.f("fk_products_supplier_bill_id_supplier_bills"), "products", "supplier_bills",
                              ["supplier_bill_id"], ["id"])
    else:                                      # no rebuild of the largest table
        op.execute("ALTER TABLE products ADD COLUMN supplier_bill_id INTEGER CONSTRAINT "
                   "fk_products_supplier_bill_id_supplier_bills REFERENCES supplier_bills (id)")
    op.create_index(op.f("ix_products_supplier_bill_id"), "products", ["supplier_bill_id"])

    columns = _columns(_O)
    before = _content(_O, columns)
    with op.batch_alter_table(_O, schema=None) as batch_op:
        _rules(batch_op, _O, option_key_valid=_keys(_OLD_KEYS + _NEW_KEYS))
    _same(_O, columns, before)

    held = _held_triggers()
    columns = _columns(_D)
    before = _content(_D, columns)
    with op.batch_alter_table(_D, schema=None) as batch_op:
        batch_op.add_column(sa.Column("supplier_bill_id", sa.Integer(), nullable=True))
        batch_op.create_foreign_key(batch_op.f("fk_gst_documents_supplier_bill_id_supplier_bills"), "supplier_bills",
                                    ["supplier_bill_id"], ["id"])
        batch_op.create_unique_constraint("uq_gst_documents_bill_version", ["supplier_bill_id", "source_version", "doc_type"])
        _rules(batch_op, _D, one_source=_NEW_SOURCE, party_type_valid=_NEW_PARTY)
    _same(_D, columns, before)
    for sql in held:
        op.get_bind().exec_driver_sql(sql)

    for table in (*TABLES, _D):
        for statement in statements("postgresql" if pg else "sqlite", table, REFUSED_UPDATES, LOOKUPS, NO_DELETE):
            op.get_bind().exec_driver_sql(statement)


def _blockers() -> list[str]:
    """What the downgrade would lose. Reads only."""
    out = []
    for what, sql in (
            ("GST bill(s) of an expense, order or Non-Tag Entry", "SELECT count(*) FROM supplier_bills"),
            ("input credit record(s)", "SELECT count(*) FROM itc_documents"),
            ("uploaded GSTR-2B file(s)", "SELECT count(*) FROM gstr2b_imports"),
            ("GST setting(s) of this release",
             f"SELECT count(*) FROM gst_options WHERE NOT ({_keys(_OLD_KEYS)})")):
        if n := op.get_bind().exec_driver_sql(sql).scalar():
            out.append(f"{n} {what}")
    return out


def downgrade() -> None:
    if blockers := _blockers():
        raise RuntimeError(
            "Downgrade refused, nothing was changed. It would lose GST records entered since the release:\n  - "
            + "\n  - ".join(blockers)
            + f"\nRestore the backup taken before revision {revision} instead (owner approval).")
    pg = op.get_bind().dialect.name == "postgresql"
    op.get_bind().exec_driver_sql("DROP TRIGGER gst_documents_bill_fixed" + (" ON gst_documents" if pg else ""))
    held = _held_triggers()
    columns = [c for c in _columns(_D) if c != "supplier_bill_id"]
    before = _content(_D, columns)
    with op.batch_alter_table(_D, schema=None) as batch_op:
        _rules(batch_op, _D, one_source=_OLD_SOURCE, party_type_valid=_OLD_PARTY)
        batch_op.drop_constraint("uq_gst_documents_bill_version", type_="unique")
        batch_op.drop_constraint(batch_op.f("fk_gst_documents_supplier_bill_id_supplier_bills"), type_="foreignkey")
        batch_op.drop_column("supplier_bill_id")
    _same(_D, columns, before)
    for sql in held:
        op.get_bind().exec_driver_sql(sql)

    columns = _columns(_O)
    before = _content(_O, columns)
    with op.batch_alter_table(_O, schema=None) as batch_op:
        _rules(batch_op, _O, option_key_valid=_keys(_OLD_KEYS))
    _same(_O, columns, before)

    op.drop_index(op.f("ix_products_supplier_bill_id"), table_name="products")
    op.execute("ALTER TABLE products DROP COLUMN supplier_bill_id")
    for table in reversed(TABLES):
        op.drop_table(table)
    if pg:
        for table, name, *_ in LOOKUPS:
            op.execute(f"DROP FUNCTION {table}_{name}()")
