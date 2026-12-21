"""dealer_bill_credit: credit kept from a dealer sale bill can be settled (owner-approved 2026-12-19)

A dealer sale bill can leave the shop owing the dealer: money paid on a bill that is then
cancelled and kept as credit, or an exchange worth more than the bill kept as credit. That
credit is in the dealer ledger but had no open item, so Dealer Transactions could not settle
it. A Pay may now settle it: allocation target ``'sale_credit'`` (with ``sale_id``).

Schema change on ``dealer_transaction_allocations`` only:

* ``target`` widened from VARCHAR(10) to VARCHAR(20) (``'sale_credit'`` is 11 characters);
* checks ``target_valid`` and ``target_matches_source`` rebuilt to accept ``'sale_credit'``.

Existing rows are unchanged: every existing allocation keeps a target the rebuilt checks still
accept. No amount, ledger entry, bill or balance changes.

DOWNGRADE IS REFUSED while any allocation settles a bill credit (removing it would leave its
ledger entry without a source). Restore a backup taken before the upgrade instead. With no
such allocation, the downgrade restores the previous checks and column length exactly.

Revision ID: b6d2e8f4a1c7
Revises: c4f8a2e6d9b1
Create Date: 2026-12-19
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "b6d2e8f4a1c7"
down_revision: Union[str, None] = "c4f8a2e6d9b1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_A = "dealer_transaction_allocations"
_OLD_TARGETS = "target IN ('opening', 'purchase', 'sale', 'purchase_return')"
_OLD_MATCH = ("(target = 'opening' AND purchase_id IS NULL AND sale_id IS NULL AND purchase_return_id IS NULL) OR "
              "(target = 'purchase' AND purchase_id IS NOT NULL AND sale_id IS NULL AND purchase_return_id IS NULL) OR "
              "(target = 'sale' AND sale_id IS NOT NULL AND purchase_id IS NULL AND purchase_return_id IS NULL) OR "
              "(target = 'purchase_return' AND purchase_return_id IS NOT NULL AND purchase_id IS NULL "
              "AND sale_id IS NULL)")
_NEW_TARGETS = "target IN ('opening', 'purchase', 'sale', 'purchase_return', 'sale_credit')"
_NEW_MATCH = ("(target = 'opening' AND purchase_id IS NULL AND sale_id IS NULL AND purchase_return_id IS NULL) OR "
              "(target IN ('sale', 'sale_credit') AND sale_id IS NOT NULL AND purchase_id IS NULL "
              "AND purchase_return_id IS NULL) OR "
              "(target = 'purchase' AND purchase_id IS NOT NULL AND sale_id IS NULL AND purchase_return_id IS NULL) OR "
              "(target = 'purchase_return' AND purchase_return_id IS NOT NULL AND purchase_id IS NULL "
              "AND sale_id IS NULL)")


def _rebuild(targets: str, match: str, length: int, old_length: int) -> None:
    with op.batch_alter_table(_A, schema=None) as batch_op:
        batch_op.drop_constraint(batch_op.f("ck_dealer_transaction_allocations_target_matches_source"), type_="check")
        batch_op.drop_constraint(batch_op.f("ck_dealer_transaction_allocations_target_valid"), type_="check")
        batch_op.alter_column("target", existing_type=sa.String(length=old_length), type_=sa.String(length=length),
                              existing_nullable=False)
        batch_op.create_check_constraint("target_valid", targets)
        batch_op.create_check_constraint("target_matches_source", match)


def upgrade() -> None:
    _rebuild(_NEW_TARGETS, _NEW_MATCH, 20, 10)


def downgrade() -> None:
    n = op.get_bind().execute(sa.text(f"SELECT count(*) FROM {_A} WHERE target = 'sale_credit'")).scalar()
    if n:
        raise RuntimeError(
            f"Downgrade refused: {n} Dealer Transaction allocation(s) settle credit kept from a dealer sale bill. "
            "Removing them would leave ledger entries without their source. Restore a backup taken before revision "
            "b6d2e8f4a1c7 instead.")
    _rebuild(_OLD_TARGETS, _OLD_MATCH, 10, 20)
