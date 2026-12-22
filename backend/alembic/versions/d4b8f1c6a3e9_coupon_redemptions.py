"""coupon_redemptions: the use of a coupon on a sales bill (ERP-DEV-094 phase 9, owner approval 2026-12-21)

Additive: one new table, its indexes and the triggers that refuse deletions and changes. It refers to coupons, sales,
sale_events, customers, employees and users; none of those tables or their rows change. The permission coupon:redeem is
added by the application's seed, as always.

DOWNGRADE IS REFUSED once a coupon was used: the row explains the discount of a saved bill. Otherwise it drops the
table, and the permission coupon:redeem with its grants if the seed added it.

Revision ID: d4b8f1c6a3e9
Revises: a7e2c9f4b1d6
Create Date: 2026-12-21 20:00:00
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "d4b8f1c6a3e9"
down_revision: Union[str, Sequence[str], None] = "a7e2c9f4b1d6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

T = "coupon_redemptions"
FIXED = ("coupon_id", "sale_id", "amount", "eligible_amount", "customer_id", "employee_id", "redeemed_by", "redeemed_at")
MESSAGE = "The record of a used coupon cannot be changed"


def _statements(dialect: str) -> list[str]:
    ne = "IS NOT" if dialect == "sqlite" else "IS DISTINCT FROM"
    changed = "OLD.reversed_at IS NOT NULL OR " + " OR ".join(
        f"CAST(OLD.{c} AS TEXT) {ne} CAST(NEW.{c} AS TEXT)" for c in FIXED)
    if dialect == "sqlite":
        return [f"CREATE TRIGGER {T}_fixed BEFORE UPDATE ON {T} WHEN {changed} BEGIN SELECT RAISE(ABORT, '{MESSAGE}'); END",
                f"CREATE TRIGGER {T}_no_delete BEFORE DELETE ON {T} "
                f"BEGIN SELECT RAISE(ABORT, '{T} rows cannot be deleted'); END"]
    if dialect == "postgresql":              # coupons_refuse() comes with a7e2c9f4b1d6
        return [f"CREATE TRIGGER {T}_fixed BEFORE UPDATE ON {T} FOR EACH ROW WHEN ({changed}) "
                f"EXECUTE FUNCTION coupons_refuse('{MESSAGE}')"] + [
            f"CREATE TRIGGER {T}_no_{what.lower()} BEFORE {what} ON {T} FOR EACH {each} "
            f"EXECUTE FUNCTION coupons_refuse('{T} rows cannot be deleted')"
            for what, each in (("DELETE", "ROW"), ("TRUNCATE", "STATEMENT"))]
    return []


def _fk(column: str, target: str) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint([column], [f"{target}.id"], name=op.f(f"fk_{T}_{column}_{target}"))


def _ck(name: str, condition: str) -> sa.CheckConstraint:
    return sa.CheckConstraint(condition, name=op.f(f"ck_{T}_{name}"))


def upgrade() -> None:
    op.create_table(
        T,
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("coupon_id", sa.Integer(), nullable=False),
        sa.Column("sale_id", sa.Integer(), nullable=False),
        sa.Column("amount", sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column("eligible_amount", sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column("customer_id", sa.Integer(), nullable=False),
        sa.Column("employee_id", sa.Integer(), nullable=True),
        sa.Column("redeemed_by", sa.Integer(), nullable=False),
        sa.Column("redeemed_at", sa.DateTime(timezone=True), server_default=sa.text("(CURRENT_TIMESTAMP)"),
                  nullable=False),
        sa.Column("reversed_by", sa.Integer(), nullable=True),
        sa.Column("reversed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("reversal_reason", sa.String(length=500), server_default="", nullable=False),
        sa.Column("reversal_event_id", sa.Integer(), nullable=True),
        _ck("amount_positive", "amount > 0"),
        _ck("eligible_above_amount", "eligible_amount > amount"),
        _ck("reversal_together", "(reversed_at IS NULL) = (reversed_by IS NULL) "
                                 "AND (reversed_at IS NULL) = (reversal_event_id IS NULL)"),
        _ck("reversal_reason_required", "reversed_at IS NULL OR length(trim(reversal_reason)) > 0"),
        _fk("coupon_id", "coupons"),
        _fk("sale_id", "sales"),
        _fk("customer_id", "customers"),
        _fk("employee_id", "employees"),
        _fk("redeemed_by", "users"),
        _fk("reversed_by", "users"),
        _fk("reversal_event_id", "sale_events"),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{T}")),
    )
    for name, column in (("uq_coupon_redemptions_open_coupon", "coupon_id"), ("uq_coupon_redemptions_open_sale", "sale_id")):
        op.create_index(name, T, [column], unique=True, sqlite_where=sa.text("reversed_at IS NULL"),
                        postgresql_where=sa.text("reversed_at IS NULL"))
    for column in ("coupon_id", "sale_id", "customer_id", "redeemed_at"):
        op.create_index(f"ix_{T}_{column}", T, [column], unique=False)
    for stmt in _statements(op.get_bind().dialect.name):
        op.execute(stmt)


def downgrade() -> None:
    if op.get_bind().execute(sa.text(f"SELECT count(*) FROM {T}")).scalar():
        raise RuntimeError(
            "Downgrade refused: coupons were used on bills. Dropping their records would leave discounts nobody can "
            "explain. Restore a backup taken before revision d4b8f1c6a3e9 instead.")
    op.drop_table(T)                         # its indexes and triggers go with it
    ids = "(SELECT id FROM permissions WHERE code = 'coupon:redeem')"
    for link in ("role_permissions", "user_permissions"):
        op.execute(f"DELETE FROM {link} WHERE permission_id IN {ids}")
    op.execute("DELETE FROM permissions WHERE code = 'coupon:redeem'")
