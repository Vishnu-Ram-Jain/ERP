"""gst_documents: tax documents, their numbers, GST months and options (GST Phase 1B, batch 1)

Owner approval 2026-12-26 (docs/proposals/GST_PHASE_1B.md section 4). Additive, and no table is rebuilt:

* new tables ``gst_options``, ``gst_periods``, ``gst_document_series``, ``gst_documents``, ``gst_document_lines``,
  ``gst_document_links`` and ``gst_document_details``, all empty;
* 7 new columns on ``sales`` for the delivery and the place of supply; existing bills stay as they are;
* triggers with which the database refuses to change or delete an issued document, to issue one in a filed month, to
  reopen a filed month and to lower a document number. They are here from the first document on (owner 2026-12-26).

No existing value is read or written, and no document is made for an earlier bill. Nothing changes in the application
until the Admin sets the start date of the GST register.

DOWNGRADE IS REFUSED, before anything changes, once any GST record of this release exists.

Revision ID: d6e3b9f2a5c1
Revises: c7f2a9e4d1b8
Create Date: 2026-12-26 12:20:00
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'd6e3b9f2a5c1'
down_revision: Union[str, None] = 'c7f2a9e4d1b8'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLES = ("gst_options", "gst_periods", "gst_document_series", "gst_documents", "gst_document_lines", "gst_document_links",
          "gst_document_details")
SALE_COLUMNS = (("buyer_state_code", "VARCHAR(2)"), ("delivery_mode", "VARCHAR(10)"),
                ("delivery_address", "TEXT NOT NULL DEFAULT ''"), ("delivery_state_code", "VARCHAR(2)"),
                ("supply_rule", "VARCHAR(20) NOT NULL DEFAULT ''"), ("supply_reason", "TEXT NOT NULL DEFAULT ''"),
                ("supply_date", "DATE"))


# ------------------------------------------------------------------ what the database refuses (a frozen copy)
def changed(*columns: str) -> str:
    return " OR ".join(f"CAST(OLD.{c} AS TEXT) {{ne}} CAST(NEW.{c} AS TEXT)" for c in columns)


_FILED_SQL = "('gstr1_filed', 'gstr3b_filed')"
_FIXED = ("doc_type", "doc_no", "revision_no", "fy", "statutory", "gst_effective", "document_date", "transaction_date",
          "supply_date", "reporting_period", "sale_id", "dealer_transaction_id", "purchase_id", "sale_event_id",
          "source_version", "party_type", "party_id", "party_name", "party_gstin", "party_address", "party_state_code",
          "delivery_mode", "delivery_address", "delivery_state_code", "place_of_supply", "supply", "supply_rule",
          "supply_reason", "reverse_charge", "taxable", "cgst", "sgst", "igst", "round_off", "total", "reason_code",
          "reason", "snapshot", "snapshot_sha256", "layout_version", "created_at", "created_by")

# (table, trigger name, WHEN condition or None for "every update", message)
REFUSED_UPDATES: tuple[tuple[str, str, str | None, str], ...] = (
    ("gst_documents", "fixed",
     changed(*_FIXED)
     + " OR (OLD.status <> NEW.status AND NOT (OLD.status = 'issued' AND NEW.status IN ('superseded', 'cancelled')))"
     + " OR ((" + changed("cancelled_at", "cancelled_by", "cancel_reason")
     + ") AND NOT (OLD.status = 'issued' AND NEW.status = 'cancelled'))"
     + " OR (OLD.sent_at IS NOT NULL AND (" + changed("sent_at", "sent_by") + "))",
     "An issued tax document cannot be changed"),
    ("gst_document_lines", "no_update", None, "A line of an issued tax document cannot be changed"),
    ("gst_document_links", "no_update", None, "A link of an issued tax document cannot be changed"),
    ("gst_document_details", "no_update", None, "Added customer details cannot be changed: add new ones"),
    ("gst_periods", "forward",
     "OLD.period <> NEW.period OR (OLD.status = 'gstr1_filed' AND NEW.status IN ('open', 'reviewed'))"
     " OR (OLD.status = 'gstr3b_filed' AND (" + changed("status", "version", "reviewed_at", "reviewed_by", "note") + "))",
     "A filed GST month cannot be reopened or changed"),
    ("gst_document_series", "forward", "NEW.last_no < OLD.last_no OR " + changed("doc_type", "fy"),
     "A document number is never used again"),
)
NO_DELETE = ("gst_documents", "gst_document_lines", "gst_document_links", "gst_document_details", "gst_periods",
             "gst_document_series")
# (table, trigger name, event, condition, message): conditions that read another table.
_NEW_IN_FILED = "EXISTS (SELECT 1 FROM gst_periods p WHERE p.period = NEW.reporting_period AND p.status IN " + _FILED_SQL + ")"
LOOKUPS: tuple[tuple[str, str, str, str, str], ...] = (
    ("gst_documents", "month_open", "INSERT", _NEW_IN_FILED, "The GST month of this document is already filed"),
    ("gst_documents", "month_open_change", "UPDATE", "OLD.status <> NEW.status AND " + _NEW_IN_FILED,
     "The GST month of this document is already filed"),
    ("gst_documents", "bill_number", "INSERT",
     "NEW.doc_type = 'INV' AND EXISTS (SELECT 1 FROM sales s WHERE s.bill_no = NEW.doc_no AND s.id <> NEW.sale_id)",
     "This number belongs to another bill"),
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
        "gst_document_series",
        sa.Column("doc_type", sa.String(3), nullable=False),
        sa.Column("fy", sa.String(4), nullable=False),
        sa.Column("last_no", sa.Integer(), server_default="0", nullable=False),
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False),
        sa.CheckConstraint("doc_type IN ('CN', 'DN', 'MI', 'PV', 'SI')",
                           name=op.f("ck_gst_document_series_doc_type_valid")),
        sa.CheckConstraint("last_no >= 0", name=op.f("ck_gst_document_series_last_no_not_negative")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_gst_document_series")),
        sa.UniqueConstraint("doc_type", "fy", name=op.f("uq_gst_document_series_doc_type"))
    )

    op.create_table(
        "gst_options",
        sa.Column("option_key", sa.String(30), nullable=False),
        sa.Column("value", sa.String(40), nullable=False),
        sa.Column("valid_from", sa.Date(), nullable=False),
        sa.Column("valid_to", sa.Date(), nullable=True),
        sa.Column("reason", sa.Text(), server_default="", nullable=False),
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False),
        sa.Column("created_by", sa.Integer(), nullable=True),
        sa.Column("updated_by", sa.Integer(), nullable=True),
        sa.CheckConstraint("option_key IN ('register', 'metal_two_supply', 'reverse_charge', 'job_work', "
                           "'cash_limit', 'metal_invoice_hsn')",
                           name=op.f("ck_gst_options_option_key_valid")),
        sa.CheckConstraint("valid_to IS NULL OR valid_to >= valid_from", name=op.f("ck_gst_options_dates_in_order")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_gst_options")),
        sa.UniqueConstraint("option_key", "valid_from", name=op.f("uq_gst_options_option_key"))
    )
    op.create_index("ux_gst_options_current", "gst_options", ["option_key"], unique=True,
        sqlite_where=sa.text("valid_to IS NULL"), postgresql_where=sa.text("valid_to IS NULL"))

    op.create_table(
        "gst_periods",
        sa.Column("period", sa.String(7), nullable=False),
        sa.Column("status", sa.String(12), server_default="open", nullable=False),
        sa.Column("version", sa.Integer(), server_default="1", nullable=False),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("reviewed_by", sa.Integer(), nullable=True),
        sa.Column("note", sa.Text(), server_default="", nullable=False),
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False),
        sa.Column("created_by", sa.Integer(), nullable=True),
        sa.Column("updated_by", sa.Integer(), nullable=True),
        sa.CheckConstraint("status IN ('open', 'reviewed', 'gstr1_filed', 'gstr3b_filed')",
                           name=op.f("ck_gst_periods_status_valid")),
        sa.CheckConstraint("length(period) = 7", name=op.f("ck_gst_periods_period_length")),
        sa.CheckConstraint("version >= 1", name=op.f("ck_gst_periods_version_positive")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_gst_periods")),
        sa.UniqueConstraint("period", name=op.f("uq_gst_periods_period"))
    )

    op.create_table(
        "gst_documents",
        sa.Column("doc_type", sa.String(3), nullable=False),
        sa.Column("doc_no", sa.String(16), nullable=False),
        sa.Column("revision_no", sa.Integer(), server_default="1", nullable=False),
        sa.Column("fy", sa.String(4), nullable=False),
        sa.Column("status", sa.String(12), server_default="issued", nullable=False),
        sa.Column("statutory", sa.Boolean(), nullable=False),
        sa.Column("gst_effective", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column("document_date", sa.Date(), nullable=False),
        sa.Column("transaction_date", sa.Date(), nullable=False),
        sa.Column("supply_date", sa.Date(), nullable=True),
        sa.Column("reporting_period", sa.String(7), nullable=True),
        sa.Column("sale_id", sa.Integer(), nullable=True),
        sa.Column("dealer_transaction_id", sa.Integer(), nullable=True),
        sa.Column("purchase_id", sa.Integer(), nullable=True),
        sa.Column("sale_event_id", sa.Integer(), nullable=True),
        sa.Column("source_version", sa.Integer(), server_default="1", nullable=False),
        sa.Column("party_type", sa.String(10), nullable=False),
        sa.Column("party_id", sa.Integer(), nullable=False),
        sa.Column("party_name", sa.String(200), nullable=False),
        sa.Column("party_gstin", sa.String(15), server_default="", nullable=False),
        sa.Column("party_address", sa.Text(), server_default="", nullable=False),
        sa.Column("party_state_code", sa.String(2), nullable=True),
        sa.Column("delivery_mode", sa.String(10), server_default="collected", nullable=False),
        sa.Column("delivery_address", sa.Text(), server_default="", nullable=False),
        sa.Column("delivery_state_code", sa.String(2), nullable=True),
        sa.Column("place_of_supply", sa.String(2), nullable=True),
        sa.Column("supply", sa.String(5), nullable=True),
        sa.Column("supply_rule", sa.String(20), server_default="", nullable=False),
        sa.Column("supply_reason", sa.Text(), server_default="", nullable=False),
        sa.Column("reverse_charge", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("taxable", sa.Numeric(14, 2), nullable=False),
        sa.Column("cgst", sa.Numeric(14, 2), nullable=False),
        sa.Column("sgst", sa.Numeric(14, 2), nullable=False),
        sa.Column("igst", sa.Numeric(14, 2), nullable=False),
        sa.Column("round_off", sa.Numeric(14, 2), server_default="0", nullable=False),
        sa.Column("total", sa.Numeric(14, 2), nullable=False),
        sa.Column("reason_code", sa.String(20), server_default="", nullable=False),
        sa.Column("reason", sa.Text(), server_default="", nullable=False),
        sa.Column("snapshot", sa.JSON(), nullable=False),
        sa.Column("snapshot_sha256", sa.String(64), nullable=False),
        sa.Column("layout_version", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False),
        sa.Column("created_by", sa.Integer(), nullable=False),
        sa.Column("cancelled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("cancelled_by", sa.Integer(), nullable=True),
        sa.Column("cancel_reason", sa.Text(), server_default="", nullable=False),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("sent_by", sa.Integer(), nullable=True),
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.CheckConstraint("(status = 'cancelled') = (cancelled_at IS NOT NULL)",
                           name=op.f("ck_gst_documents_cancelled_when_cancelled")),
        sa.CheckConstraint("(statutory AND reporting_period IS NOT NULL AND supply IS NOT NULL AND doc_type <> 'PV') "
                           "OR (NOT statutory AND doc_type = 'PV' AND reporting_period IS NULL)",
                           name=op.f("ck_gst_documents_statutory_complete")),
        sa.CheckConstraint("delivery_mode IN ('collected', 'delivered', 'courier')",
                           name=op.f("ck_gst_documents_delivery_mode_valid")),
        sa.CheckConstraint("doc_type IN ('INV', 'CN', 'DN', 'MI', 'SI', 'PV')",
                           name=op.f("ck_gst_documents_doc_type_valid")),
        sa.CheckConstraint("party_type IN ('customer', 'dealer')", name=op.f("ck_gst_documents_party_type_valid")),
        sa.CheckConstraint("status IN ('issued', 'superseded', 'cancelled')",
                           name=op.f("ck_gst_documents_status_valid")),
        sa.CheckConstraint("supply IS NULL OR (supply = 'intra' AND igst = 0) OR (supply = 'inter' AND cgst = 0 AND "
                           "sgst = 0)",
                           name=op.f("ck_gst_documents_tax_matches_supply")),
        sa.CheckConstraint("supply IS NULL OR supply IN ('intra', 'inter')",
                           name=op.f("ck_gst_documents_supply_valid")),
        sa.CheckConstraint("(CASE WHEN sale_id IS NULL THEN 0 ELSE 1 END) + (CASE WHEN dealer_transaction_id IS NULL "
                           "THEN 0 ELSE 1 END) + (CASE WHEN purchase_id IS NULL THEN 0 ELSE 1 END) = 1",
                           name=op.f("ck_gst_documents_one_source")),
        sa.CheckConstraint("length(snapshot_sha256) = 64", name=op.f("ck_gst_documents_hash_length")),
        sa.CheckConstraint("revision_no >= 1 AND source_version >= 1", name=op.f("ck_gst_documents_versions_positive")),
        sa.CheckConstraint("round_off >= -1 AND round_off <= 1", name=op.f("ck_gst_documents_round_off_small")),
        sa.CheckConstraint("sale_event_id IS NULL OR sale_id IS NOT NULL", name=op.f("ck_gst_documents_event_of_sale")),
        sa.CheckConstraint("taxable >= 0 AND cgst >= 0 AND sgst >= 0 AND igst >= 0 AND total >= 0",
                           name=op.f("ck_gst_documents_amounts_not_negative")),
        sa.ForeignKeyConstraint(["dealer_transaction_id"], ["dealer_transactions.id"],
            name=op.f("fk_gst_documents_dealer_transaction_id_dealer_transactions")),
        sa.ForeignKeyConstraint(["purchase_id"], ["purchases.id"], name=op.f("fk_gst_documents_purchase_id_purchases")),
        sa.ForeignKeyConstraint(["sale_event_id"], ["sale_events.id"],
            name=op.f("fk_gst_documents_sale_event_id_sale_events")),
        sa.ForeignKeyConstraint(["sale_id"], ["sales.id"], name=op.f("fk_gst_documents_sale_id_sales")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_gst_documents")),
        sa.UniqueConstraint("dealer_transaction_id", "source_version", "doc_type",
            name="uq_gst_documents_dealer_version"),
        sa.UniqueConstraint("doc_no", "revision_no", name=op.f("uq_gst_documents_doc_no")),
        sa.UniqueConstraint("purchase_id", "source_version", "doc_type", name="uq_gst_documents_purchase_version"),
        sa.UniqueConstraint("sale_event_id", "doc_type", "gst_effective", name="uq_gst_documents_sale_event")
    )
    op.create_index("ix_gst_documents_party", "gst_documents", ["party_type", "party_id"])
    op.create_index("ix_gst_documents_period", "gst_documents", ["reporting_period", "doc_type"])
    op.create_index("ix_gst_documents_sale_id", "gst_documents", ["sale_id"])
    op.create_index("ux_gst_documents_issued", "gst_documents", ["doc_no"], unique=True,
        sqlite_where=sa.text("status = 'issued'"), postgresql_where=sa.text("status = 'issued'"))

    op.create_table(
        "gst_document_details",
        sa.Column("document_id", sa.Integer(), nullable=False),
        sa.Column("party_address", sa.Text(), nullable=False),
        sa.Column("party_state_code", sa.String(2), nullable=False),
        sa.Column("previous_address", sa.Text(), server_default="", nullable=False),
        sa.Column("previous_state_code", sa.String(2), nullable=True),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False),
        sa.Column("created_by", sa.Integer(), nullable=False),
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.CheckConstraint("trim(party_address) <> '' AND trim(reason) <> '' AND length(party_state_code) = 2",
                           name=op.f("ck_gst_document_details_details_given")),
        sa.ForeignKeyConstraint(["document_id"], ["gst_documents.id"],
            name=op.f("fk_gst_document_details_document_id_gst_documents")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_gst_document_details"))
    )
    op.create_index("ix_gst_document_details_document_id", "gst_document_details", ["document_id"])

    op.create_table(
        "gst_document_lines",
        sa.Column("document_id", sa.Integer(), nullable=False),
        sa.Column("line_no", sa.Integer(), nullable=False),
        sa.Column("sale_item_id", sa.Integer(), nullable=True),
        sa.Column("original_line_id", sa.Integer(), nullable=True),
        sa.Column("description", sa.String(200), nullable=False),
        sa.Column("hsn_code", sa.String(8), nullable=False),
        sa.Column("unit_code", sa.String(10), nullable=False),
        sa.Column("quantity", sa.Numeric(12, 3), nullable=False),
        sa.Column("pcs", sa.Integer(), nullable=False),
        sa.Column("gross_wt", sa.Numeric(12, 3), nullable=True),
        sa.Column("net_wt", sa.Numeric(12, 3), nullable=True),
        sa.Column("purity", sa.Numeric(6, 3), nullable=True),
        sa.Column("tax_rate", sa.Numeric(6, 3), nullable=False),
        sa.Column("taxable", sa.Numeric(14, 2), nullable=False),
        sa.Column("cgst", sa.Numeric(14, 2), nullable=False),
        sa.Column("sgst", sa.Numeric(14, 2), nullable=False),
        sa.Column("igst", sa.Numeric(14, 2), nullable=False),
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.CheckConstraint("quantity >= 0 AND pcs >= 0 AND taxable >= 0 AND cgst >= 0 AND sgst >= 0 AND igst >= 0",
                           name=op.f("ck_gst_document_lines_amounts_not_negative")),
        sa.ForeignKeyConstraint(["document_id"], ["gst_documents.id"],
            name=op.f("fk_gst_document_lines_document_id_gst_documents")),
        sa.ForeignKeyConstraint(["original_line_id"], ["gst_document_lines.id"],
            name=op.f("fk_gst_document_lines_original_line_id_gst_document_lines")),
        sa.ForeignKeyConstraint(["sale_item_id"], ["sale_items.id"],
            name=op.f("fk_gst_document_lines_sale_item_id_sale_items")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_gst_document_lines")),
        sa.UniqueConstraint("document_id", "line_no", name=op.f("uq_gst_document_lines_document_id"))
    )
    op.create_index("ix_gst_document_lines_original_line_id", "gst_document_lines", ["original_line_id"])

    op.create_table(
        "gst_document_links",
        sa.Column("document_id", sa.Integer(), nullable=False),
        sa.Column("relation", sa.String(10), nullable=False),
        sa.Column("related_document_id", sa.Integer(), nullable=True),
        sa.Column("original_no", sa.String(60), server_default="", nullable=False),
        sa.Column("original_date", sa.Date(), nullable=True),
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.CheckConstraint("related_document_id IS NOT NULL OR original_no <> ''",
                           name=op.f("ck_gst_document_links_original_given")),
        sa.CheckConstraint("relation IN ('adjusts', 'added_to', 'replaces')",
                           name=op.f("ck_gst_document_links_relation_valid")),
        sa.ForeignKeyConstraint(["document_id"], ["gst_documents.id"],
            name=op.f("fk_gst_document_links_document_id_gst_documents")),
        sa.ForeignKeyConstraint(["related_document_id"], ["gst_documents.id"],
            name=op.f("fk_gst_document_links_related_document_id_gst_documents")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_gst_document_links")),
        sa.UniqueConstraint("document_id", "relation", "related_document_id", name="uq_gst_document_links_related")
    )
    op.create_index("ix_gst_document_links_related_document_id", "gst_document_links", ["related_document_id"])
    op.create_index("ux_gst_document_links_original", "gst_document_links", ["document_id", "relation", "original_no"],
        unique=True, sqlite_where=sa.text("related_document_id IS NULL"),
        postgresql_where=sa.text("related_document_id IS NULL"))

    # Plain ALTER TABLE: the bills are not rebuilt.
    for column, definition in SALE_COLUMNS:
        op.execute(f"ALTER TABLE sales ADD COLUMN {column} {definition}")

    dialect = op.get_bind().dialect.name
    for table in TABLES:
        for statement in statements(dialect, table, REFUSED_UPDATES, LOOKUPS, NO_DELETE):
            op.get_bind().exec_driver_sql(statement)


def _blockers() -> list[str]:
    """What the downgrade would lose. Reads only."""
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
             "supply_date IS NOT NULL")):
        if n := op.get_bind().execute(sa.text(sql)).scalar():
            out.append(f"{n} {what}")
    return out


def downgrade() -> None:
    if blockers := _blockers():
        raise RuntimeError(
            "Downgrade refused, nothing was changed. It would lose GST records entered since the release:\n  - "
            + "\n  - ".join(blockers)
            + f"\nRestore the backup taken before revision {revision} instead (owner approval).")
    for column, _ in reversed(SALE_COLUMNS):
        op.execute(f"ALTER TABLE sales DROP COLUMN {column}")
    for table in reversed(TABLES):
        op.drop_table(table)
    if op.get_bind().dialect.name == "postgresql":
        for table, name, *_ in LOOKUPS:
            op.execute(f"DROP FUNCTION {table}_{name}()")
        op.execute("DROP FUNCTION gst_refuse()")
