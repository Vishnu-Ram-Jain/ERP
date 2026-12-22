"""reporting_expenses: Expenses and Reporting Phase 1 (owner-approved 2026-12-18)

Additive: four new tables, no change to any existing table or row.

* ``expense_categories`` and ``expense_subcategories`` (the configuration; soft delete, unique
  names, a subcategory belongs to one category).
* ``expenses``: one operating expense (unique number and Idempotency-Key; amount > 0; status
  active / cancelled; version >= 1; optional receipt attachment).
* ``expense_payments``: the money of each expense version by mode (amount > 0; one row per mode
  and version).

Not a schema change: the permissions ``expense:read``, ``expense:create``, ``expense:edit``,
``expense:cancel``, ``expense_meta:manage`` and ``report:profit_loss`` (added by the
application's permission catalogue; Admin only by default).

Downgrade is refused while any expense, category or subcategory exists (it would lose them);
otherwise it drops the tables and removes the permissions with their grants.

Revision ID: c4f8a2e6d9b1
Revises: e7b3d9f1a5c8
Create Date: 2026-12-18
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

import app.common.types

revision: str = "c4f8a2e6d9b1"
down_revision: Union[str, None] = "e7b3d9f1a5c8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_PERMS = ("expense:read", "expense:create", "expense:edit", "expense:cancel", "expense_meta:manage",
          "report:profit_loss")


def upgrade() -> None:
    op.create_table('expense_categories',
    sa.Column('name', sa.String(length=120), nullable=False),
    sa.Column('description', sa.Text(), server_default='', nullable=False),
    sa.Column('is_active', sa.Boolean(), nullable=False),
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('created_at', app.common.types.UTCDateTime(timezone=True), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=False),
    sa.Column('updated_at', app.common.types.UTCDateTime(timezone=True), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=False),
    sa.Column('created_by', sa.Integer(), nullable=True),
    sa.Column('updated_by', sa.Integer(), nullable=True),
    sa.Column('is_deleted', sa.Boolean(), nullable=False),
    sa.Column('deleted_at', app.common.types.UTCDateTime(timezone=True), nullable=True),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_expense_categories')),
    sa.UniqueConstraint('name', name=op.f('uq_expense_categories_name'))
    )
    with op.batch_alter_table('expense_categories', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_expense_categories_is_deleted'), ['is_deleted'], unique=False)

    op.create_table('expense_subcategories',
    sa.Column('category_id', sa.Integer(), nullable=False),
    sa.Column('name', sa.String(length=120), nullable=False),
    sa.Column('description', sa.Text(), server_default='', nullable=False),
    sa.Column('is_active', sa.Boolean(), nullable=False),
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('created_at', app.common.types.UTCDateTime(timezone=True), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=False),
    sa.Column('updated_at', app.common.types.UTCDateTime(timezone=True), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=False),
    sa.Column('created_by', sa.Integer(), nullable=True),
    sa.Column('updated_by', sa.Integer(), nullable=True),
    sa.Column('is_deleted', sa.Boolean(), nullable=False),
    sa.Column('deleted_at', app.common.types.UTCDateTime(timezone=True), nullable=True),
    sa.ForeignKeyConstraint(['category_id'], ['expense_categories.id'], name=op.f('fk_expense_subcategories_category_id_expense_categories')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_expense_subcategories')),
    sa.UniqueConstraint('category_id', 'name', name='uq_expense_subcategories_category_name')
    )
    with op.batch_alter_table('expense_subcategories', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_expense_subcategories_category_id'), ['category_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_expense_subcategories_is_deleted'), ['is_deleted'], unique=False)

    op.create_table('expenses',
    sa.Column('expense_no', sa.String(length=30), nullable=False),
    sa.Column('expense_date', sa.Date(), nullable=False),
    sa.Column('branch_id', sa.Integer(), nullable=False),
    sa.Column('category_id', sa.Integer(), nullable=False),
    sa.Column('subcategory_id', sa.Integer(), nullable=True),
    sa.Column('amount', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.Column('paid_to', sa.String(length=150), server_default='', nullable=False),
    sa.Column('description', sa.Text(), server_default='', nullable=False),
    sa.Column('bill_no', sa.String(length=60), server_default='', nullable=False),
    sa.Column('attachment_path', sa.String(length=255), server_default='', nullable=False),
    sa.Column('status', sa.String(length=12), nullable=False),
    sa.Column('version', sa.Integer(), nullable=False),
    sa.Column('cancel_reason', sa.Text(), server_default='', nullable=False),
    sa.Column('cancelled_at', app.common.types.UTCDateTime(timezone=True), nullable=True),
    sa.Column('cancelled_by', sa.Integer(), nullable=True),
    sa.Column('idempotency_key', sa.String(length=128), nullable=True),
    sa.Column('request_hash', sa.String(length=64), server_default='', nullable=False),
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('created_at', app.common.types.UTCDateTime(timezone=True), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=False),
    sa.Column('updated_at', app.common.types.UTCDateTime(timezone=True), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=False),
    sa.Column('created_by', sa.Integer(), nullable=True),
    sa.Column('updated_by', sa.Integer(), nullable=True),
    sa.CheckConstraint("status IN ('active', 'cancelled')", name=op.f('ck_expenses_status_valid')),
    sa.CheckConstraint('amount > 0', name=op.f('ck_expenses_amount_positive')),
    sa.CheckConstraint('version >= 1', name=op.f('ck_expenses_version_positive')),
    sa.ForeignKeyConstraint(['branch_id'], ['branches.id'], name=op.f('fk_expenses_branch_id_branches')),
    sa.ForeignKeyConstraint(['category_id'], ['expense_categories.id'], name=op.f('fk_expenses_category_id_expense_categories')),
    sa.ForeignKeyConstraint(['subcategory_id'], ['expense_subcategories.id'], name=op.f('fk_expenses_subcategory_id_expense_subcategories')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_expenses')),
    sa.UniqueConstraint('expense_no', name=op.f('uq_expenses_expense_no')),
    sa.UniqueConstraint('idempotency_key', name=op.f('uq_expenses_idempotency_key'))
    )
    with op.batch_alter_table('expenses', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_expenses_category_id'), ['category_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_expenses_expense_date'), ['expense_date'], unique=False)
        batch_op.create_index(batch_op.f('ix_expenses_status'), ['status'], unique=False)
        batch_op.create_index(batch_op.f('ix_expenses_subcategory_id'), ['subcategory_id'], unique=False)

    op.create_table('expense_payments',
    sa.Column('expense_id', sa.Integer(), nullable=False),
    sa.Column('version', sa.Integer(), nullable=False),
    sa.Column('mode', sa.String(length=30), nullable=False),
    sa.Column('amount', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.Column('reference', sa.String(length=60), server_default='', nullable=False),
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.CheckConstraint('amount > 0', name=op.f('ck_expense_payments_amount_positive')),
    sa.ForeignKeyConstraint(['expense_id'], ['expenses.id'], name=op.f('fk_expense_payments_expense_id_expenses')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_expense_payments')),
    sa.UniqueConstraint('expense_id', 'version', 'mode', name='uq_expense_payments_version_mode')
    )
    with op.batch_alter_table('expense_payments', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_expense_payments_expense_id'), ['expense_id'], unique=False)


def downgrade() -> None:
    bind = op.get_bind()
    checks = {
        "expense(s)": "SELECT count(*) FROM expenses",
        "expense categor(ies)": "SELECT count(*) FROM expense_categories",
        "expense subcategor(ies)": "SELECT count(*) FROM expense_subcategories",
    }
    found = [f"{n} {label}" for label, sql in checks.items() if (n := bind.execute(sa.text(sql)).scalar())]
    if found:
        raise RuntimeError(
            f"Downgrade refused: {', '.join(found)} exist. Removing them would lose the shop's expense records. "
            "Restore a backup taken before revision c4f8a2e6d9b1 instead.")
    with op.batch_alter_table('expense_payments', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_expense_payments_expense_id'))

    op.drop_table('expense_payments')
    with op.batch_alter_table('expenses', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_expenses_subcategory_id'))
        batch_op.drop_index(batch_op.f('ix_expenses_status'))
        batch_op.drop_index(batch_op.f('ix_expenses_expense_date'))
        batch_op.drop_index(batch_op.f('ix_expenses_category_id'))

    op.drop_table('expenses')
    with op.batch_alter_table('expense_subcategories', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_expense_subcategories_is_deleted'))
        batch_op.drop_index(batch_op.f('ix_expense_subcategories_category_id'))

    op.drop_table('expense_subcategories')
    with op.batch_alter_table('expense_categories', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_expense_categories_is_deleted'))

    op.drop_table('expense_categories')
    # The permissions came from the application catalogue; remove them with their grants
    # (ERP-DEV-052: a downgrade must not leave permission rows of a removed feature).
    codes = ", ".join(f"'{c}'" for c in _PERMS)
    ids = f"SELECT id FROM permissions WHERE code IN ({codes})"
    bind.execute(sa.text(f"DELETE FROM role_permissions WHERE permission_id IN ({ids})"))
    bind.execute(sa.text(f"DELETE FROM user_permissions WHERE permission_id IN ({ids})"))
    bind.execute(sa.text(f"DELETE FROM permissions WHERE code IN ({codes})"))
