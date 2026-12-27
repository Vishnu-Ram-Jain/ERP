"""gst_cost: GST that can never be claimed becomes cost (GST Phase 2, batch 3)

Owner approval 2026-12-26 (docs/proposals/GST_PHASE_2.md section 12). One new, empty table and one new amount, 0 on every
existing record: "GST in cost" of a piece, a bill, a bill line and a gift. No Purchase Value, bill, markup, balance or stock
record changes, and nothing is worked out for earlier records.

DOWNGRADE IS REFUSED, before anything changes, once any GST in cost is recorded.

Revision ID: a9e4c2f7d5b1
Revises: d3f8b1c6a4e2
Create Date: 2026-12-27 18:00:00
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'a9e4c2f7d5b1'
down_revision: Union[str, None] = 'd3f8b1c6a4e2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_C = "gst_cost_entries"
TABLES = (_C,)
COLUMN_ON = ("products", "sales", "sale_items", "scheme_gift_issues")

REFUSED_UPDATES: tuple[tuple[str, str, str | None, str], ...] = (
    (_C, "no_update", None, "An entry of GST in cost cannot be changed: add a new one"),
)
NO_DELETE = (_C,)
LOOKUPS: tuple = ()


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
        _C,
        sa.Column("document_id", sa.Integer(), nullable=False),
        sa.Column("itc_entry_id", sa.Integer(), nullable=True),
        sa.Column("place", sa.String(8), nullable=False),
        sa.Column("product_id", sa.Integer(), nullable=True),
        sa.Column("purchase_item_id", sa.Integer(), nullable=True),
        sa.Column("gift_id", sa.Integer(), nullable=True),
        sa.Column("expense_id", sa.Integer(), nullable=True),
        sa.Column("entry_date", sa.Date(), nullable=False),
        sa.Column("amount", sa.Numeric(14, 2), nullable=False),
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("(CURRENT_TIMESTAMP)"), nullable=False),
        sa.Column("created_by", sa.Integer(), nullable=False),
        sa.CheckConstraint("place IN ('piece', 'line', 'sold', 'gift', 'expense', 'metal', 'other')",
                           name=op.f("ck_gst_cost_entries_place_valid")),
        sa.CheckConstraint("(place IN ('piece', 'sold', 'gift')) = (product_id IS NOT NULL) AND (place = 'gift') = "
                           "(gift_id IS NOT NULL) AND (place = 'line') = (purchase_item_id IS NOT NULL) AND "
                           "(place = 'expense') = (expense_id IS NOT NULL)", name=op.f("ck_gst_cost_entries_place_given")),
        sa.CheckConstraint("amount <> 0", name=op.f("ck_gst_cost_entries_amount_not_zero")),
        *(sa.ForeignKeyConstraint([column], [f"{table}.id"], name=op.f(f"fk_gst_cost_entries_{column}_{table}"))
          for column, table in (("document_id", "itc_documents"), ("itc_entry_id", "itc_entries"), ("product_id", "products"),
                                ("purchase_item_id", "purchase_items"), ("gift_id", "scheme_gift_issues"),
                                ("expense_id", "expenses"))),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_gst_cost_entries")),
    )
    for column in ("document_id", "product_id", "entry_date"):
        op.create_index(op.f(f"ix_gst_cost_entries_{column}"), _C, [column])
    for table in COLUMN_ON:
        op.add_column(table, sa.Column("gst_cost", sa.Numeric(14, 2), server_default="0", nullable=False))
    dialect = "postgresql" if op.get_bind().dialect.name == "postgresql" else "sqlite"
    for statement in statements(dialect, _C, REFUSED_UPDATES, LOOKUPS, NO_DELETE):
        op.get_bind().exec_driver_sql(statement)


def downgrade() -> None:
    if n := op.get_bind().exec_driver_sql(f"SELECT count(*) FROM {_C}").scalar():
        raise RuntimeError(
            "Downgrade refused, nothing was changed. It would lose GST records entered since the release:\n  - "
            f"{n} entr(ies) of GST in cost\nRestore the backup taken before revision {revision} instead (owner approval).")
    for table in reversed(COLUMN_ON):
        op.execute(f"ALTER TABLE {table} DROP COLUMN gst_cost")
    op.drop_table(_C)
