"""purchase settlement rules + dealer ledger (owner decisions 2026-12-04)

Additive only; nothing existing is changed, recalculated or backfilled:

* purchases: calc_version (NULL = historical: keeps its original calculation and is
  never in the dealer ledger), purchase-level tax basis / type / SGST row, and the
  Summary settlement figures (metal value, other charges, gross value, tax base,
  converted charge weight, settlement pure weight, total cost value).
* purchase_items: charges_wt (charges converted to weight at the line's Rate/Grm).
* dealer_ledger_entries: append-only dealer money/metal movements.

Every historical purchase keeps calc_version NULL and its stored figures; every new
column of an existing row is its neutral default (0 / '' / NULL). Downgrade drops only
what this revision adds.

Revision ID: c7e2f4a9b1d5
Revises: a9d4e1c7f3b2
Create Date: 2026-12-04 12:00:00
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "c7e2f4a9b1d5"
down_revision: Union[str, None] = "a9d4e1c7f3b2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_MONEY = sa.Numeric(14, 2)
_WT = sa.Numeric(12, 3)
_PURCHASE_FIGURES = ("metal_value", "other_charges", "gross_value", "tax_base", "total_cost_value")
_PURCHASE_WEIGHTS = ("charges_wt", "settle_pure_wt")


def upgrade() -> None:
    with op.batch_alter_table("purchases", schema=None) as batch_op:
        batch_op.add_column(sa.Column("calc_version", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("tax_basis", sa.String(length=30), server_default="", nullable=False))
        batch_op.add_column(sa.Column("tax_type", sa.String(length=20), server_default="", nullable=False))
        batch_op.add_column(sa.Column("tax_detail_sgst_id", sa.Integer(), nullable=True))
        for name in _PURCHASE_FIGURES:
            batch_op.add_column(sa.Column(name, _MONEY, server_default="0", nullable=False))
        for name in _PURCHASE_WEIGHTS:
            batch_op.add_column(sa.Column(name, _WT, server_default="0", nullable=False))
        batch_op.create_foreign_key(
            "fk_purchases_tax_detail_sgst_id_taxes", "taxes", ["tax_detail_sgst_id"], ["id"]
        )
    with op.batch_alter_table("purchase_items", schema=None) as batch_op:
        batch_op.add_column(sa.Column("charges_wt", _WT, server_default="0", nullable=False))

    op.create_table(
        "dealer_ledger_entries",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("dealer_id", sa.Integer(), sa.ForeignKey("dealers.id"), nullable=False),
        sa.Column("entry_date", sa.Date(), nullable=True),
        sa.Column("source_type", sa.String(length=20), nullable=False),
        sa.Column("source_id", sa.Integer(), nullable=False),
        sa.Column("source_ref", sa.String(length=40), server_default="", nullable=False),
        sa.Column("operation", sa.String(length=20), nullable=False),
        sa.Column("amendment_no", sa.Integer(), nullable=True),
        sa.Column("value", _MONEY, nullable=False),
        sa.Column("metal", _WT, nullable=False),
        sa.Column("reverses_id", sa.Integer(), sa.ForeignKey("dealer_ledger_entries.id"), nullable=True),
        sa.Column("narration", sa.Text(), server_default="", nullable=False),
        sa.Column("created_by", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("(CURRENT_TIMESTAMP)"), nullable=False),
    )
    op.create_index("ix_dealer_ledger_entries_dealer_id", "dealer_ledger_entries", ["dealer_id"])
    op.create_index("ix_dealer_ledger_entries_source_id", "dealer_ledger_entries", ["source_id"])
    op.create_index("ix_dealer_ledger_entries_reverses_id", "dealer_ledger_entries", ["reverses_id"])


def downgrade() -> None:
    op.drop_index("ix_dealer_ledger_entries_reverses_id", table_name="dealer_ledger_entries")
    op.drop_index("ix_dealer_ledger_entries_source_id", table_name="dealer_ledger_entries")
    op.drop_index("ix_dealer_ledger_entries_dealer_id", table_name="dealer_ledger_entries")
    op.drop_table("dealer_ledger_entries")
    with op.batch_alter_table("purchase_items", schema=None) as batch_op:
        batch_op.drop_column("charges_wt")
    with op.batch_alter_table("purchases", schema=None) as batch_op:
        batch_op.drop_constraint("fk_purchases_tax_detail_sgst_id_taxes", type_="foreignkey")
        for name in (*_PURCHASE_WEIGHTS, *_PURCHASE_FIGURES):
            batch_op.drop_column(name)
        batch_op.drop_column("tax_detail_sgst_id")
        batch_op.drop_column("tax_type")
        batch_op.drop_column("tax_basis")
        batch_op.drop_column("calc_version")
