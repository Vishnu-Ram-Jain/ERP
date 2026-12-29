"""transfers and cash: goods and money on their way between branches, and the Cash Book (multi-branch, migration 3)

Owner approval 2026-12-28 (database design version 2, with S1 to S3). Additive:

* ``stock_transfers``, ``stock_transfer_lines``, ``stock_transfer_events``; ``cash_transfers``, ``cash_transfer_events``,
  ``cash_counts``, ``cash_book_entries``. What was sent, each step and each count can never be changed; nothing is deleted.
* ``products.tagged_branch_id``: the branch that tagged the piece, for present pieces the branch they are at. Never changes.
* New words in four lists: old silver in transit or lost, metal sent to or received from a branch, GST credit given back for
  lost goods and its place in the costs (with the loss it belongs to).

No amount, number, date or status of a record changes.

DOWNGRADE IS REFUSED once a transfer, a cash entry or a count exists, or anything is in transit or lost.

Revision ID: a3c9e5d1b7f4
Revises: d7f3b1a9c5e8
Create Date: 2026-12-28 18:00:00
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'a3c9e5d1b7f4'
down_revision: Union[str, None] = 'd7f3b1a9c5e8'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


NEW_TABLES = ("stock_transfers", "stock_transfer_lines", "stock_transfer_events", "cash_transfers", "cash_transfer_events",
              "cash_counts", "cash_book_entries")


def changed(*columns: str) -> str:
    return " OR ".join(f"CAST(OLD.{c} AS TEXT) {{ne}} CAST(NEW.{c} AS TEXT)" for c in columns)


REFUSED_UPDATES = (
    ("stock_transfers", "issued_fixed", f"OLD.transfer_no IS NOT NULL AND ({changed('transfer_no', 'transfer_date', 'from_branch_id', 'to_branch_id', 'challan', 'challan_sha256')})",
     "A dispatched transfer and its challan cannot be changed"),
    ("stock_transfer_lines", "sent_fixed", "OLD.status <> 'draft' AND (" + changed(
        "transfer_id", "line_no", "kind", "product_id", "purchase_item_id", "old_silver_item_id", "order_id", "tag_number", "item_name",
        "purchase_ref", "dealer_name", "sent_pcs", "sent_wt", "gross_wt", "net_wt", "pure_wt", "purity_pct", "hsn_code", "cost_as_sent",
        "challan_value") + ")", "What was dispatched cannot be changed"),
    ("stock_transfer_events", "no_update", None, "A step of a transfer cannot be changed"),
    ("cash_transfers", "sent_fixed", changed("transfer_no", "from_branch_id", "to_branch_id", "transfer_date", "amount", "method", "reference"),
     "A cash transfer cannot be changed after it was sent"),
    ("cash_transfer_events", "no_update", None, "A step of a cash transfer cannot be changed"),
    ("cash_counts", "no_update", None, "A cash count cannot be changed"),
    ("cash_book_entries", "only_reversed", "NOT (NEW.is_reversed AND NOT OLD.is_reversed) OR " + changed(
        "branch_id", "entry_date", "kind", "amount", "count_id", "reference", "reason", "reverses_id", "idempotency_key", "created_at",
        "created_by"), "A cash book entry cannot be changed. Reverse it and enter it again"),
    ("products", "tagged_branch_fixed", "OLD.tagged_branch_id IS NOT NULL AND (" + changed("tagged_branch_id") + ")",
     "The branch where a piece was tagged cannot be changed"),
)
LOOKUPS: tuple = ()
NO_DELETE = NEW_TABLES
TABLES = (*NEW_TABLES, "products")

_PLACES = "place IN ('piece', 'line', 'sold', 'gift', 'expense', 'metal', 'other'{lost})"
_PRODUCT = "(place IN ('piece', 'sold', 'gift')) = (product_id IS NOT NULL) AND "
_REST = ("(place = 'gift') = (gift_id IS NOT NULL) AND (place = 'line') = (purchase_item_id IS NOT NULL) AND "
         "(place = 'expense') = (expense_id IS NOT NULL)")
_CAUSES = ("cause IN ('recorded', 'amended', 'confirmed', 'filed', 'unpaid_180', 'supplier_not_filed', 'not_received', 'mistake', "
           "'cured', 'credit_note', 'correction', 'gift', 'personal', 'time_limit', 'place_of_supply', 'blocked_by_law', "
           "'on_the_bill'{lost})")
# table: [(check, before, after)]
CHECKS = {
    "old_silver_items": [("status_valid", "status IN ('received', 'cancelled', 'restocked', 'processing', 'processed')",
                          "status IN ('received', 'cancelled', 'restocked', 'processing', 'processed', 'in_transit', 'lost')")],
    "shop_metal_movements": [("source_valid", "source_type IN ('opening', 'adjustment', 'melting', 'dealer_transaction')",
                              "source_type IN ('opening', 'adjustment', 'melting', 'dealer_transaction', 'transfer_out', 'transfer_in')")],
    "itc_entries": [("cause_valid", _CAUSES.format(lost=""), _CAUSES.format(lost=", 'lost'"))],
    "gst_cost_entries": [("place_valid", _PLACES.format(lost=""), _PLACES.format(lost=", 'lost'")),
                         ("place_given", _PRODUCT + _REST, "(place = 'lost' OR " + _PRODUCT[:-5] + ") AND "
                          "(place = 'lost') = (transfer_event_id IS NOT NULL) AND " + _REST)],
    "products": [],
}
# table: (column, what present rows get, its rules)
COLUMNS = {
    "gst_cost_entries": ("transfer_event_id", "NULL", (
        "CONSTRAINT fk_gst_cost_entries_transfer_event_id_stock_transfer_events FOREIGN KEY(transfer_event_id) REFERENCES "
        "stock_transfer_events (id)",)),
    "products": ("tagged_branch_id", "branch_id", (
        "CONSTRAINT fk_products_tagged_branch_id_branches FOREIGN KEY(tagged_branch_id) REFERENCES branches (id)",
        "CONSTRAINT ck_products_tagged_branch_given CHECK (purchase_item_id IS NULL OR tagged_branch_id IS NOT NULL)")),
}


def _q(sql: str, **kw):
    return op.get_bind().execute(sa.text(sql), kw)


def _exec(sql: str) -> None:
    op.get_bind().exec_driver_sql(sql)


def _sqlite() -> bool:
    return op.get_bind().dialect.name == "sqlite"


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


def _rebuild(table: str, change, copied: dict[str, str]) -> None:
    """SQLite: the table again, from its own text after ``change``. ``copied``: column -> what its rows get."""
    sql = _q("SELECT sql FROM sqlite_master WHERE type = 'table' AND name = :t", t=table).scalar_one()
    indexes = [s for (s,) in _q("SELECT sql FROM sqlite_master WHERE type = 'index' AND tbl_name = :t AND sql IS NOT NULL "
                                "ORDER BY rowid", t=table)]
    before = _q(f"SELECT count(*) FROM {table}").scalar_one()
    head, body = sql.split("(", 1)
    _exec(f"CREATE TABLE _new_{table} ({change(body)}")
    _exec(f"INSERT INTO _new_{table} ({', '.join(copied)}) SELECT {', '.join(copied.values())} FROM {table} ORDER BY rowid")
    if _q(f"SELECT count(*) FROM _new_{table}").scalar_one() != before:
        raise RuntimeError(f"{table}: not every row was copied")
    _exec(f"DROP TABLE {table}")
    _exec(f"ALTER TABLE _new_{table} RENAME TO {table}")
    for s in indexes:
        _exec(s)


def _swap(body: str, old: str, new: str) -> str:
    if body.count(old) != 1:
        raise RuntimeError(f"Unexpected table definition: {old!r} is there {body.count(old)} times")
    return body.replace(old, new)


def _sqlite_triggers() -> list[str]:
    """Take every trigger away while tables are made again (a rename checks them all) and return them."""
    found = _q("SELECT name, sql FROM sqlite_master WHERE type = 'trigger' ORDER BY rowid").all()
    for name, _ in found:
        _exec(f"DROP TRIGGER {name}")
    return [sql for _, sql in found]


def _all_or_nothing() -> None:
    """SQLite applies each change of a table at once unless a transaction is open; PostgreSQL always has one."""
    bind = op.get_bind()
    if bind.dialect.name == "sqlite" and not bind.connection.driver_connection.in_transaction:
        bind.exec_driver_sql("BEGIN IMMEDIATE")


def _change(table: str, forward: bool) -> None:
    """The lists of allowed words and the new column of one table, forward or back."""
    checks = [(name, *((old, new) if forward else (new, old))) for name, old, new in CHECKS[table]]
    column, value, rules = COLUMNS.get(table, ("", "", ()))
    if _sqlite():
        first = f"\n\t{column} INTEGER, " if column else ""
        last = "".join(f", \n\t{r}" for r in rules)

        def change(body: str) -> str:
            for _, was, now in checks:
                body = _swap(body, f"CHECK ({was})", f"CHECK ({now})")
            if not column:
                return body
            if forward:
                end = body.rindex("\n)")
                return first + body[:end] + last + body[end:]
            return _swap(_swap(body, first, ""), last, "")
        kept = {c["name"]: c["name"] for c in sa.inspect(op.get_bind()).get_columns(table) if c["name"] != column}
        _rebuild(table, change, {**kept, **({column: value} if column and forward else {})})
        return
    for name, _, now in checks:
        _exec(f"ALTER TABLE {table} DROP CONSTRAINT ck_{table}_{name}")
    if column and forward:
        _exec(f"ALTER TABLE {table} ADD COLUMN {column} INTEGER")
        if value != "NULL":
            _exec(f"UPDATE {table} SET {column} = {value}")
        for r in rules:
            _exec(f"ALTER TABLE {table} ADD {r}")
    elif column:
        _exec(f"ALTER TABLE {table} DROP COLUMN {column}" if table != "products" else
              "ALTER TABLE products DROP CONSTRAINT ck_products_tagged_branch_given, DROP COLUMN tagged_branch_id")
    for name, _, now in checks:
        _exec(f"ALTER TABLE {table} ADD CONSTRAINT ck_{table}_{name} CHECK ({now})")


def upgrade() -> None:
    _all_or_nothing()
    triggers = _sqlite_triggers() if _sqlite() else []
    now = sa.text("(CURRENT_TIMESTAMP)")
    op.create_table("cash_counts",
        sa.Column("branch_id", sa.Integer(), nullable=False),
        sa.Column("count_date", sa.Date(), nullable=False),
        sa.Column("count_no", sa.Integer(), nullable=False),
        sa.Column("expected", sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column("counted", sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column("difference", sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column("reason", sa.Text(), server_default="", nullable=False),
        sa.Column("idempotency_key", sa.String(length=128), nullable=False),
        sa.Column("request_hash", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=now, nullable=False),
        sa.Column("created_by", sa.Integer(), nullable=False),
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.CheckConstraint("difference = 0 OR trim(reason) <> ''", name=op.f("ck_cash_counts_reason_given")),
        sa.CheckConstraint("counted >= 0 AND count_no >= 1", name=op.f("ck_cash_counts_counted_valid")),
        sa.CheckConstraint("round(counted - expected - difference, 2) = 0", name=op.f("ck_cash_counts_difference_exact")),
        sa.ForeignKeyConstraint(["branch_id"], ["branches.id"], name=op.f("fk_cash_counts_branch_id_branches")),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], name=op.f("fk_cash_counts_created_by_users")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_cash_counts")),
        sa.UniqueConstraint("branch_id", "count_date", "count_no", name="uq_cash_counts_branch_id_count_date_count_no"),
        sa.UniqueConstraint("idempotency_key", name=op.f("uq_cash_counts_idempotency_key"))
    )
    op.create_table("cash_transfers",
        sa.Column("transfer_no", sa.String(length=16), nullable=False),
        sa.Column("from_branch_id", sa.Integer(), nullable=False),
        sa.Column("to_branch_id", sa.Integer(), nullable=False),
        sa.Column("transfer_date", sa.Date(), nullable=False),
        sa.Column("amount", sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column("method", sa.String(length=30), nullable=False),
        sa.Column("reference", sa.String(length=60), server_default="", nullable=False),
        sa.Column("status", sa.String(length=12), nullable=False),
        sa.Column("received_amount", sa.Numeric(precision=14, scale=2), server_default="0", nullable=False),
        sa.Column("returned_amount", sa.Numeric(precision=14, scale=2), server_default="0", nullable=False),
        sa.Column("difference_amount", sa.Numeric(precision=14, scale=2), server_default="0", nullable=False),
        sa.Column("remark", sa.Text(), server_default="", nullable=False),
        sa.Column("version", sa.Integer(), server_default="1", nullable=False),
        sa.Column("idempotency_key", sa.String(length=128), nullable=False),
        sa.Column("request_hash", sa.String(length=64), nullable=False),
        sa.Column("created_by", sa.Integer(), nullable=False),
        sa.Column("updated_by", sa.Integer(), nullable=False),
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=now, nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=now, nullable=False),
        sa.CheckConstraint("(status = 'completed') = (round(amount - received_amount - returned_amount - difference_amount, 2) = 0)",
                           name=op.f("ck_cash_transfers_completed_when_nothing_left")),
        sa.CheckConstraint("status IN ('in_transit', 'coming_back', 'completed')", name=op.f("ck_cash_transfers_status_valid")),
        sa.CheckConstraint("amount > 0 AND received_amount >= 0 AND returned_amount >= 0 AND difference_amount >= 0",
                           name=op.f("ck_cash_transfers_amounts_valid")),
        sa.CheckConstraint("from_branch_id <> to_branch_id", name=op.f("ck_cash_transfers_branches_differ")),
        sa.CheckConstraint("round(amount - received_amount - returned_amount - difference_amount, 2) >= 0",
                           name=op.f("ck_cash_transfers_never_more_than_sent")),
        sa.CheckConstraint("version >= 1", name=op.f("ck_cash_transfers_version_valid")),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], name=op.f("fk_cash_transfers_created_by_users")),
        sa.ForeignKeyConstraint(["from_branch_id"], ["branches.id"], name=op.f("fk_cash_transfers_from_branch_id_branches")),
        sa.ForeignKeyConstraint(["to_branch_id"], ["branches.id"], name=op.f("fk_cash_transfers_to_branch_id_branches")),
        sa.ForeignKeyConstraint(["updated_by"], ["users.id"], name=op.f("fk_cash_transfers_updated_by_users")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_cash_transfers")),
        sa.UniqueConstraint("idempotency_key", name=op.f("uq_cash_transfers_idempotency_key")),
        sa.UniqueConstraint("transfer_no", name=op.f("uq_cash_transfers_transfer_no"))
    )
    op.create_index("ix_cash_transfers_from_branch_id_transfer_date", "cash_transfers", ["from_branch_id", "transfer_date"])
    op.create_index("ix_cash_transfers_to_branch_id_transfer_date", "cash_transfers", ["to_branch_id", "transfer_date"])
    op.create_table("stock_transfers",
        sa.Column("transfer_no", sa.String(length=16), nullable=True),
        sa.Column("from_branch_id", sa.Integer(), nullable=False),
        sa.Column("to_branch_id", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=12), nullable=False),
        sa.Column("transfer_date", sa.Date(), nullable=True),
        sa.Column("carried_by", sa.String(length=120), server_default="", nullable=False),
        sa.Column("vehicle_no", sa.String(length=20), server_default="", nullable=False),
        sa.Column("request_note", sa.Text(), server_default="", nullable=False),
        sa.Column("remark", sa.Text(), server_default="", nullable=False),
        sa.Column("challan", sa.JSON(none_as_null=True), nullable=True),
        sa.Column("challan_sha256", sa.String(length=64), nullable=True),
        sa.Column("cancel_reason", sa.Text(), server_default="", nullable=False),
        sa.Column("version", sa.Integer(), server_default="1", nullable=False),
        sa.Column("idempotency_key", sa.String(length=128), nullable=False),
        sa.Column("request_hash", sa.String(length=64), nullable=False),
        sa.Column("created_by", sa.Integer(), nullable=False),
        sa.Column("updated_by", sa.Integer(), nullable=False),
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=now, nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=now, nullable=False),
        sa.CheckConstraint("(status IN ('requested', 'draft', 'cancelled')) = (transfer_no IS NULL)",
                           name=op.f("ck_stock_transfers_number_when_sent")),
        sa.CheckConstraint("status <> 'cancelled' OR trim(cancel_reason) <> ''",
                           name=op.f("ck_stock_transfers_cancel_reason_given")),
        sa.CheckConstraint("status IN ('requested', 'draft', 'in_transit', 'coming_back', 'completed', 'cancelled')",
                           name=op.f("ck_stock_transfers_status_valid")),
        sa.CheckConstraint("(transfer_no IS NULL) = (transfer_date IS NULL) AND (transfer_no IS NULL) = (challan IS NULL) AND "
                           "(challan IS NULL) = (challan_sha256 IS NULL)",
                           name=op.f("ck_stock_transfers_challan_when_sent")),
        sa.CheckConstraint("from_branch_id <> to_branch_id", name=op.f("ck_stock_transfers_branches_differ")),
        sa.CheckConstraint("version >= 1", name=op.f("ck_stock_transfers_version_valid")),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], name=op.f("fk_stock_transfers_created_by_users")),
        sa.ForeignKeyConstraint(["from_branch_id"], ["branches.id"], name=op.f("fk_stock_transfers_from_branch_id_branches")),
        sa.ForeignKeyConstraint(["to_branch_id"], ["branches.id"], name=op.f("fk_stock_transfers_to_branch_id_branches")),
        sa.ForeignKeyConstraint(["updated_by"], ["users.id"], name=op.f("fk_stock_transfers_updated_by_users")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_stock_transfers")),
        sa.UniqueConstraint("idempotency_key", name=op.f("uq_stock_transfers_idempotency_key")),
        sa.UniqueConstraint("transfer_no", name=op.f("uq_stock_transfers_transfer_no"))
    )
    op.create_index("ix_stock_transfers_from_branch_id_status", "stock_transfers", ["from_branch_id", "status"])
    op.create_index("ix_stock_transfers_to_branch_id_status", "stock_transfers", ["to_branch_id", "status"])
    op.create_index(op.f("ix_stock_transfers_transfer_date"), "stock_transfers", ["transfer_date"])
    op.create_table("cash_book_entries",
        sa.Column("branch_id", sa.Integer(), nullable=False),
        sa.Column("entry_date", sa.Date(), nullable=False),
        sa.Column("kind", sa.String(length=20), nullable=False),
        sa.Column("amount", sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column("count_id", sa.Integer(), nullable=True),
        sa.Column("reference", sa.String(length=60), server_default="", nullable=False),
        sa.Column("reason", sa.Text(), server_default="", nullable=False),
        sa.Column("reverses_id", sa.Integer(), nullable=True),
        sa.Column("is_reversed", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("idempotency_key", sa.String(length=128), nullable=False),
        sa.Column("request_hash", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=now, nullable=False),
        sa.Column("created_by", sa.Integer(), nullable=False),
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.CheckConstraint("(kind <> 'count_difference' AND reverses_id IS NULL) OR trim(reason) <> ''",
                           name=op.f("ck_cash_book_entries_reason_given")),
        sa.CheckConstraint("(kind = 'count_difference') = (count_id IS NOT NULL)", name=op.f("ck_cash_book_entries_count_named")),
        sa.CheckConstraint("kind IN ('opening', 'bank_deposit', 'bank_withdrawal', 'owner_in', 'owner_out', 'count_difference')",
                           name=op.f("ck_cash_book_entries_kind_valid")),
        sa.CheckConstraint("reverses_id IS NOT NULL OR (kind = 'opening' AND amount >= 0) OR (kind IN ('bank_withdrawal', "
                           "'owner_in') AND amount > 0) OR (kind IN ('bank_deposit', 'owner_out') AND amount < 0) OR (kind = "
                           "'count_difference' AND amount <> 0)",
                           name=op.f("ck_cash_book_entries_sign_fits_kind")),
        sa.CheckConstraint("reverses_id IS NULL OR NOT is_reversed", name=op.f("ck_cash_book_entries_reversal_stays")),
        sa.ForeignKeyConstraint(["branch_id"], ["branches.id"], name=op.f("fk_cash_book_entries_branch_id_branches")),
        sa.ForeignKeyConstraint(["count_id"], ["cash_counts.id"], name=op.f("fk_cash_book_entries_count_id_cash_counts")),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], name=op.f("fk_cash_book_entries_created_by_users")),
        sa.ForeignKeyConstraint(["reverses_id"], ["cash_book_entries.id"],
                                name=op.f("fk_cash_book_entries_reverses_id_cash_book_entries")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_cash_book_entries")),
        sa.UniqueConstraint("idempotency_key", name=op.f("uq_cash_book_entries_idempotency_key")),
        sa.UniqueConstraint("reverses_id", name=op.f("uq_cash_book_entries_reverses_id"))
    )
    op.create_index("ix_cash_book_entries_branch_id_entry_date", "cash_book_entries", ["branch_id", "entry_date"])
    op.create_index("uq_cash_book_entries_count", "cash_book_entries", ["count_id"], unique=True,
                    sqlite_where=sa.text("reverses_id IS NULL AND is_reversed = 0"),
                    postgresql_where=sa.text("reverses_id IS NULL AND NOT is_reversed"))
    op.create_index("uq_cash_book_entries_opening", "cash_book_entries", ["branch_id"], unique=True,
                    sqlite_where=sa.text("kind = 'opening' AND reverses_id IS NULL AND is_reversed = 0"),
                    postgresql_where=sa.text("kind = 'opening' AND reverses_id IS NULL AND NOT is_reversed"))
    op.create_table("cash_transfer_events",
        sa.Column("transfer_id", sa.Integer(), nullable=False),
        sa.Column("event_no", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(length=24), nullable=False),
        sa.Column("event_date", sa.Date(), nullable=False),
        sa.Column("branch_id", sa.Integer(), nullable=False),
        sa.Column("amount", sa.Numeric(precision=14, scale=2), server_default="0", nullable=False),
        sa.Column("reverses_id", sa.Integer(), nullable=True),
        sa.Column("reason", sa.Text(), server_default="", nullable=False),
        sa.Column("idempotency_key", sa.String(length=128), nullable=True),
        sa.Column("request_hash", sa.String(length=64), server_default="", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=now, nullable=False),
        sa.Column("created_by", sa.Integer(), nullable=False),
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.CheckConstraint("(kind = 'difference_reversed') = (reverses_id IS NOT NULL)",
                           name=op.f("ck_cash_transfer_events_reversal_named")),
        sa.CheckConstraint("amount >= 0 AND (kind = 'called_back' OR amount > 0)",
                           name=op.f("ck_cash_transfer_events_amount_valid")),
        sa.CheckConstraint("kind IN ('sent', 'received', 'called_back', 'returned', 'difference', 'difference_reversed')",
                           name=op.f("ck_cash_transfer_events_kind_valid")),
        sa.CheckConstraint("kind NOT IN ('difference', 'difference_reversed', 'called_back') OR trim(reason) <> ''",
                           name=op.f("ck_cash_transfer_events_reason_given")),
        sa.ForeignKeyConstraint(["branch_id"], ["branches.id"], name=op.f("fk_cash_transfer_events_branch_id_branches")),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], name=op.f("fk_cash_transfer_events_created_by_users")),
        sa.ForeignKeyConstraint(["reverses_id"], ["cash_transfer_events.id"],
                                name=op.f("fk_cash_transfer_events_reverses_id_cash_transfer_events")),
        sa.ForeignKeyConstraint(["transfer_id"], ["cash_transfers.id"],
                                name=op.f("fk_cash_transfer_events_transfer_id_cash_transfers")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_cash_transfer_events")),
        sa.UniqueConstraint("idempotency_key", name=op.f("uq_cash_transfer_events_idempotency_key")),
        sa.UniqueConstraint("reverses_id", name=op.f("uq_cash_transfer_events_reverses_id")),
        sa.UniqueConstraint("transfer_id", "event_no", name="uq_cash_transfer_events_transfer_id_event_no")
    )
    op.create_index("ix_cash_transfer_events_branch_id_event_date", "cash_transfer_events", ["branch_id", "event_date"])
    op.create_table("stock_transfer_lines",
        sa.Column("transfer_id", sa.Integer(), nullable=False),
        sa.Column("line_no", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(length=12), nullable=False),
        sa.Column("product_id", sa.Integer(), nullable=True),
        sa.Column("purchase_item_id", sa.Integer(), nullable=True),
        sa.Column("old_silver_item_id", sa.Integer(), nullable=True),
        sa.Column("order_id", sa.Integer(), nullable=True),
        sa.Column("tag_number", sa.String(length=60), server_default="", nullable=False),
        sa.Column("item_name", sa.String(length=200), nullable=False),
        sa.Column("purchase_ref", sa.String(length=60), server_default="", nullable=False),
        sa.Column("dealer_name", sa.String(length=200), server_default="", nullable=False),
        sa.Column("sent_pcs", sa.Integer(), nullable=False),
        sa.Column("sent_wt", sa.Numeric(precision=12, scale=3), nullable=False),
        sa.Column("gross_wt", sa.Numeric(precision=12, scale=3), server_default="0", nullable=False),
        sa.Column("net_wt", sa.Numeric(precision=12, scale=3), server_default="0", nullable=False),
        sa.Column("pure_wt", sa.Numeric(precision=12, scale=3), server_default="0", nullable=False),
        sa.Column("purity_pct", sa.Numeric(precision=6, scale=3), nullable=True),
        sa.Column("hsn_code", sa.String(length=8), server_default="", nullable=False),
        sa.Column("cost_as_sent", sa.Numeric(precision=14, scale=2), nullable=True),
        sa.Column("challan_value", sa.Numeric(precision=14, scale=2), server_default="0", nullable=False),
        sa.Column("received_pcs", sa.Integer(), server_default="0", nullable=False),
        sa.Column("received_wt", sa.Numeric(precision=12, scale=3), server_default="0", nullable=False),
        sa.Column("returned_pcs", sa.Integer(), server_default="0", nullable=False),
        sa.Column("returned_wt", sa.Numeric(precision=12, scale=3), server_default="0", nullable=False),
        sa.Column("written_off_pcs", sa.Integer(), server_default="0", nullable=False),
        sa.Column("written_off_wt", sa.Numeric(precision=12, scale=3), server_default="0", nullable=False),
        sa.Column("difference_wt", sa.Numeric(precision=12, scale=3), server_default="0", nullable=False),
        sa.Column("status", sa.String(length=12), nullable=False),
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.CheckConstraint("(kind = 'metal') = (sent_pcs = 0) AND sent_pcs >= 0 AND (kind IN ('untagged', 'metal') OR sent_pcs = 1)",
                           name=op.f("ck_stock_transfer_lines_pieces_valid")),
        sa.CheckConstraint("(kind = 'piece') = (product_id IS NOT NULL) AND (kind = 'old_silver') = (old_silver_item_id IS NOT "
                           "NULL) AND (kind = 'repair') = (order_id IS NOT NULL) AND (kind <> 'untagged' OR purchase_item_id IS "
                           "NOT NULL) AND (kind IN ('piece', 'untagged') OR purchase_item_id IS NULL)",
                           name=op.f("ck_stock_transfer_lines_goods_named")),
        sa.CheckConstraint("kind IN ('piece', 'untagged', 'metal', 'old_silver', 'repair')",
                           name=op.f("ck_stock_transfer_lines_kind_valid")),
        sa.CheckConstraint("sent_wt >= 0 AND (kind <> 'metal' OR sent_wt > 0) AND gross_wt >= 0 AND net_wt >= 0 AND pure_wt >= 0 "
                           "AND challan_value >= 0 AND (cost_as_sent IS NULL OR cost_as_sent >= 0)",
                           name=op.f("ck_stock_transfer_lines_amounts_valid")),
        sa.CheckConstraint("status <> 'completed' OR (sent_pcs - received_pcs - returned_pcs - written_off_pcs = 0 AND "
                           "round(sent_wt - received_wt - returned_wt - written_off_wt - difference_wt, 3) = 0)",
                           name=op.f("ck_stock_transfer_lines_nothing_left_when_completed")),
        sa.CheckConstraint("status <> 'in_transit' OR sent_pcs - received_pcs - returned_pcs - written_off_pcs > 0 OR "
                           "round(sent_wt - received_wt - returned_wt - written_off_wt - difference_wt, 3) > 0",
                           name=op.f("ck_stock_transfer_lines_something_left_on_the_way")),
        sa.CheckConstraint("status IN ('draft', 'in_transit', 'completed', 'cancelled')",
                           name=op.f("ck_stock_transfer_lines_status_valid")),
        sa.CheckConstraint("received_pcs >= 0 AND returned_pcs >= 0 AND written_off_pcs >= 0 AND received_wt >= 0 AND "
                           "returned_wt >= 0 AND written_off_wt >= 0 AND difference_wt >= 0",
                           name=op.f("ck_stock_transfer_lines_steps_not_negative")),
        sa.CheckConstraint("sent_pcs - received_pcs - returned_pcs - written_off_pcs >= 0 AND round(sent_wt - received_wt - "
                           "returned_wt - written_off_wt - difference_wt, 3) >= 0",
                           name=op.f("ck_stock_transfer_lines_never_more_than_sent")),
        sa.ForeignKeyConstraint(["old_silver_item_id"], ["old_silver_items.id"],
                                name=op.f("fk_stock_transfer_lines_old_silver_item_id_old_silver_items")),
        sa.ForeignKeyConstraint(["order_id"], ["product_orders.id"], name=op.f("fk_stock_transfer_lines_order_id_product_orders")),
        sa.ForeignKeyConstraint(["product_id"], ["products.id"], name=op.f("fk_stock_transfer_lines_product_id_products")),
        sa.ForeignKeyConstraint(["purchase_item_id"], ["purchase_items.id"],
                                name=op.f("fk_stock_transfer_lines_purchase_item_id_purchase_items")),
        sa.ForeignKeyConstraint(["transfer_id"], ["stock_transfers.id"],
                                name=op.f("fk_stock_transfer_lines_transfer_id_stock_transfers")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_stock_transfer_lines")),
        sa.UniqueConstraint("transfer_id", "line_no", name="uq_stock_transfer_lines_transfer_id_line_no")
    )
    op.create_index(op.f("ix_stock_transfer_lines_old_silver_item_id"), "stock_transfer_lines", ["old_silver_item_id"])
    op.create_index(op.f("ix_stock_transfer_lines_order_id"), "stock_transfer_lines", ["order_id"])
    op.create_index(op.f("ix_stock_transfer_lines_product_id"), "stock_transfer_lines", ["product_id"])
    op.create_index(op.f("ix_stock_transfer_lines_purchase_item_id"), "stock_transfer_lines", ["purchase_item_id"])
    op.create_index("uq_stock_transfer_lines_open_old_silver_item_id", "stock_transfer_lines", ["old_silver_item_id"], unique=True,
                    sqlite_where=sa.text("status = 'in_transit'"),
                    postgresql_where=sa.text("status = 'in_transit'"))
    op.create_index("uq_stock_transfer_lines_open_order_id", "stock_transfer_lines", ["order_id"], unique=True,
                    sqlite_where=sa.text("status = 'in_transit'"),
                    postgresql_where=sa.text("status = 'in_transit'"))
    op.create_index("uq_stock_transfer_lines_open_product_id", "stock_transfer_lines", ["product_id"], unique=True,
                    sqlite_where=sa.text("status = 'in_transit'"),
                    postgresql_where=sa.text("status = 'in_transit'"))
    op.create_table("stock_transfer_events",
        sa.Column("transfer_id", sa.Integer(), nullable=False),
        sa.Column("event_no", sa.Integer(), nullable=False),
        sa.Column("part_no", sa.Integer(), nullable=False),
        sa.Column("line_id", sa.Integer(), nullable=True),
        sa.Column("kind", sa.String(length=24), nullable=False),
        sa.Column("event_date", sa.Date(), nullable=False),
        sa.Column("branch_id", sa.Integer(), nullable=False),
        sa.Column("pieces", sa.Integer(), server_default="0", nullable=False),
        sa.Column("weight", sa.Numeric(precision=12, scale=3), server_default="0", nullable=False),
        sa.Column("measured_wt", sa.Numeric(precision=12, scale=3), nullable=True),
        sa.Column("cost_value", sa.Numeric(precision=14, scale=2), nullable=True),
        sa.Column("cost_discrepancy", sa.Numeric(precision=14, scale=2), nullable=True),
        sa.Column("seq_after_product_id", sa.Integer(), nullable=True),
        sa.Column("reverses_id", sa.Integer(), nullable=True),
        sa.Column("expense_id", sa.Integer(), nullable=True),
        sa.Column("reason", sa.Text(), server_default="", nullable=False),
        sa.Column("idempotency_key", sa.String(length=128), nullable=True),
        sa.Column("request_hash", sa.String(length=64), server_default="", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=now, nullable=False),
        sa.Column("created_by", sa.Integer(), nullable=False),
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.CheckConstraint("(kind IN ('write_off_reversed', 'settlement_reopened')) = (reverses_id IS NOT NULL)",
                           name=op.f("ck_stock_transfer_events_reversal_named")),
        sa.CheckConstraint("NOT (kind IN ('written_off', 'write_off_reversed', 'difference', 'called_back', 'cancelled', "
                           "'settlement_reopened')) OR trim(reason) <> ''",
                           name=op.f("ck_stock_transfer_events_reason_given")),
        sa.CheckConstraint("expense_id IS NULL OR kind = 'settled_with_customer'",
                           name=op.f("ck_stock_transfer_events_expense_of_a_settlement")),
        sa.CheckConstraint("kind <> 'settled_with_customer' OR expense_id IS NOT NULL OR trim(reason) <> ''",
                           name=op.f("ck_stock_transfer_events_settlement_explained")),
        sa.CheckConstraint("kind IN ('requested', 'sent', 'received', 'called_back', 'returned', 'written_off', "
                           "'write_off_reversed', 'difference', 'surplus', 'settled_with_customer', 'settlement_reopened', "
                           "'cancelled')",
                           name=op.f("ck_stock_transfer_events_kind_valid")),
        sa.CheckConstraint("pieces >= 0 AND weight >= 0 AND (measured_wt IS NULL OR measured_wt >= 0) AND (cost_value IS NULL OR "
                           "cost_value >= 0)",
                           name=op.f("ck_stock_transfer_events_amounts_valid")),
        sa.ForeignKeyConstraint(["branch_id"], ["branches.id"], name=op.f("fk_stock_transfer_events_branch_id_branches")),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], name=op.f("fk_stock_transfer_events_created_by_users")),
        sa.ForeignKeyConstraint(["expense_id"], ["expenses.id"], name=op.f("fk_stock_transfer_events_expense_id_expenses")),
        sa.ForeignKeyConstraint(["line_id"], ["stock_transfer_lines.id"],
                                name=op.f("fk_stock_transfer_events_line_id_stock_transfer_lines")),
        sa.ForeignKeyConstraint(["reverses_id"], ["stock_transfer_events.id"],
                                name=op.f("fk_stock_transfer_events_reverses_id_stock_transfer_events")),
        sa.ForeignKeyConstraint(["transfer_id"], ["stock_transfers.id"],
                                name=op.f("fk_stock_transfer_events_transfer_id_stock_transfers")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_stock_transfer_events")),
        sa.UniqueConstraint("expense_id", name=op.f("uq_stock_transfer_events_expense_id")),
        sa.UniqueConstraint("idempotency_key", name=op.f("uq_stock_transfer_events_idempotency_key")),
        sa.UniqueConstraint("reverses_id", name=op.f("uq_stock_transfer_events_reverses_id")),
        sa.UniqueConstraint("transfer_id", "event_no", "part_no", name="uq_stock_transfer_events_transfer_id_event_no_part_no")
    )
    op.create_index(op.f("ix_stock_transfer_events_event_date"), "stock_transfer_events", ["event_date"])
    op.create_index(op.f("ix_stock_transfer_events_line_id"), "stock_transfer_events", ["line_id"])
    for table in CHECKS:
        _change(table, True)
    op.create_index("ix_gst_cost_entries_transfer_event_id", "gst_cost_entries", ["transfer_event_id"])
    op.create_index(op.f("ix_products_tagged_branch_id"), "products", ["tagged_branch_id"])
    for sql in triggers:
        _exec(sql)
    for table in TABLES:
        for stmt in statements(op.get_bind().dialect.name, table, REFUSED_UPDATES, LOOKUPS, NO_DELETE):
            _exec(stmt)


def downgrade() -> None:
    _all_or_nothing()
    problems = [text.format(n=n) for sql, text in (
        ("SELECT count(*) FROM stock_transfers", "{n} stock transfer(s) or request(s)"),
        ("SELECT count(*) FROM cash_transfers", "{n} cash transfer(s)"),
        ("SELECT count(*) FROM cash_counts", "{n} cash count(s)"),
        ("SELECT count(*) FROM cash_book_entries", "{n} cash book entries"),
        ("SELECT count(*) FROM products WHERE status IN ('in_transit', 'lost')", "{n} piece(s) in transit or lost"),
        ("SELECT count(*) FROM old_silver_items WHERE status IN ('in_transit', 'lost')", "{n} old silver item(s) in transit or lost"),
        ("SELECT count(*) FROM shop_metal_movements WHERE source_type IN ('transfer_out', 'transfer_in')",
         "{n} metal movement(s) of a transfer"),
        ("SELECT count(*) FROM itc_entries WHERE cause = 'lost'", "{n} GST credit entries of lost goods"),
    ) if (n := _q(sql).scalar_one())]
    if problems:
        raise RuntimeError(f"Downgrade refused, nothing was changed. The version before cannot work with these records. Correct "
                           f"the problem with a newer version, or restore the backup taken before revision {revision} (owner "
                           "approval):\n  - " + "\n  - ".join(problems))
    _exec("DROP TRIGGER products_tagged_branch_fixed" + ("" if _sqlite() else " ON products"))
    op.drop_index(op.f("ix_products_tagged_branch_id"), table_name="products")
    op.drop_index("ix_gst_cost_entries_transfer_event_id", table_name="gst_cost_entries")
    if _sqlite():
        for table in NEW_TABLES:
            for (name,) in _q("SELECT name FROM sqlite_master WHERE type = 'trigger' AND tbl_name = :t", t=table).all():
                _exec(f"DROP TRIGGER {name}")
    triggers = _sqlite_triggers() if _sqlite() else []
    for table in CHECKS:
        _change(table, False)
    for table in ("stock_transfer_events", "stock_transfer_lines", "stock_transfers", "cash_transfer_events", "cash_book_entries",
                  "cash_counts", "cash_transfers"):
        op.drop_table(table)
    for sql in triggers:
        _exec(sql)
