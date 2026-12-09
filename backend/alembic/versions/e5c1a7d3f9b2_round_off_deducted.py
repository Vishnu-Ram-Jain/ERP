"""Round Off is deducted: convert the sign of stored values (owner decision 2026-12-09, ERP-DEV-005)

The settlement rules (``purchases.calc_version = 2``) used to ADD Round Off to the monetary
settlement; they now DEDUCT it (``service._compute_settlement``). So that no stored figure
changes, the stored ``round_off`` of every settlement-rule purchase is multiplied by -1:

    before: Total With Tax = Total Cost + Tax + TCS + round_off        (round_off = -0.43)
    after:  Total With Tax = Total Cost + Tax + TCS - round_off        (round_off = +0.43)

Nothing else is touched: Total With Tax, Net Payable, payments and dealer ledger entries are
stored values and stay exactly as they are. Historical purchases (``calc_version`` NULL) keep
their original calculation (which adds Round Off) and are not changed.

A purchase whose Round Off INCREASED its total now holds a negative value. It is kept while
unchanged (``lifecycle.prepare_inputs``); a new negative value is refused.

Downgrade multiplies the same rows by -1 again (the operation is its own inverse), which
restores the previous values exactly. No data is lost either way.

Revision ID: e5c1a7d3f9b2
Revises: d4b8e2f6a1c3
Create Date: 2026-12-09 10:00:00
"""
from typing import Sequence, Union

from alembic import op

revision: str = "e5c1a7d3f9b2"
down_revision: Union[str, None] = "d4b8e2f6a1c3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_FLIP = "UPDATE purchases SET round_off = -round_off WHERE calc_version = 2 AND round_off <> 0"


def upgrade() -> None:
    op.execute(_FLIP)


def downgrade() -> None:
    op.execute(_FLIP)
