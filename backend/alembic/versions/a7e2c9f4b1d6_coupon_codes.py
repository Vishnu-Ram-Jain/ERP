"""coupon_codes: lots, terms, coupons and their prints (ERP-DEV-093, owner approval 2026-12-21)

Additive: six new tables, their indexes and the triggers that refuse deletions and forbidden changes. No existing
table or row is changed and no row is inserted. Permissions are added by the application's seed, as always.

DOWNGRADE IS REFUSED once a coupon lot or a saved code format exists: printed coupons may be with customers, and
dropping the tables would destroy their records. Otherwise it drops the six tables, and the coupon permissions with
their grants if the seed added them.

Revision ID: a7e2c9f4b1d6
Revises: f3c6a9d2e7b4
Create Date: 2026-12-21 18:00:00
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "a7e2c9f4b1d6"
down_revision: Union[str, Sequence[str], None] = "f3c6a9d2e7b4"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLES = ("coupon_format_versions", "coupon_lots", "coupon_lot_terms", "coupons", "coupon_print_requests",
          "coupon_print_items")
PERMISSIONS = ("coupon:read", "coupon:generate", "coupon:print", "coupon:edit", "coupon:cancel",
               "coupon:cancel_printed", "coupon_history:read", "coupon_settings:manage")


def _changed(*columns: str) -> str:
    return " OR ".join(f"CAST(OLD.{c} AS TEXT) {{ne}} CAST(NEW.{c} AS TEXT)" for c in columns)


REFUSED_UPDATES = (
    ("coupon_format_versions", "no_update", None, "Saved code formats cannot be changed"),
    ("coupon_lot_terms", "no_update", None, "Saved coupon terms cannot be changed"),
    ("coupon_lots", "facts_fixed", _changed("lot_no", "branch_id", "quantity", "format_version_id", "idempotency_key",
                                            "request_hash", "created_by", "created_at"),
     "The number, quantity and origin of a coupon lot cannot be changed"),
    ("coupons", "cancelled_fixed", "OLD.cancelled_at IS NOT NULL", "A cancelled coupon cannot be changed"),
    ("coupons", "code_fixed", _changed("lot_id", "serial", "code", "code_key"),
     "The lot, serial and code of a coupon cannot be changed"),
    ("coupons", "terms_fixed", f"OLD.print_state <> 'unprinted' AND ({_changed('terms_id')})",
     "The terms of a printed coupon cannot be changed"),
    ("coupons", "print_order", "(OLD.print_state = 'printed' AND NEW.print_state <> 'printed') "
                               "OR (OLD.print_state = 'unprinted' AND NEW.print_state = 'printed')",
     "A coupon is printed only through a print request, and stays printed"),
    ("coupon_print_requests", "outcome_fixed", "OLD.outcome_at IS NOT NULL",
     "What came out of the printer is already recorded"),
    ("coupon_print_requests", "facts_fixed",
     _changed("lot_id", "kind", "quantity", "design", "design_version", "reason", "idempotency_key", "request_hash",
              "requested_by", "requested_at") + " OR (OLD.handed_over_at IS NOT NULL AND ("
     + _changed("page_token", "handed_over_by", "handed_over_at") + "))",
     "A coupon print request cannot be changed"),
    ("coupon_print_items", "fixed", "OLD.result IS NOT NULL OR "
     + _changed("request_id", "position", "coupon_id", "printed_values"), "A printed coupon record cannot be changed"),
)


def _statements(dialect: str, table: str) -> list[str]:
    out = []
    if dialect == "sqlite":
        for t, name, when, message in REFUSED_UPDATES:
            if t == table:
                cond = f"WHEN {when.format(ne='IS NOT')} " if when else ""
                out.append(f"CREATE TRIGGER {t}_{name} BEFORE UPDATE ON {t} {cond}"
                           f"BEGIN SELECT RAISE(ABORT, '{message}'); END")
        out.append(f"CREATE TRIGGER {table}_no_delete BEFORE DELETE ON {table} "
                   f"BEGIN SELECT RAISE(ABORT, '{table} rows cannot be deleted'); END")
    elif dialect == "postgresql":
        if table == TABLES[0]:
            out.append("CREATE OR REPLACE FUNCTION coupons_refuse() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN "
                       "RAISE EXCEPTION USING MESSAGE = TG_ARGV[0], ERRCODE = 'integrity_constraint_violation'; END $$")
        for t, name, when, message in REFUSED_UPDATES:
            if t == table:
                cond = f"WHEN ({when.format(ne='IS DISTINCT FROM')}) " if when else ""
                out.append(f"CREATE TRIGGER {t}_{name} BEFORE UPDATE ON {t} FOR EACH ROW {cond}"
                           f"EXECUTE FUNCTION coupons_refuse('{message}')")
        for what, each in (("DELETE", "ROW"), ("TRUNCATE", "STATEMENT")):
            out.append(f"CREATE TRIGGER {table}_no_{what.lower()} BEFORE {what} ON {table} FOR EACH {each} "
                       f"EXECUTE FUNCTION coupons_refuse('{table} rows cannot be deleted')")
    return out


def _now(name: str) -> sa.Column:
    return sa.Column(name, sa.DateTime(timezone=True), server_default=sa.text("(CURRENT_TIMESTAMP)"), nullable=False)


def _text(name: str, length: int) -> sa.Column:
    return sa.Column(name, sa.String(length=length), server_default="", nullable=False)


def _fk(table: str, column: str, target: str) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint([column], [f"{target}.id"], name=op.f(f"fk_{table}_{column}_{target}"))


def _ck(table: str, name: str, condition: str) -> sa.CheckConstraint:
    return sa.CheckConstraint(condition, name=op.f(f"ck_{table}_{name}"))


def upgrade() -> None:
    t = "coupon_format_versions"
    op.create_table(
        t,
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("prefix", sa.String(length=6), nullable=False),
        sa.Column("random_length", sa.Integer(), nullable=False),
        sa.Column("charset", sa.String(length=10), nullable=False),
        sa.Column("separator", sa.String(length=1), nullable=False),
        sa.Column("group_size", sa.Integer(), nullable=False),
        sa.Column("saved_by", sa.Integer(), nullable=False),
        _now("saved_at"),
        _ck(t, "version_positive", "version >= 1"),
        _ck(t, "random_length_valid", "random_length BETWEEN 8 AND 16"),
        _ck(t, "charset_valid", "charset = 'mixed' OR (charset = 'digits' AND random_length >= 10)"),
        _ck(t, "separator_valid", "separator IN ('', '-')"),
        _ck(t, "group_size_valid", "group_size BETWEEN 2 AND 8"),
        _fk(t, "saved_by", "users"),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{t}")),
        sa.UniqueConstraint("version", name=op.f(f"uq_{t}_version")),
    )

    t = "coupon_lots"
    op.create_table(
        t,
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("lot_no", sa.String(length=10), nullable=False),
        sa.Column("branch_id", sa.Integer(), nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.Column("format_version_id", sa.Integer(), nullable=False),
        _text("note", 500),
        sa.Column("idempotency_key", sa.String(length=80), nullable=False),
        sa.Column("request_hash", sa.String(length=64), nullable=False),
        sa.Column("created_by", sa.Integer(), nullable=False),
        _now("created_at"),
        sa.Column("updated_by", sa.Integer(), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
        _ck(t, "quantity_valid", "quantity BETWEEN 1 AND 1000"),
        _fk(t, "branch_id", "branches"),
        _fk(t, "format_version_id", "coupon_format_versions"),
        _fk(t, "created_by", "users"),
        _fk(t, "updated_by", "users"),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{t}")),
        sa.UniqueConstraint("lot_no", name=op.f(f"uq_{t}_lot_no")),
        sa.UniqueConstraint("idempotency_key", name=op.f(f"uq_{t}_idempotency_key")),
    )
    op.create_index(op.f(f"ix_{t}_created_at"), t, ["created_at"], unique=False)

    t = "coupon_lot_terms"
    op.create_table(
        t,
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("lot_id", sa.Integer(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("amount", sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column("min_bill", sa.Numeric(precision=14, scale=2), nullable=True),
        sa.Column("valid_from", sa.Date(), nullable=False),
        sa.Column("valid_until", sa.Date(), nullable=False),
        _text("description", 120),
        _text("reason", 500),
        sa.Column("created_by", sa.Integer(), nullable=False),
        _now("created_at"),
        _ck(t, "version_positive", "version >= 1"),
        _ck(t, "amount_positive", "amount > 0"),
        _ck(t, "min_bill_positive", "min_bill IS NULL OR min_bill > 0"),
        _ck(t, "dates_in_order", "valid_until >= valid_from"),
        _ck(t, "reason_required", "version = 1 OR length(trim(reason)) > 0"),
        _fk(t, "lot_id", "coupon_lots"),
        _fk(t, "created_by", "users"),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{t}")),
        sa.UniqueConstraint("lot_id", "version", name="uq_coupon_lot_terms_lot_version"),
    )
    op.create_index(op.f(f"ix_{t}_valid_until"), t, ["valid_until"], unique=False)

    t = "coupons"
    op.create_table(
        t,
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("lot_id", sa.Integer(), nullable=False),
        sa.Column("serial", sa.Integer(), nullable=False),
        sa.Column("terms_id", sa.Integer(), nullable=False),
        sa.Column("code", sa.String(length=40), nullable=False),
        sa.Column("code_key", sa.String(length=40), nullable=False),
        sa.Column("print_state", sa.String(length=10), server_default="unprinted", nullable=False),
        sa.Column("printed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("cancelled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("cancelled_by", sa.Integer(), nullable=True),
        _text("cancel_reason", 500),
        sa.Column("updated_by", sa.Integer(), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
        _ck(t, "serial_positive", "serial >= 1"),
        _ck(t, "print_state_valid", "print_state IN ('unprinted', 'in_print', 'printed')"),
        _ck(t, "printed_at_matches", "(print_state = 'printed') = (printed_at IS NOT NULL)"),
        _ck(t, "cancelled_together", "(cancelled_at IS NULL) = (cancelled_by IS NULL)"),
        _ck(t, "cancel_reason_required", "cancelled_at IS NULL OR length(trim(cancel_reason)) > 0"),
        _ck(t, "not_cancelled_in_print", "cancelled_at IS NULL OR print_state <> 'in_print'"),
        _fk(t, "lot_id", "coupon_lots"),
        _fk(t, "terms_id", "coupon_lot_terms"),
        _fk(t, "cancelled_by", "users"),
        _fk(t, "updated_by", "users"),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{t}")),
        sa.UniqueConstraint("lot_id", "serial", name="uq_coupons_lot_serial"),
        sa.UniqueConstraint("code_key", name=op.f(f"uq_{t}_code_key")),
    )
    op.create_index("ix_coupons_lot_state", t, ["lot_id", "print_state"], unique=False)
    op.create_index(op.f(f"ix_{t}_terms_id"), t, ["terms_id"], unique=False)

    t = "coupon_print_requests"
    op.create_table(
        t,
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("lot_id", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(length=10), nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.Column("design", sa.JSON(), nullable=False),
        sa.Column("design_version", sa.Integer(), nullable=False),
        _text("reason", 500),
        sa.Column("idempotency_key", sa.String(length=80), nullable=False),
        sa.Column("request_hash", sa.String(length=64), nullable=False),
        sa.Column("requested_by", sa.Integer(), nullable=False),
        _now("requested_at"),
        sa.Column("page_token", sa.String(length=64), nullable=True),
        sa.Column("handed_over_by", sa.Integer(), nullable=True),
        sa.Column("handed_over_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("outcome_by", sa.Integer(), nullable=True),
        sa.Column("outcome_at", sa.DateTime(timezone=True), nullable=True),
        _text("outcome_note", 500),
        _ck(t, "kind_valid", "kind IN ('print', 'reprint')"),
        _ck(t, "quantity_valid", "quantity BETWEEN 1 AND 200"),
        _ck(t, "reprint_reason_required", "kind = 'print' OR length(trim(reason)) > 0"),
        _ck(t, "handover_together", "(handed_over_at IS NULL) = (handed_over_by IS NULL) "
                                    "AND (handed_over_at IS NULL) = (page_token IS NULL)"),
        _ck(t, "outcome_together", "(outcome_at IS NULL) = (outcome_by IS NULL)"),
        _fk(t, "lot_id", "coupon_lots"),
        _fk(t, "requested_by", "users"),
        _fk(t, "handed_over_by", "users"),
        _fk(t, "outcome_by", "users"),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{t}")),
        sa.UniqueConstraint("idempotency_key", name=op.f(f"uq_{t}_idempotency_key")),
    )
    op.create_index(op.f(f"ix_{t}_lot_id"), t, ["lot_id"], unique=False)

    t = "coupon_print_items"
    op.create_table(
        t,
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("request_id", sa.Integer(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("coupon_id", sa.Integer(), nullable=False),
        sa.Column("printed_values", sa.JSON(), nullable=False),
        sa.Column("result", sa.String(length=12), nullable=True),
        _ck(t, "position_positive", "position >= 1"),
        _ck(t, "result_valid", "result IS NULL OR result IN ('printed', 'not_printed')"),
        _fk(t, "request_id", "coupon_print_requests"),
        _fk(t, "coupon_id", "coupons"),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{t}")),
        sa.UniqueConstraint("request_id", "position", name="uq_coupon_print_items_request_position"),
        sa.UniqueConstraint("request_id", "coupon_id", name="uq_coupon_print_items_request_coupon"),
    )
    op.create_index("ix_coupon_print_items_coupon_id", t, ["coupon_id"], unique=False)
    op.create_index("uq_coupon_print_items_open", t, ["coupon_id"], unique=True,
                    sqlite_where=sa.text("result IS NULL"), postgresql_where=sa.text("result IS NULL"))

    dialect = op.get_bind().dialect.name
    for table in TABLES:
        for stmt in _statements(dialect, table):
            op.execute(stmt)


def downgrade() -> None:
    bind = op.get_bind()
    if any(bind.execute(sa.text(f"SELECT count(*) FROM {t}")).scalar() for t in ("coupon_lots", "coupon_format_versions")):
        raise RuntimeError(
            "Downgrade refused: coupon lots or code formats exist. Dropping their tables would destroy the record of "
            "coupons that may be with customers. Restore a backup taken before revision a7e2c9f4b1d6 instead.")
    for table in reversed(TABLES):
        op.drop_table(table)                 # its indexes and triggers go with it
    if bind.dialect.name == "postgresql":
        op.execute("DROP FUNCTION IF EXISTS coupons_refuse()")
    codes = ", ".join(f"'{c}'" for c in PERMISSIONS)
    ids = f"(SELECT id FROM permissions WHERE code IN ({codes}))"
    for link in ("role_permissions", "user_permissions"):
        op.execute(f"DELETE FROM {link} WHERE permission_id IN {ids}")
    op.execute(f"DELETE FROM permissions WHERE code IN ({codes})")
