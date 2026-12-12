"""dealer_sale_settlement: Dealer Transactions settle dealer sale bills (ERP-DEV-042, owner 2026-12-12)

Additive:

* ``dealer_transaction_allocations.sale_id`` (nullable, indexed, FK ``sales.id``). The
  settlement target may now be 'opening', 'purchase' or 'sale', and each target carries
  exactly its own source id: opening -> neither, purchase -> purchase_id only, sale ->
  sale_id only (check ``target_matches_source``, replacing ``target_matches_purchase``).
* ``sales.dealer_settled`` NUMERIC(14,2) NOT NULL DEFAULT 0, CHECK >= 0: the total of the
  active Dealer Transaction allocations against a dealer bill, maintained by the backend.

Existing rows are kept unchanged: every existing allocation is an opening or purchase
allocation with ``sale_id`` NULL, which satisfies the new check; every existing bill gets
``dealer_settled = 0`` (no sale settlement existed before this revision). No amount, ledger
entry, inventory row or balance changes.

DOWNGRADE IS REFUSED while any sale allocation exists (of any version or status): it would
drop ``sale_id`` and ``dealer_settled`` and leave dealer ledger entries whose settlement
record is gone. Cancel nothing to get round it; restore a backup taken before the upgrade
instead. With no sale allocation, the downgrade restores the previous schema exactly.

Revision ID: c3e7a9d5f1b4
Revises: b5d7f9a1c3e6
Create Date: 2026-12-12 21:00:00
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "c3e7a9d5f1b4"
down_revision: Union[str, None] = "b5d7f9a1c3e6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_T = "dealer_transaction_allocations"
_OLD_TARGETS = "target IN ('opening', 'purchase')"
_OLD_MATCH = "(target = 'opening' AND purchase_id IS NULL) OR (target = 'purchase' AND purchase_id IS NOT NULL)"
_NEW_TARGETS = "target IN ('opening', 'purchase', 'sale')"
_NEW_MATCH = ("(target = 'opening' AND purchase_id IS NULL AND sale_id IS NULL) OR "
              "(target = 'purchase' AND purchase_id IS NOT NULL AND sale_id IS NULL) OR "
              "(target = 'sale' AND sale_id IS NOT NULL AND purchase_id IS NULL)")


def upgrade() -> None:
    with op.batch_alter_table("sales", schema=None) as batch_op:
        batch_op.add_column(sa.Column("dealer_settled", sa.Numeric(14, 2), nullable=False, server_default="0"))
        batch_op.create_check_constraint("dealer_settled_not_negative", "dealer_settled >= 0")

    with op.batch_alter_table(_T, schema=None) as batch_op:
        batch_op.add_column(sa.Column("sale_id", sa.Integer(), nullable=True))
        batch_op.create_foreign_key(batch_op.f("fk_dealer_transaction_allocations_sale_id_sales"),
                                    "sales", ["sale_id"], ["id"])
        batch_op.create_index(batch_op.f("ix_dealer_transaction_allocations_sale_id"), ["sale_id"], unique=False)
        batch_op.drop_constraint(batch_op.f("ck_dealer_transaction_allocations_target_valid"), type_="check")
        batch_op.drop_constraint(batch_op.f("ck_dealer_transaction_allocations_target_matches_purchase"), type_="check")
        batch_op.create_check_constraint("target_valid", _NEW_TARGETS)
        batch_op.create_check_constraint("target_matches_source", _NEW_MATCH)


def downgrade() -> None:
    bind = op.get_bind()
    n = bind.execute(sa.text(f"SELECT count(*) FROM {_T} WHERE target = 'sale' OR sale_id IS NOT NULL")).scalar()
    if n:
        raise RuntimeError(
            f"Downgrade refused: {n} Dealer Transaction allocation(s) settle dealer sale bills. Removing "
            "sale_id and sales.dealer_settled would lose those settlement records while their dealer ledger "
            "entries remain. Restore a backup taken before revision c3e7a9d5f1b4 instead.")
    with op.batch_alter_table(_T, schema=None) as batch_op:
        batch_op.drop_constraint(batch_op.f("ck_dealer_transaction_allocations_target_matches_source"), type_="check")
        batch_op.drop_constraint(batch_op.f("ck_dealer_transaction_allocations_target_valid"), type_="check")
        batch_op.create_check_constraint("target_valid", _OLD_TARGETS)
        batch_op.create_check_constraint("target_matches_purchase", _OLD_MATCH)
        batch_op.drop_index(batch_op.f("ix_dealer_transaction_allocations_sale_id"))
        batch_op.drop_constraint(batch_op.f("fk_dealer_transaction_allocations_sale_id_sales"), type_="foreignkey")
        batch_op.drop_column("sale_id")

    with op.batch_alter_table("sales", schema=None) as batch_op:
        batch_op.drop_constraint(batch_op.f("ck_sales_dealer_settled_not_negative"), type_="check")
        batch_op.drop_column("dealer_settled")
