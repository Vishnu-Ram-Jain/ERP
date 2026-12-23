"""savings_scheme_redemption: Savings Scheme Batch C (owner approval 2026-12-23)

Additive columns only, no new table, no row written:

* ``sales.scheme_paid``: what a scheme disbursement paid on a bill (mode "Chit", not money), default 0;
* ``product_order_payments.disbursement_entry_id``: a scheme transfer to an order (and its return), NULL for money;
* ``scheme_disbursement_entries``: ``rounding``, ``waiver``, ``covered_grams`` (P6) and ``details`` (per-line working).

DOWNGRADE IS REFUSED once a scheme has been used on a bill or an order (the figures would be lost). Otherwise it
drops the columns (SQLite recreates those tables, as the earlier migrations' downgrades do).

Revision ID: b8e4d1f6a3c7
Revises: f7d3a8c5e2b9
Create Date: 2026-12-23 18:00:00
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'b8e4d1f6a3c7'
down_revision: Union[str, None] = 'f7d3a8c5e2b9'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table('product_order_payments', schema=None) as batch_op:
        batch_op.add_column(sa.Column('disbursement_entry_id', sa.Integer(), nullable=True))
        batch_op.create_index(batch_op.f('ix_product_order_payments_disbursement_entry_id'), ['disbursement_entry_id'], unique=False)

    with op.batch_alter_table('sales', schema=None) as batch_op:
        batch_op.add_column(sa.Column('scheme_paid', sa.Numeric(precision=14, scale=2), server_default='0', nullable=False))

    with op.batch_alter_table('scheme_disbursement_entries', schema=None) as batch_op:
        batch_op.add_column(sa.Column('rounding', sa.Numeric(precision=14, scale=2), server_default='0', nullable=False))
        batch_op.add_column(sa.Column('waiver', sa.Numeric(precision=14, scale=2), server_default='0', nullable=False))
        batch_op.add_column(sa.Column('covered_grams', sa.Numeric(precision=12, scale=3), server_default='0', nullable=False))
        batch_op.add_column(sa.Column('details', sa.JSON(), nullable=True))



def downgrade() -> None:
    bind = op.get_bind()
    used = bind.execute(sa.text("SELECT count(*) FROM scheme_disbursement_entries WHERE kind IN ('use', 'reversal')")).scalar()
    if used or bind.execute(sa.text("SELECT count(*) FROM sales WHERE scheme_paid <> 0")).scalar():
        raise RuntimeError(
            "Downgrade refused: savings schemes have been used on bills or orders. Dropping the columns would lose "
            "those figures. Restore a backup taken before revision b8e4d1f6a3c7 instead.")
    with op.batch_alter_table('scheme_disbursement_entries', schema=None) as batch_op:
        batch_op.drop_column('details')
        batch_op.drop_column('covered_grams')
        batch_op.drop_column('waiver')
        batch_op.drop_column('rounding')

    with op.batch_alter_table('sales', schema=None) as batch_op:
        batch_op.drop_column('scheme_paid')

    with op.batch_alter_table('product_order_payments', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_product_order_payments_disbursement_entry_id'))
        batch_op.drop_column('disbursement_entry_id')
