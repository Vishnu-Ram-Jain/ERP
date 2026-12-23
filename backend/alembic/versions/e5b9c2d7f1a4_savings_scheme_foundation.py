"""savings_scheme_foundation: Savings Scheme Batch A (owner approval 2026-12-23)

Additive: eight new tables (scheme types and their purity table, chits and their copy of it, chit history,
payments, payment versions, gift issues) with their indexes. No existing table or row is changed and no row
is inserted. Permissions are added by the application's seed, as always.

DOWNGRADE IS REFUSED once a scheme type or a chit exists: chits hold customers' money and dropping the tables
would destroy their record. Otherwise it drops the eight tables, and the scheme permissions with their grants if
the seed added them.

Revision ID: e5b9c2d7f1a4
Revises: e5a2c8f1d7b3 (WhatsApp; re-parented from c4e7a1d9b2f6 before release, owner 2026-12-23)
Create Date: 2026-12-23 09:00:00
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'e5b9c2d7f1a4'
down_revision: Union[str, None] = 'e5a2c8f1d7b3'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

PERMISSIONS = ("scheme:read", "scheme_type:manage", "scheme:enrol", "scheme:update", "scheme:due_update",
               "scheme:cancel", "scheme:collect", "scheme:backdate", "scheme:import", "scheme:rate_override",
               "scheme:payment_edit", "scheme:payment_cancel", "scheme_gift:issue", "scheme_gift:cancel")


def upgrade() -> None:
    op.create_table('scheme_types',
    sa.Column('name', sa.String(length=80), nullable=False),
    sa.Column('group_code', sa.String(length=12), nullable=False),
    sa.Column('kind', sa.String(length=8), nullable=False),
    sa.Column('months', sa.Integer(), nullable=False),
    sa.Column('min_due', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.Column('max_due', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.Column('bonus_type', sa.String(length=12), nullable=False),
    sa.Column('bonus_value', sa.Numeric(precision=14, scale=3), nullable=False),
    sa.Column('late_rule', sa.String(length=12), nullable=False),
    sa.Column('late_days', sa.Integer(), nullable=True),
    sa.Column('adjustment_type', sa.String(length=12), nullable=False),
    sa.Column('waive_purchase_wastage', sa.Boolean(), nullable=False),
    sa.Column('refund_allowed', sa.Boolean(), nullable=False),
    sa.Column('status', sa.String(length=8), nullable=False),
    sa.Column('remark', sa.Text(), server_default='', nullable=False),
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    sa.Column('created_by', sa.Integer(), nullable=True),
    sa.Column('updated_by', sa.Integer(), nullable=True),
    sa.CheckConstraint("(kind = 'money' AND adjustment_type IN ('INR', 'NO_WA_MC')) OR (kind = 'weight' AND adjustment_type IN ('WEIGHT', 'NO_WT_WA_MC'))", name=op.f('ck_scheme_types_adjustment_valid')),
    sa.CheckConstraint("bonus_type IN ('none', 'flat', 'percent', 'instalments')", name=op.f('ck_scheme_types_bonus_type_valid')),
    sa.CheckConstraint("kind IN ('money', 'weight')", name=op.f('ck_scheme_types_kind_valid')),
    sa.CheckConstraint("late_rule IN ('flexible', 'within_days')", name=op.f('ck_scheme_types_late_rule_valid')),
    sa.CheckConstraint("status IN ('draft', 'active', 'stopped')", name=op.f('ck_scheme_types_status_valid')),
    sa.CheckConstraint('bonus_value >= 0', name=op.f('ck_scheme_types_bonus_value_valid')),
    sa.CheckConstraint('min_due > 0 AND max_due >= min_due', name=op.f('ck_scheme_types_due_range_valid')),
    sa.CheckConstraint('months >= 1 AND months <= 60', name=op.f('ck_scheme_types_months_valid')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_scheme_types')),
    sa.UniqueConstraint('group_code', name=op.f('uq_scheme_types_group_code'))
    )
    with op.batch_alter_table('scheme_types', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_scheme_types_status'), ['status'], unique=False)

    op.create_table('scheme_chits',
    sa.Column('chit_no', sa.String(length=20), nullable=False),
    sa.Column('group_code', sa.String(length=12), nullable=False),
    sa.Column('serial', sa.Integer(), nullable=False),
    sa.Column('scheme_type_id', sa.Integer(), nullable=False),
    sa.Column('scheme_name', sa.String(length=80), nullable=False),
    sa.Column('branch_id', sa.Integer(), nullable=False),
    sa.Column('customer_id', sa.Integer(), nullable=False),
    sa.Column('customer_name', sa.String(length=200), nullable=False),
    sa.Column('customer_mobile', sa.String(length=20), server_default='', nullable=False),
    sa.Column('customer_address', sa.Text(), server_default='', nullable=False),
    sa.Column('employee_id', sa.Integer(), nullable=True),
    sa.Column('employee_name', sa.String(length=120), server_default='', nullable=False),
    sa.Column('enrol_date', sa.Date(), nullable=False),
    sa.Column('maturity_date', sa.Date(), nullable=False),
    sa.Column('enrolment_type', sa.String(length=20), server_default='New', nullable=False),
    sa.Column('collection_type', sa.String(length=30), server_default='Direct', nullable=False),
    sa.Column('kind', sa.String(length=8), nullable=False),
    sa.Column('months', sa.Integer(), nullable=False),
    sa.Column('instalment', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.Column('bonus_type', sa.String(length=12), nullable=False),
    sa.Column('bonus_value', sa.Numeric(precision=14, scale=3), nullable=False),
    sa.Column('late_rule', sa.String(length=12), nullable=False),
    sa.Column('late_days', sa.Integer(), nullable=True),
    sa.Column('adjustment_type', sa.String(length=12), nullable=False),
    sa.Column('waive_purchase_wastage', sa.Boolean(), nullable=False),
    sa.Column('refund_allowed', sa.Boolean(), nullable=False),
    sa.Column('terms', sa.JSON(), nullable=False),
    sa.Column('due_offset', sa.Integer(), server_default='0', nullable=False),
    sa.Column('credibility', sa.String(length=8), server_default='neutral', nullable=False),
    sa.Column('status', sa.String(length=10), nullable=False),
    sa.Column('source_ref', sa.String(length=40), server_default='', nullable=False),
    sa.Column('remark', sa.Text(), server_default='', nullable=False),
    sa.Column('cancelled_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('cancelled_by', sa.Integer(), nullable=True),
    sa.Column('cancel_reason', sa.Text(), server_default='', nullable=False),
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    sa.Column('created_by', sa.Integer(), nullable=True),
    sa.Column('updated_by', sa.Integer(), nullable=True),
    sa.CheckConstraint("credibility IN ('good', 'neutral', 'poor')", name=op.f('ck_scheme_chits_credibility_valid')),
    sa.CheckConstraint("kind IN ('money', 'weight')", name=op.f('ck_scheme_chits_kind_valid')),
    sa.CheckConstraint("status IN ('active', 'closed', 'cancelled')", name=op.f('ck_scheme_chits_status_valid')),
    sa.CheckConstraint('due_offset >= 0', name=op.f('ck_scheme_chits_due_offset_valid')),
    sa.CheckConstraint('instalment > 0', name=op.f('ck_scheme_chits_instalment_positive')),
    sa.CheckConstraint('serial >= 1 AND serial <= 9999', name=op.f('ck_scheme_chits_serial_valid')),
    sa.ForeignKeyConstraint(['branch_id'], ['branches.id'], name=op.f('fk_scheme_chits_branch_id_branches')),
    sa.ForeignKeyConstraint(['customer_id'], ['customers.id'], name=op.f('fk_scheme_chits_customer_id_customers')),
    sa.ForeignKeyConstraint(['employee_id'], ['employees.id'], name=op.f('fk_scheme_chits_employee_id_employees')),
    sa.ForeignKeyConstraint(['scheme_type_id'], ['scheme_types.id'], name=op.f('fk_scheme_chits_scheme_type_id_scheme_types')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_scheme_chits')),
    sa.UniqueConstraint('chit_no', name=op.f('uq_scheme_chits_chit_no')),
    sa.UniqueConstraint('group_code', 'serial', name='uq_scheme_chits_group_serial')
    )
    with op.batch_alter_table('scheme_chits', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_scheme_chits_customer_id'), ['customer_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_scheme_chits_enrol_date'), ['enrol_date'], unique=False)
        batch_op.create_index(batch_op.f('ix_scheme_chits_maturity_date'), ['maturity_date'], unique=False)
        batch_op.create_index(batch_op.f('ix_scheme_chits_scheme_type_id'), ['scheme_type_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_scheme_chits_status'), ['status'], unique=False)

    op.create_table('scheme_type_adjustments',
    sa.Column('scheme_type_id', sa.Integer(), nullable=False),
    sa.Column('purity_id', sa.Integer(), nullable=False),
    sa.Column('wastage_charge', sa.Numeric(precision=14, scale=3), nullable=False),
    sa.Column('wastage_charge_type', sa.String(length=4), nullable=False),
    sa.Column('mc_charge', sa.Numeric(precision=14, scale=3), nullable=False),
    sa.Column('mc_charge_type', sa.String(length=4), nullable=False),
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.CheckConstraint("wastage_charge_type IN ('%', 'flat') AND mc_charge_type IN ('%', 'flat')", name=op.f('ck_scheme_type_adjustments_charge_types_valid')),
    sa.CheckConstraint('wastage_charge >= 0 AND mc_charge >= 0', name=op.f('ck_scheme_type_adjustments_charges_positive')),
    sa.ForeignKeyConstraint(['purity_id'], ['purities.id'], name=op.f('fk_scheme_type_adjustments_purity_id_purities')),
    sa.ForeignKeyConstraint(['scheme_type_id'], ['scheme_types.id'], name=op.f('fk_scheme_type_adjustments_scheme_type_id_scheme_types')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_scheme_type_adjustments')),
    sa.UniqueConstraint('scheme_type_id', 'purity_id', name='uq_scheme_type_adjustments_purity')
    )
    with op.batch_alter_table('scheme_type_adjustments', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_scheme_type_adjustments_scheme_type_id'), ['scheme_type_id'], unique=False)

    op.create_table('scheme_chit_adjustments',
    sa.Column('chit_id', sa.Integer(), nullable=False),
    sa.Column('purity_id', sa.Integer(), nullable=False),
    sa.Column('purity_label', sa.String(length=40), server_default='', nullable=False),
    sa.Column('purity_value', sa.Numeric(precision=6, scale=3), nullable=False),
    sa.Column('wastage_charge', sa.Numeric(precision=14, scale=3), nullable=False),
    sa.Column('wastage_charge_type', sa.String(length=4), nullable=False),
    sa.Column('mc_charge', sa.Numeric(precision=14, scale=3), nullable=False),
    sa.Column('mc_charge_type', sa.String(length=4), nullable=False),
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.ForeignKeyConstraint(['chit_id'], ['scheme_chits.id'], name=op.f('fk_scheme_chit_adjustments_chit_id_scheme_chits')),
    sa.ForeignKeyConstraint(['purity_id'], ['purities.id'], name=op.f('fk_scheme_chit_adjustments_purity_id_purities')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_scheme_chit_adjustments')),
    sa.UniqueConstraint('chit_id', 'purity_id', name='uq_scheme_chit_adjustments_purity')
    )
    with op.batch_alter_table('scheme_chit_adjustments', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_scheme_chit_adjustments_chit_id'), ['chit_id'], unique=False)

    op.create_table('scheme_events',
    sa.Column('chit_id', sa.Integer(), nullable=False),
    sa.Column('event_no', sa.Integer(), nullable=False),
    sa.Column('kind', sa.String(length=24), nullable=False),
    sa.Column('event_date', sa.Date(), nullable=False),
    sa.Column('idempotency_key', sa.String(length=128), nullable=True),
    sa.Column('request_hash', sa.String(length=64), server_default='', nullable=False),
    sa.Column('reason', sa.Text(), server_default='', nullable=False),
    sa.Column('details', sa.JSON(), nullable=True),
    sa.Column('created_by', sa.Integer(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.ForeignKeyConstraint(['chit_id'], ['scheme_chits.id'], name=op.f('fk_scheme_events_chit_id_scheme_chits')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_scheme_events')),
    sa.UniqueConstraint('chit_id', 'event_no', name='uq_scheme_events_chit_event_no'),
    sa.UniqueConstraint('idempotency_key', name=op.f('uq_scheme_events_idempotency_key'))
    )
    with op.batch_alter_table('scheme_events', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_scheme_events_chit_id'), ['chit_id'], unique=False)

    op.create_table('scheme_gift_issues',
    sa.Column('chit_id', sa.Integer(), nullable=False),
    sa.Column('item', sa.String(length=120), nullable=False),
    sa.Column('quantity', sa.Integer(), nullable=False),
    sa.Column('issue_date', sa.Date(), nullable=False),
    sa.Column('employee_id', sa.Integer(), nullable=True),
    sa.Column('employee_name', sa.String(length=120), server_default='', nullable=False),
    sa.Column('remarks', sa.Text(), server_default='', nullable=False),
    sa.Column('status', sa.String(length=10), nullable=False),
    sa.Column('cancel_reason', sa.Text(), server_default='', nullable=False),
    sa.Column('cancelled_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('cancelled_by', sa.Integer(), nullable=True),
    sa.Column('created_by', sa.Integer(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.CheckConstraint("status IN ('issued', 'cancelled')", name=op.f('ck_scheme_gift_issues_status_valid')),
    sa.CheckConstraint('quantity >= 1', name=op.f('ck_scheme_gift_issues_quantity_positive')),
    sa.ForeignKeyConstraint(['chit_id'], ['scheme_chits.id'], name=op.f('fk_scheme_gift_issues_chit_id_scheme_chits')),
    sa.ForeignKeyConstraint(['employee_id'], ['employees.id'], name=op.f('fk_scheme_gift_issues_employee_id_employees')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_scheme_gift_issues'))
    )
    with op.batch_alter_table('scheme_gift_issues', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_scheme_gift_issues_chit_id'), ['chit_id'], unique=False)

    op.create_table('scheme_payments',
    sa.Column('receipt_no', sa.String(length=24), nullable=True),
    sa.Column('chit_id', sa.Integer(), nullable=False),
    sa.Column('event_id', sa.Integer(), nullable=False),
    sa.Column('entry_kind', sa.String(length=10), nullable=False),
    sa.Column('entered_on', sa.Date(), nullable=False),
    sa.Column('posting_date', sa.Date(), nullable=True),
    sa.Column('source_ref', sa.String(length=40), server_default='', nullable=False),
    sa.Column('status', sa.String(length=10), nullable=False),
    sa.Column('version', sa.Integer(), nullable=False),
    sa.Column('cancel_reason', sa.Text(), server_default='', nullable=False),
    sa.Column('cancelled_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('cancelled_by', sa.Integer(), nullable=True),
    sa.Column('created_by', sa.Integer(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    sa.Column('payment_date', sa.Date(), nullable=False),
    sa.Column('instalments', sa.Integer(), nullable=False),
    sa.Column('amount', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.Column('rate', sa.Numeric(precision=14, scale=2), nullable=True),
    sa.Column('grams', sa.Numeric(precision=12, scale=3), nullable=True),
    sa.Column('mode', sa.String(length=30), nullable=False),
    sa.Column('reference', sa.String(length=60), server_default='', nullable=False),
    sa.Column('agent_id', sa.Integer(), nullable=True),
    sa.Column('agent_name', sa.String(length=120), server_default='', nullable=False),
    sa.Column('counter_no', sa.String(length=20), server_default='', nullable=False),
    sa.Column('collection_type', sa.String(length=30), server_default='Direct', nullable=False),
    sa.Column('remarks', sa.Text(), server_default='', nullable=False),
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.CheckConstraint("entry_kind IN ('current', 'late', 'imported')", name=op.f('ck_scheme_payments_entry_kind_valid')),
    sa.CheckConstraint("status IN ('active', 'cancelled')", name=op.f('ck_scheme_payments_status_valid')),
    sa.CheckConstraint('(rate IS NULL AND grams IS NULL) OR (rate > 0 AND grams > 0)', name=op.f('ck_scheme_payments_weight_figures')),
    sa.CheckConstraint('amount > 0 AND instalments >= 1', name=op.f('ck_scheme_payments_amount_positive')),
    sa.CheckConstraint('version >= 1', name=op.f('ck_scheme_payments_version_positive')),
    sa.ForeignKeyConstraint(['agent_id'], ['employees.id'], name=op.f('fk_scheme_payments_agent_id_employees')),
    sa.ForeignKeyConstraint(['chit_id'], ['scheme_chits.id'], name=op.f('fk_scheme_payments_chit_id_scheme_chits')),
    sa.ForeignKeyConstraint(['event_id'], ['scheme_events.id'], name=op.f('fk_scheme_payments_event_id_scheme_events')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_scheme_payments')),
    sa.UniqueConstraint('receipt_no', name=op.f('uq_scheme_payments_receipt_no'))
    )
    with op.batch_alter_table('scheme_payments', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_scheme_payments_chit_id'), ['chit_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_scheme_payments_posting_date'), ['posting_date'], unique=False)
        batch_op.create_index(batch_op.f('ix_scheme_payments_status'), ['status'], unique=False)

    op.create_table('scheme_payment_versions',
    sa.Column('payment_id', sa.Integer(), nullable=False),
    sa.Column('version', sa.Integer(), nullable=False),
    sa.Column('event_id', sa.Integer(), nullable=False),
    sa.Column('reason', sa.Text(), server_default='', nullable=False),
    sa.Column('created_by', sa.Integer(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    sa.Column('payment_date', sa.Date(), nullable=False),
    sa.Column('instalments', sa.Integer(), nullable=False),
    sa.Column('amount', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.Column('rate', sa.Numeric(precision=14, scale=2), nullable=True),
    sa.Column('grams', sa.Numeric(precision=12, scale=3), nullable=True),
    sa.Column('mode', sa.String(length=30), nullable=False),
    sa.Column('reference', sa.String(length=60), server_default='', nullable=False),
    sa.Column('agent_id', sa.Integer(), nullable=True),
    sa.Column('agent_name', sa.String(length=120), server_default='', nullable=False),
    sa.Column('counter_no', sa.String(length=20), server_default='', nullable=False),
    sa.Column('collection_type', sa.String(length=30), server_default='Direct', nullable=False),
    sa.Column('remarks', sa.Text(), server_default='', nullable=False),
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.ForeignKeyConstraint(['agent_id'], ['employees.id'], name=op.f('fk_scheme_payment_versions_agent_id_employees')),
    sa.ForeignKeyConstraint(['event_id'], ['scheme_events.id'], name=op.f('fk_scheme_payment_versions_event_id_scheme_events')),
    sa.ForeignKeyConstraint(['payment_id'], ['scheme_payments.id'], name=op.f('fk_scheme_payment_versions_payment_id_scheme_payments')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_scheme_payment_versions')),
    sa.UniqueConstraint('payment_id', 'version', name='uq_scheme_payment_versions_version')
    )
    with op.batch_alter_table('scheme_payment_versions', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_scheme_payment_versions_payment_id'), ['payment_id'], unique=False)



def downgrade() -> None:
    bind = op.get_bind()
    if any(bind.execute(sa.text(f"SELECT count(*) FROM {t}")).scalar() for t in ("scheme_types", "scheme_chits")):
        raise RuntimeError(
            "Downgrade refused: scheme types or chits exist. Dropping their tables would destroy customers' scheme "
            "records. Restore a backup taken before revision e5b9c2d7f1a4 instead.")
    with op.batch_alter_table('scheme_payment_versions', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_scheme_payment_versions_payment_id'))

    op.drop_table('scheme_payment_versions')
    with op.batch_alter_table('scheme_payments', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_scheme_payments_status'))
        batch_op.drop_index(batch_op.f('ix_scheme_payments_posting_date'))
        batch_op.drop_index(batch_op.f('ix_scheme_payments_chit_id'))

    op.drop_table('scheme_payments')
    with op.batch_alter_table('scheme_gift_issues', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_scheme_gift_issues_chit_id'))

    op.drop_table('scheme_gift_issues')
    with op.batch_alter_table('scheme_events', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_scheme_events_chit_id'))

    op.drop_table('scheme_events')
    with op.batch_alter_table('scheme_chit_adjustments', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_scheme_chit_adjustments_chit_id'))

    op.drop_table('scheme_chit_adjustments')
    with op.batch_alter_table('scheme_type_adjustments', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_scheme_type_adjustments_scheme_type_id'))

    op.drop_table('scheme_type_adjustments')
    with op.batch_alter_table('scheme_chits', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_scheme_chits_status'))
        batch_op.drop_index(batch_op.f('ix_scheme_chits_scheme_type_id'))
        batch_op.drop_index(batch_op.f('ix_scheme_chits_maturity_date'))
        batch_op.drop_index(batch_op.f('ix_scheme_chits_enrol_date'))
        batch_op.drop_index(batch_op.f('ix_scheme_chits_customer_id'))

    op.drop_table('scheme_chits')
    with op.batch_alter_table('scheme_types', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_scheme_types_status'))

    op.drop_table('scheme_types')
    codes = ", ".join(f"'{c}'" for c in PERMISSIONS)
    ids = f"(SELECT id FROM permissions WHERE code IN ({codes}))"
    for link in ("role_permissions", "user_permissions"):
        op.execute(f"DELETE FROM {link} WHERE permission_id IN {ids}")
    op.execute(f"DELETE FROM permissions WHERE code IN ({codes})")
