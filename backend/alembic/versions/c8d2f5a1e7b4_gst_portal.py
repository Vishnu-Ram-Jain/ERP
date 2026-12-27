"""gst_portal: balances of the GST portal and GST payments (GST Phase 2, batch 4)

Owner approval 2026-12-26 (docs/proposals/GST_PHASE_2.md section 12). Two new, empty tables. No existing record changes.

DOWNGRADE IS REFUSED, before anything changes, once either table holds a row.

Revision ID: c8d2f5a1e7b4
Revises: a9e4c2f7d5b1
Create Date: 2026-12-27 20:00:00
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'c8d2f5a1e7b4'
down_revision: Union[str, None] = 'a9e4c2f7d5b1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_B, _P = "gst_portal_balances", "gst_payments"
TABLES = (_B, _P)


def _changed(*columns: str) -> str:
    return " OR ".join(f"CAST(OLD.{c} AS TEXT) {{ne}} CAST(NEW.{c} AS TEXT)" for c in columns)


REFUSED_UPDATES: tuple[tuple[str, str, str | None, str], ...] = (
    (_B, "fixed",
     _changed("period", "ledger", "kind", "cgst", "sgst", "igst", "version", "reason", "created_at", "created_by")
     + " OR (OLD.status = 'replaced' AND NEW.status <> 'replaced')", "A portal balance cannot be changed: enter the new figure"),
    (_P, "fixed",
     _changed("period", "paid_on", "cgst", "sgst", "igst", "interest", "late_fee", "mode", "reference", "idempotency_key", "request_hash",
              "created_at", "created_by") + " OR (OLD.status = 'cancelled' AND (" + _changed("status", "cancel_reason") + "))",
     "A GST payment cannot be changed: cancel it and enter it again"),
)
NO_DELETE = (_B, _P)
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


def _money(name: str) -> sa.Column:
    return sa.Column(name, sa.Numeric(14, 2), server_default="0", nullable=False)


def _made() -> list[sa.Column]:
    return [sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("(CURRENT_TIMESTAMP)"), nullable=False),
            sa.Column("created_by", sa.Integer(), nullable=False)]


def upgrade() -> None:
    op.create_table(
        _B,
        sa.Column("period", sa.String(7), nullable=False),
        sa.Column("ledger", sa.String(14), nullable=False),
        sa.Column("kind", sa.String(7), nullable=False),
        _money("cgst"), _money("sgst"), _money("igst"),
        sa.Column("version", sa.Integer(), server_default="1", nullable=False),
        sa.Column("status", sa.String(8), server_default="current", nullable=False),
        sa.Column("reason", sa.Text(), server_default="", nullable=False),
        *_made(),
        sa.CheckConstraint("ledger IN ('credit', 'cash', 'reclaim', 'reverse_charge')", name=op.f("ck_gst_portal_balances_ledger_valid")),
        sa.CheckConstraint("kind IN ('opening', 'closing')", name=op.f("ck_gst_portal_balances_kind_valid")),
        sa.CheckConstraint("status IN ('current', 'replaced')", name=op.f("ck_gst_portal_balances_status_valid")),
        sa.CheckConstraint("length(period) = 7", name=op.f("ck_gst_portal_balances_period_length")),
        sa.CheckConstraint("version >= 1", name=op.f("ck_gst_portal_balances_version_positive")),
        sa.CheckConstraint("ledger = 'reverse_charge' OR (cgst >= 0 AND sgst >= 0 AND igst >= 0)",
                           name=op.f("ck_gst_portal_balances_amounts_not_negative")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_gst_portal_balances")),
        sa.UniqueConstraint("period", "ledger", "kind", "version", name=op.f("uq_gst_portal_balances_period")),
    )
    op.create_index("ux_gst_portal_balances_current", _B, ["period", "ledger", "kind"], unique=True,
                    sqlite_where=sa.text("status = 'current'"), postgresql_where=sa.text("status = 'current'"))
    op.create_table(
        _P,
        sa.Column("period", sa.String(7), nullable=False),
        sa.Column("paid_on", sa.Date(), nullable=False),
        *(_money(c) for c in ("cgst", "sgst", "igst", "interest", "late_fee")),
        sa.Column("mode", sa.String(30), nullable=False),
        sa.Column("reference", sa.String(100), nullable=False),
        sa.Column("status", sa.String(10), server_default="active", nullable=False),
        sa.Column("cancel_reason", sa.Text(), server_default="", nullable=False),
        sa.Column("idempotency_key", sa.String(128), nullable=False),
        sa.Column("request_hash", sa.String(64), nullable=False),
        *_made(),
        sa.CheckConstraint("status IN ('active', 'cancelled')", name=op.f("ck_gst_payments_status_valid")),
        sa.CheckConstraint("length(period) = 7", name=op.f("ck_gst_payments_period_length")),
        sa.CheckConstraint("cgst >= 0 AND sgst >= 0 AND igst >= 0 AND interest >= 0 AND late_fee >= 0",
                           name=op.f("ck_gst_payments_amounts_not_negative")),
        sa.CheckConstraint("cgst + sgst + igst + interest + late_fee > 0", name=op.f("ck_gst_payments_total_above_zero")),
        sa.CheckConstraint("(status = 'cancelled') = (trim(cancel_reason) <> '')", name=op.f("ck_gst_payments_cancel_reason_given")),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], name=op.f("fk_gst_payments_created_by_users")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_gst_payments")),
        sa.UniqueConstraint("idempotency_key", name=op.f("uq_gst_payments_idempotency_key")),
    )
    op.create_index(op.f("ix_gst_payments_paid_on"), _P, ["paid_on"])
    op.create_index(op.f("ix_gst_payments_period"), _P, ["period"])
    dialect = "postgresql" if op.get_bind().dialect.name == "postgresql" else "sqlite"
    for table in TABLES:
        for statement in statements(dialect, table, REFUSED_UPDATES, LOOKUPS, NO_DELETE):
            op.get_bind().exec_driver_sql(statement)


def downgrade() -> None:
    found = [(op.get_bind().exec_driver_sql(f"SELECT count(*) FROM {t}").scalar(), what)
             for t, what in ((_B, "portal balance(s)"), (_P, "GST payment(s)"),
                             ("gst_options WHERE option_key LIKE 'late%'", "setting(s) for a late GSTR-3B"))]
    if any(n for n, _ in found):
        raise RuntimeError(
            "Downgrade refused, nothing was changed. It would lose GST records entered since the release:\n  - "
            + "\n  - ".join(f"{n} {what}" for n, what in found if n)
            + f"\nRestore the backup taken before revision {revision} instead (owner approval).")
    op.drop_table(_P)
    op.drop_table(_B)
