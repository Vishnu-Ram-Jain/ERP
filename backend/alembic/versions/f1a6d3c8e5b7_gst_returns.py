"""gst_returns: GST months, filed returns, corrections and notes on open points (GST Phase 1B, batch 3)

Owner approval 2026-12-26 (docs/proposals/GST_PHASE_1B.md section 4). Only four new, empty tables; no existing table is
altered and no row is read or written. The month table itself came with the first batch.

DOWNGRADE IS REFUSED, before anything changes, once any GST record of this release exists (of any of the three batches).

Revision ID: f1a6d3c8e5b7
Revises: e9b5c2d7f4a6
Create Date: 2026-12-26 15:00:00
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'f1a6d3c8e5b7'
down_revision: Union[str, None] = 'e9b5c2d7f4a6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLES = ("gst_exception_notes", "gst_period_filings", "gst_corrections", "gst_filing_documents")


# ------------------------------------------------------------------ what the database refuses (a frozen copy)
def changed(*columns: str) -> str:
    return " OR ".join(f"CAST(OLD.{c} AS TEXT) {{ne}} CAST(NEW.{c} AS TEXT)" for c in columns)


REFUSED_UPDATES: tuple[tuple[str, str, str | None, str], ...] = (
    ("gst_period_filings", "no_update", None, "A recorded GST return cannot be changed"),
    ("gst_filing_documents", "no_update", None, "The document list of a recorded GST return cannot be changed"),
    ("gst_exception_notes", "no_update", None, "A note on an open GST point cannot be changed: add a new one"),
    ("gst_corrections", "fixed",
     changed("kind", "period", "document_id", "sale_id", "filed_figures", "correct_figures", "route", "target_period",
             "reason", "accountant_reference", "created_at", "created_by")
     + " OR (OLD.status <> 'open' AND (" + changed("status", "filing_id") + "))",
     "A GST correction cannot be changed: withdraw it and enter a new one"),
)
NO_DELETE = ("gst_period_filings", "gst_filing_documents", "gst_exception_notes", "gst_corrections")
LOOKUPS: tuple[tuple[str, str, str, str, str], ...] = (
    ("gst_filing_documents", "own_month", "INSERT",
     "NOT EXISTS (SELECT 1 FROM gst_period_filings f JOIN gst_periods p ON p.id = f.period_id JOIN gst_documents d "
     "ON d.id = NEW.document_id WHERE f.id = NEW.filing_id AND d.reporting_period = p.period)",
     "This document belongs to another GST month"),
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


def upgrade() -> None:
    op.create_table(
        "gst_exception_notes",
        sa.Column("period", sa.String(7), nullable=False),
        sa.Column("code", sa.String(40), nullable=False),
        sa.Column("entity_type", sa.String(30), server_default="", nullable=False),
        sa.Column("entity_id", sa.Integer(), nullable=True),
        sa.Column("amount", sa.Numeric(14, 2), nullable=True),
        sa.Column("state", sa.String(20), nullable=False),
        sa.Column("note", sa.Text(), nullable=False),
        sa.Column("given_by", sa.String(120), server_default="", nullable=False),
        sa.Column("given_on", sa.Date(), nullable=True),
        sa.Column("reference", sa.String(200), server_default="", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False),
        sa.Column("created_by", sa.Integer(), nullable=False),
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.CheckConstraint("state = 'explained' OR (trim(given_by) <> '' AND given_on IS NOT NULL AND trim(reference) "
                           "<> '')",
                           name=op.f("ck_gst_exception_notes_position_complete")),
        sa.CheckConstraint("state IN ('explained', 'accountant_position')",
                           name=op.f("ck_gst_exception_notes_state_valid")),
        sa.CheckConstraint("trim(note) <> ''", name=op.f("ck_gst_exception_notes_note_given")),
        sa.CheckConstraint("length(period) = 7", name=op.f("ck_gst_exception_notes_period_length")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_gst_exception_notes"))
    )
    op.create_index("ix_gst_exception_notes_period", "gst_exception_notes", ["period", "code"])

    op.create_table(
        "gst_period_filings",
        sa.Column("period_id", sa.Integer(), nullable=False),
        sa.Column("form", sa.String(6), nullable=False),
        sa.Column("arn", sa.String(20), nullable=False),
        sa.Column("filed_on", sa.Date(), nullable=False),
        sa.Column("figures", sa.JSON(), nullable=False),
        sa.Column("portal_totals", sa.JSON(), nullable=False),
        sa.Column("open_exceptions", sa.JSON(), nullable=False),
        sa.Column("reason", sa.Text(), server_default="", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False),
        sa.Column("created_by", sa.Integer(), nullable=False),
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.CheckConstraint("form IN ('GSTR1', 'GSTR1A', 'GSTR3B')", name=op.f("ck_gst_period_filings_form_valid")),
        sa.CheckConstraint("trim(arn) <> ''", name=op.f("ck_gst_period_filings_arn_given")),
        sa.ForeignKeyConstraint(["period_id"], ["gst_periods.id"],
            name=op.f("fk_gst_period_filings_period_id_gst_periods")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_gst_period_filings")),
        sa.UniqueConstraint("period_id", "form", name=op.f("uq_gst_period_filings_period_id"))
    )

    op.create_table(
        "gst_corrections",
        sa.Column("kind", sa.String(12), nullable=False),
        sa.Column("period", sa.String(7), nullable=False),
        sa.Column("document_id", sa.Integer(), nullable=True),
        sa.Column("sale_id", sa.Integer(), nullable=True),
        sa.Column("filed_figures", sa.JSON(), nullable=False),
        sa.Column("correct_figures", sa.JSON(), nullable=False),
        sa.Column("route", sa.String(12), nullable=False),
        sa.Column("target_period", sa.String(7), nullable=False),
        sa.Column("status", sa.String(10), server_default="open", nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("accountant_reference", sa.String(200), server_default="", nullable=False),
        sa.Column("filing_id", sa.Integer(), nullable=True),
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False),
        sa.Column("created_by", sa.Integer(), nullable=True),
        sa.Column("updated_by", sa.Integer(), nullable=True),
        sa.CheckConstraint("(status = 'reported') = (filing_id IS NOT NULL)",
                           name=op.f("ck_gst_corrections_reported_in_a_filing")),
        sa.CheckConstraint("kind IN ('filed_wrong', 'missed_sale', 'tax_type')",
                           name=op.f("ck_gst_corrections_kind_valid")),
        sa.CheckConstraint("route IN ('gstr1a', 'later_gstr1', 'current', 'credit_note')",
                           name=op.f("ck_gst_corrections_route_valid")),
        sa.CheckConstraint("status IN ('open', 'reported', 'withdrawn')",
                           name=op.f("ck_gst_corrections_status_valid")),
        sa.CheckConstraint("trim(reason) <> ''", name=op.f("ck_gst_corrections_reason_given")),
        sa.CheckConstraint("document_id IS NOT NULL OR sale_id IS NOT NULL",
                           name=op.f("ck_gst_corrections_subject_given")),
        sa.CheckConstraint("length(period) = 7 AND length(target_period) = 7",
                           name=op.f("ck_gst_corrections_period_length")),
        sa.ForeignKeyConstraint(["document_id"], ["gst_documents.id"],
            name=op.f("fk_gst_corrections_document_id_gst_documents")),
        sa.ForeignKeyConstraint(["filing_id"], ["gst_period_filings.id"],
            name=op.f("fk_gst_corrections_filing_id_gst_period_filings")),
        sa.ForeignKeyConstraint(["sale_id"], ["sales.id"], name=op.f("fk_gst_corrections_sale_id_sales")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_gst_corrections"))
    )
    op.create_index("ix_gst_corrections_period", "gst_corrections", ["period"])
    op.create_index("ix_gst_corrections_target_period", "gst_corrections", ["target_period"])
    op.create_index("ux_gst_corrections_open", "gst_corrections", ["document_id"], unique=True,
        sqlite_where=sa.text("status = 'open' AND kind = 'filed_wrong'"),
        postgresql_where=sa.text("status = 'open' AND kind = 'filed_wrong'"))

    op.create_table(
        "gst_filing_documents",
        sa.Column("filing_id", sa.Integer(), nullable=False),
        sa.Column("document_id", sa.Integer(), nullable=False),
        sa.Column("family", sa.String(6), nullable=False),
        sa.Column("included", sa.Boolean(), nullable=False),
        sa.Column("return_table", sa.String(5), nullable=False),
        sa.Column("left_out_reason", sa.Text(), server_default="", nullable=False),
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.CheckConstraint("family IN ('GSTR1', 'GSTR3B')", name=op.f("ck_gst_filing_documents_family_valid")),
        sa.CheckConstraint("included OR trim(left_out_reason) <> ''",
                           name=op.f("ck_gst_filing_documents_left_out_reason_given")),
        sa.ForeignKeyConstraint(["document_id"], ["gst_documents.id"],
            name=op.f("fk_gst_filing_documents_document_id_gst_documents")),
        sa.ForeignKeyConstraint(["filing_id"], ["gst_period_filings.id"],
            name=op.f("fk_gst_filing_documents_filing_id_gst_period_filings")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_gst_filing_documents")),
        sa.UniqueConstraint("filing_id", "document_id", name=op.f("uq_gst_filing_documents_filing_id"))
    )
    op.create_index("ix_gst_filing_documents_document_id", "gst_filing_documents", ["document_id"])
    op.create_index("ux_gst_filing_documents_included", "gst_filing_documents", ["document_id", "family"], unique=True,
        sqlite_where=sa.text("included"), postgresql_where=sa.text("included"))

    dialect = "postgresql" if op.get_bind().dialect.name == "postgresql" else "sqlite"
    for table in TABLES:
        for statement in statements(dialect, table, REFUSED_UPDATES, LOOKUPS, NO_DELETE):
            op.get_bind().exec_driver_sql(statement)


def _blockers() -> list[str]:
    """What the downgrade would lose, in the whole release: its three batches belong together. Reads only."""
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
             "SELECT count(*) FROM dealer_transaction_allocations WHERE value_by_gst <> 0 OR gst_txn_id IS NOT NULL"),
            ("filed GST return(s)", "SELECT count(*) FROM gst_period_filings"),
            ("GST correction(s)", "SELECT count(*) FROM gst_corrections"),
            ("note(s) on an open GST point", "SELECT count(*) FROM gst_exception_notes")):
        if n := op.get_bind().exec_driver_sql(sql).scalar():
            out.append(f"{n} {what}")
    return out


def downgrade() -> None:
    if blockers := _blockers():
        raise RuntimeError(
            "Downgrade refused, nothing was changed. It would lose GST records entered since the release:\n  - "
            + "\n  - ".join(blockers)
            + f"\nRestore the backup taken before revision {revision} instead (owner approval).")
    for table in reversed(TABLES):
        op.drop_table(table)
    if op.get_bind().dialect.name == "postgresql":
        for table, name, *_ in LOOKUPS:
            op.execute(f"DROP FUNCTION {table}_{name}()")
