"""savings_scheme_closure: Savings Scheme Batch B (owner approval 2026-12-23)

Additive: two new tables, ``scheme_disbursements`` (the closure of a chit, Dis. ID, with one active
disbursement per chit) and ``scheme_disbursement_entries`` (refunds now; uses on bills and orders and their
reversals in Batch C). No existing table or row is changed and no row is inserted. Permissions are added by the
application's seed.

DOWNGRADE IS REFUSED once a disbursement exists (it is a customer's balance). Otherwise it drops the two tables
and the Batch B permissions with their grants if the seed added them.

Revision ID: f7d3a8c5e2b9
Revises: e5b9c2d7f1a4
Create Date: 2026-12-23 12:00:00
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'f7d3a8c5e2b9'
down_revision: Union[str, None] = 'e5b9c2d7f1a4'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

PERMISSIONS = ("scheme:close", "scheme:offer", "scheme:close_cancel", "scheme:refund")


def upgrade() -> None:
    op.create_table('scheme_disbursements',
    sa.Column('disb_no', sa.String(length=24), nullable=False),
    sa.Column('chit_id', sa.Integer(), nullable=False),
    sa.Column('branch_id', sa.Integer(), nullable=False),
    sa.Column('disb_date', sa.Date(), nullable=False),
    sa.Column('closure_type', sa.String(length=10), nullable=False),
    sa.Column('basis', sa.String(length=8), nullable=False),
    sa.Column('disbursement_type', sa.String(length=12), nullable=False),
    sa.Column('rate', sa.Numeric(precision=14, scale=2), nullable=True),
    sa.Column('employee_id', sa.Integer(), nullable=True),
    sa.Column('employee_name', sa.String(length=120), server_default='', nullable=False),
    sa.Column('principal_cost', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.Column('principal_grams', sa.Numeric(precision=12, scale=3), nullable=True),
    sa.Column('principal_open', sa.Numeric(precision=14, scale=3), nullable=False),
    sa.Column('bonus_eligible', sa.Boolean(), nullable=False),
    sa.Column('bonus_open', sa.Numeric(precision=14, scale=3), nullable=False),
    sa.Column('bonus_value', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.Column('offer_amount', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.Column('offer_reason', sa.Text(), server_default='', nullable=False),
    sa.Column('offer_left', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.Column('bonus_left', sa.Numeric(precision=14, scale=3), nullable=False),
    sa.Column('principal_left', sa.Numeric(precision=14, scale=3), nullable=False),
    sa.Column('cost_left', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.Column('remarks', sa.Text(), server_default='', nullable=False),
    sa.Column('status', sa.String(length=10), nullable=False),
    sa.Column('cancel_reason', sa.Text(), server_default='', nullable=False),
    sa.Column('cancelled_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('cancelled_by', sa.Integer(), nullable=True),
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    sa.Column('created_by', sa.Integer(), nullable=True),
    sa.Column('updated_by', sa.Integer(), nullable=True),
    sa.CheckConstraint("basis IN ('INR', 'WEIGHT')", name=op.f('ck_scheme_disbursements_basis_valid')),
    sa.CheckConstraint("closure_type = 'maturity' OR (bonus_open = 0 AND offer_amount = 0 AND basis = 'INR')", name=op.f('ck_scheme_disbursements_early_is_principal_only')),
    sa.CheckConstraint("closure_type IN ('maturity', 'early')", name=op.f('ck_scheme_disbursements_closure_type_valid')),
    sa.CheckConstraint("disbursement_type IN ('sale', 'new_advance')", name=op.f('ck_scheme_disbursements_disbursement_type_valid')),
    sa.CheckConstraint("status IN ('active', 'cancelled')", name=op.f('ck_scheme_disbursements_status_valid')),
    sa.CheckConstraint('offer_left <= offer_amount AND cost_left <= principal_cost', name=op.f('ck_scheme_disbursements_balances_bounded')),
    sa.CheckConstraint('offer_left >= 0 AND bonus_left >= 0 AND principal_left >= 0 AND cost_left >= 0', name=op.f('ck_scheme_disbursements_balances_positive')),
    sa.ForeignKeyConstraint(['branch_id'], ['branches.id'], name=op.f('fk_scheme_disbursements_branch_id_branches')),
    sa.ForeignKeyConstraint(['chit_id'], ['scheme_chits.id'], name=op.f('fk_scheme_disbursements_chit_id_scheme_chits')),
    sa.ForeignKeyConstraint(['employee_id'], ['employees.id'], name=op.f('fk_scheme_disbursements_employee_id_employees')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_scheme_disbursements')),
    sa.UniqueConstraint('disb_no', name=op.f('uq_scheme_disbursements_disb_no'))
    )
    with op.batch_alter_table('scheme_disbursements', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_scheme_disbursements_chit_id'), ['chit_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_scheme_disbursements_disb_date'), ['disb_date'], unique=False)
        batch_op.create_index(batch_op.f('ix_scheme_disbursements_status'), ['status'], unique=False)
        batch_op.create_index('uq_scheme_disbursements_active', ['chit_id'], unique=True, sqlite_where=sa.text("status = 'active'"), postgresql_where=sa.text("status = 'active'"))

    op.create_table('scheme_disbursement_entries',
    sa.Column('disbursement_id', sa.Integer(), nullable=False),
    sa.Column('event_id', sa.Integer(), nullable=False),
    sa.Column('kind', sa.String(length=10), nullable=False),
    sa.Column('entry_date', sa.Date(), nullable=False),
    sa.Column('offer', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.Column('bonus', sa.Numeric(precision=14, scale=3), nullable=False),
    sa.Column('principal', sa.Numeric(precision=14, scale=3), nullable=False),
    sa.Column('cost', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.Column('forfeited_offer', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.Column('forfeited_bonus', sa.Numeric(precision=14, scale=3), nullable=False),
    sa.Column('amount', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.Column('rate', sa.Numeric(precision=14, scale=2), nullable=True),
    sa.Column('mode', sa.String(length=30), server_default='', nullable=False),
    sa.Column('reference', sa.String(length=60), server_default='', nullable=False),
    sa.Column('source_type', sa.String(length=12), server_default='', nullable=False),
    sa.Column('source_id', sa.Integer(), nullable=True),
    sa.Column('reverses_id', sa.Integer(), nullable=True),
    sa.Column('reason', sa.Text(), server_default='', nullable=False),
    sa.Column('created_by', sa.Integer(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.CheckConstraint("kind IN ('refund', 'use', 'reversal')", name=op.f('ck_scheme_disbursement_entries_kind_valid')),
    sa.CheckConstraint('offer >= 0 AND bonus >= 0 AND principal >= 0 AND cost >= 0 AND amount >= 0', name=op.f('ck_scheme_disbursement_entries_parts_positive')),
    sa.ForeignKeyConstraint(['disbursement_id'], ['scheme_disbursements.id'], name=op.f('fk_scheme_disbursement_entries_disbursement_id_scheme_disbursements')),
    sa.ForeignKeyConstraint(['event_id'], ['scheme_events.id'], name=op.f('fk_scheme_disbursement_entries_event_id_scheme_events')),
    sa.ForeignKeyConstraint(['reverses_id'], ['scheme_disbursement_entries.id'], name=op.f('fk_scheme_disbursement_entries_reverses_id_scheme_disbursement_entries')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_scheme_disbursement_entries')),
    sa.UniqueConstraint('reverses_id', name='uq_scheme_disbursement_entries_reverses')
    )
    with op.batch_alter_table('scheme_disbursement_entries', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_scheme_disbursement_entries_disbursement_id'), ['disbursement_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_scheme_disbursement_entries_entry_date'), ['entry_date'], unique=False)



def downgrade() -> None:
    bind = op.get_bind()
    if bind.execute(sa.text("SELECT count(*) FROM scheme_disbursements")).scalar():
        raise RuntimeError(
            "Downgrade refused: scheme disbursements exist. Dropping them would destroy customers' scheme balances. "
            "Restore a backup taken before revision f7d3a8c5e2b9 instead.")
    with op.batch_alter_table('scheme_disbursement_entries', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_scheme_disbursement_entries_entry_date'))
        batch_op.drop_index(batch_op.f('ix_scheme_disbursement_entries_disbursement_id'))

    op.drop_table('scheme_disbursement_entries')
    with op.batch_alter_table('scheme_disbursements', schema=None) as batch_op:
        batch_op.drop_index('uq_scheme_disbursements_active', sqlite_where=sa.text("status = 'active'"), postgresql_where=sa.text("status = 'active'"))
        batch_op.drop_index(batch_op.f('ix_scheme_disbursements_status'))
        batch_op.drop_index(batch_op.f('ix_scheme_disbursements_disb_date'))
        batch_op.drop_index(batch_op.f('ix_scheme_disbursements_chit_id'))

    op.drop_table('scheme_disbursements')
    codes = ", ".join(f"'{c}'" for c in PERMISSIONS)
    ids = f"(SELECT id FROM permissions WHERE code IN ({codes}))"
    for link in ("role_permissions", "user_permissions"):
        op.execute(f"DELETE FROM {link} WHERE permission_id IN {ids}")
    op.execute(f"DELETE FROM permissions WHERE code IN ({codes})")
