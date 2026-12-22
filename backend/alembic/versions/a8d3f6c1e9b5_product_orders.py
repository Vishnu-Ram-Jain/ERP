"""product_orders: customer orders, advances, order tagging and delivery (owner-approved 2026-12-21)

Additive only. New tables: product_orders, _items, _events, _payments, _acquisitions,
_acquisition_payments, _pieces (reservations; one active reservation per piece). New columns:
``products.order_item_id`` (the order item a piece was acquired for), ``sales.order_id`` (one bill
per order), ``sales.order_advance`` (0 on every existing bill) and ``sale_items.order_price``. No
existing row changes value.

DOWNGRADE IS REFUSED once any product order exists: removing it would lose customers' advances and
the acquisition cost and origin of their pieces. Restore a backup taken before the upgrade instead.
With no order the downgrade restores the previous schema and removes the four permissions with
their grants.

Revision ID: a8d3f6c1e9b5
Revises: f3c6a9d2e7b4
Create Date: 2026-12-21 20:27:08.242118
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'a8d3f6c1e9b5'
down_revision: Union[str, None] = 'f3c6a9d2e7b4'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_PERMS = ("order:read", "order:create", "order:update", "order:cancel")


def upgrade() -> None:
    op.create_table('product_orders',
    sa.Column('order_no', sa.String(length=20), nullable=False),
    sa.Column('order_date', sa.Date(), nullable=False),
    sa.Column('delivery_date', sa.Date(), nullable=False),
    sa.Column('branch_id', sa.Integer(), nullable=False),
    sa.Column('status', sa.String(length=12), nullable=False),
    sa.Column('customer_id', sa.Integer(), nullable=False),
    sa.Column('customer_name', sa.String(length=200), nullable=False),
    sa.Column('customer_mobile', sa.String(length=20), server_default='', nullable=False),
    sa.Column('customer_address', sa.Text(), server_default='', nullable=False),
    sa.Column('employee_id', sa.Integer(), nullable=True),
    sa.Column('employee_name', sa.String(length=120), server_default='', nullable=False),
    sa.Column('maker_dealer_id', sa.Integer(), nullable=True),
    sa.Column('maker_name', sa.String(length=200), server_default='', nullable=False),
    sa.Column('progress_note', sa.Text(), server_default='', nullable=False),
    sa.Column('remark', sa.Text(), server_default='', nullable=False),
    sa.Column('photo_path', sa.String(length=255), server_default='', nullable=False),
    sa.Column('estimate_total', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.Column('advance_received', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.Column('advance_refunded', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.Column('advance_credited', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.Column('advance_applied', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.Column('delivered_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('cancelled_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('cancelled_by', sa.Integer(), nullable=True),
    sa.Column('cancel_reason', sa.Text(), server_default='', nullable=False),
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    sa.Column('created_by', sa.Integer(), nullable=True),
    sa.Column('updated_by', sa.Integer(), nullable=True),
    sa.CheckConstraint("status IN ('ordered', 'in_progress', 'ready', 'delivered', 'cancelled')", name=op.f('ck_product_orders_status_valid')),
    sa.CheckConstraint('advance_received >= 0 AND advance_refunded >= 0 AND advance_credited >= 0 AND advance_applied >= 0 AND advance_refunded + advance_credited + advance_applied <= advance_received', name=op.f('ck_product_orders_advance_reconciles')),
    sa.ForeignKeyConstraint(['branch_id'], ['branches.id'], name=op.f('fk_product_orders_branch_id_branches')),
    sa.ForeignKeyConstraint(['customer_id'], ['customers.id'], name=op.f('fk_product_orders_customer_id_customers')),
    sa.ForeignKeyConstraint(['employee_id'], ['employees.id'], name=op.f('fk_product_orders_employee_id_employees')),
    sa.ForeignKeyConstraint(['maker_dealer_id'], ['dealers.id'], name=op.f('fk_product_orders_maker_dealer_id_dealers')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_product_orders')),
    sa.UniqueConstraint('order_no', name=op.f('uq_product_orders_order_no'))
    )
    with op.batch_alter_table('product_orders', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_product_orders_customer_id'), ['customer_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_product_orders_delivery_date'), ['delivery_date'], unique=False)
        batch_op.create_index(batch_op.f('ix_product_orders_order_date'), ['order_date'], unique=False)
        batch_op.create_index(batch_op.f('ix_product_orders_status'), ['status'], unique=False)

    op.create_table('product_order_events',
    sa.Column('order_id', sa.Integer(), nullable=False),
    sa.Column('event_no', sa.Integer(), nullable=False),
    sa.Column('kind', sa.String(length=24), nullable=False),
    sa.Column('event_date', sa.Date(), nullable=False),
    sa.Column('idempotency_key', sa.String(length=128), nullable=True),
    sa.Column('request_hash', sa.String(length=64), server_default='', nullable=False),
    sa.Column('reason', sa.Text(), server_default='', nullable=False),
    sa.Column('details', sa.JSON(), nullable=True),
    sa.Column('response', sa.JSON(), nullable=True),
    sa.Column('created_by', sa.Integer(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.ForeignKeyConstraint(['order_id'], ['product_orders.id'], name=op.f('fk_product_order_events_order_id_product_orders')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_product_order_events')),
    sa.UniqueConstraint('idempotency_key', name=op.f('uq_product_order_events_idempotency_key')),
    sa.UniqueConstraint('order_id', 'event_no', name='uq_product_order_events_order_event_no')
    )
    with op.batch_alter_table('product_order_events', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_product_order_events_order_id'), ['order_id'], unique=False)

    op.create_table('product_order_items',
    sa.Column('order_id', sa.Integer(), nullable=False),
    sa.Column('line_no', sa.Integer(), nullable=False),
    sa.Column('is_active', sa.Boolean(), nullable=False),
    sa.Column('description', sa.String(length=200), server_default='', nullable=False),
    sa.Column('transaction_type', sa.String(length=10), nullable=False),
    sa.Column('category_id', sa.Integer(), nullable=False),
    sa.Column('subcategory_id', sa.Integer(), nullable=False),
    sa.Column('category_name', sa.String(length=120), server_default='', nullable=False),
    sa.Column('subcategory_name', sa.String(length=120), server_default='', nullable=False),
    sa.Column('purity_id', sa.Integer(), nullable=True),
    sa.Column('size', sa.String(length=60), server_default='', nullable=False),
    sa.Column('qty', sa.Integer(), nullable=False),
    sa.Column('approx_wt', sa.Numeric(precision=12, scale=3), nullable=True),
    sa.Column('estimate', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.Column('instructions', sa.Text(), server_default='', nullable=False),
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.CheckConstraint("transaction_type IN ('gm', 'piece')", name=op.f('ck_product_order_items_transaction_type_valid')),
    sa.CheckConstraint('estimate > 0', name=op.f('ck_product_order_items_estimate_positive')),
    sa.CheckConstraint('qty >= 1', name=op.f('ck_product_order_items_qty_positive')),
    sa.ForeignKeyConstraint(['category_id'], ['product_categories.id'], name=op.f('fk_product_order_items_category_id_product_categories')),
    sa.ForeignKeyConstraint(['order_id'], ['product_orders.id'], name=op.f('fk_product_order_items_order_id_product_orders')),
    sa.ForeignKeyConstraint(['purity_id'], ['purities.id'], name=op.f('fk_product_order_items_purity_id_purities')),
    sa.ForeignKeyConstraint(['subcategory_id'], ['product_subcategories.id'], name=op.f('fk_product_order_items_subcategory_id_product_subcategories')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_product_order_items')),
    sa.UniqueConstraint('order_id', 'line_no', name='uq_product_order_items_order_line')
    )
    with op.batch_alter_table('product_order_items', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_product_order_items_order_id'), ['order_id'], unique=False)

    op.create_table('product_order_acquisitions',
    sa.Column('order_id', sa.Integer(), nullable=False),
    sa.Column('order_item_id', sa.Integer(), nullable=False),
    sa.Column('event_id', sa.Integer(), nullable=False),
    sa.Column('acquired_on', sa.Date(), nullable=False),
    sa.Column('paid_to', sa.String(length=200), nullable=False),
    sa.Column('dealer_id', sa.Integer(), nullable=True),
    sa.Column('pieces', sa.Integer(), nullable=False),
    sa.Column('total_cost', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.Column('status', sa.String(length=12), nullable=False),
    sa.Column('cancelled_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('cancelled_by', sa.Integer(), nullable=True),
    sa.Column('cancel_reason', sa.Text(), server_default='', nullable=False),
    sa.Column('created_by', sa.Integer(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.CheckConstraint("status IN ('active', 'cancelled')", name=op.f('ck_product_order_acquisitions_status_valid')),
    sa.CheckConstraint('pieces >= 1 AND total_cost > 0', name=op.f('ck_product_order_acquisitions_amounts_valid')),
    sa.ForeignKeyConstraint(['dealer_id'], ['dealers.id'], name=op.f('fk_product_order_acquisitions_dealer_id_dealers')),
    sa.ForeignKeyConstraint(['event_id'], ['product_order_events.id'], name=op.f('fk_product_order_acquisitions_event_id_product_order_events')),
    sa.ForeignKeyConstraint(['order_id'], ['product_orders.id'], name=op.f('fk_product_order_acquisitions_order_id_product_orders')),
    sa.ForeignKeyConstraint(['order_item_id'], ['product_order_items.id'], name=op.f('fk_product_order_acquisitions_order_item_id_product_order_items')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_product_order_acquisitions')),
    sa.UniqueConstraint('event_id', name=op.f('uq_product_order_acquisitions_event_id'))
    )
    with op.batch_alter_table('product_order_acquisitions', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_product_order_acquisitions_acquired_on'), ['acquired_on'], unique=False)
        batch_op.create_index(batch_op.f('ix_product_order_acquisitions_order_id'), ['order_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_product_order_acquisitions_order_item_id'), ['order_item_id'], unique=False)

    op.create_table('product_order_payments',
    sa.Column('order_id', sa.Integer(), nullable=False),
    sa.Column('event_id', sa.Integer(), nullable=False),
    sa.Column('kind', sa.String(length=10), nullable=False),
    sa.Column('mode', sa.String(length=30), nullable=False),
    sa.Column('amount', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.Column('reference', sa.String(length=60), server_default='', nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.CheckConstraint("kind IN ('advance', 'refund')", name=op.f('ck_product_order_payments_kind_valid')),
    sa.CheckConstraint('amount > 0', name=op.f('ck_product_order_payments_amount_positive')),
    sa.ForeignKeyConstraint(['event_id'], ['product_order_events.id'], name=op.f('fk_product_order_payments_event_id_product_order_events')),
    sa.ForeignKeyConstraint(['order_id'], ['product_orders.id'], name=op.f('fk_product_order_payments_order_id_product_orders')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_product_order_payments')),
    sa.UniqueConstraint('event_id', 'kind', 'mode', name='uq_product_order_payments_event_mode')
    )
    with op.batch_alter_table('product_order_payments', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_product_order_payments_event_id'), ['event_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_product_order_payments_order_id'), ['order_id'], unique=False)

    op.create_table('product_order_pieces',
    sa.Column('order_id', sa.Integer(), nullable=False),
    sa.Column('order_item_id', sa.Integer(), nullable=False),
    sa.Column('product_id', sa.Integer(), nullable=False),
    sa.Column('source', sa.String(length=10), nullable=False),
    sa.Column('acquisition_id', sa.Integer(), nullable=True),
    sa.Column('status', sa.String(length=10), nullable=False),
    sa.Column('reserved_by', sa.Integer(), nullable=True),
    sa.Column('reserved_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    sa.Column('ended_by', sa.Integer(), nullable=True),
    sa.Column('ended_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('end_reason', sa.Text(), server_default='', nullable=False),
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.CheckConstraint("source IN ('order', 'purchase', 'stock')", name=op.f('ck_product_order_pieces_source_valid')),
    sa.CheckConstraint("status IN ('reserved', 'consumed', 'released')", name=op.f('ck_product_order_pieces_status_valid')),
    sa.ForeignKeyConstraint(['order_id'], ['product_orders.id'], name=op.f('fk_product_order_pieces_order_id_product_orders')),
    sa.ForeignKeyConstraint(['order_item_id'], ['product_order_items.id'], name=op.f('fk_product_order_pieces_order_item_id_product_order_items')),
    sa.ForeignKeyConstraint(['acquisition_id'], ['product_order_acquisitions.id'], name=op.f('fk_product_order_pieces_acquisition_id_product_order_acquisitions')),
    sa.ForeignKeyConstraint(['product_id'], ['products.id'], name=op.f('fk_product_order_pieces_product_id_products')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_product_order_pieces'))
    )
    with op.batch_alter_table('product_order_pieces', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_product_order_pieces_acquisition_id'), ['acquisition_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_product_order_pieces_order_id'), ['order_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_product_order_pieces_order_item_id'), ['order_item_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_product_order_pieces_product_id'), ['product_id'], unique=False)
        batch_op.create_index('uq_product_order_pieces_reserved', ['product_id'], unique=True, sqlite_where=sa.text("status = 'reserved'"), postgresql_where=sa.text("status = 'reserved'"))

    op.create_table('product_order_acquisition_payments',
    sa.Column('acquisition_id', sa.Integer(), nullable=False),
    sa.Column('mode', sa.String(length=30), nullable=False),
    sa.Column('amount', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.Column('reference', sa.String(length=60), server_default='', nullable=False),
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.CheckConstraint('amount > 0', name=op.f('ck_product_order_acquisition_payments_amount_positive')),
    sa.ForeignKeyConstraint(['acquisition_id'], ['product_order_acquisitions.id'], name=op.f('fk_product_order_acquisition_payments_acquisition_id_product_order_acquisitions')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_product_order_acquisition_payments')),
    sa.UniqueConstraint('acquisition_id', 'mode', name='uq_product_order_acquisition_payments_mode')
    )
    with op.batch_alter_table('product_order_acquisition_payments', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_product_order_acquisition_payments_acquisition_id'), ['acquisition_id'], unique=False)

    with op.batch_alter_table('products', schema=None) as batch_op:
        batch_op.add_column(sa.Column('order_item_id', sa.Integer(), nullable=True))
        batch_op.create_index(batch_op.f('ix_products_order_item_id'), ['order_item_id'], unique=False)
        batch_op.create_foreign_key(batch_op.f('fk_products_order_item_id_product_order_items'), 'product_order_items', ['order_item_id'], ['id'])

    with op.batch_alter_table('sale_items', schema=None) as batch_op:
        batch_op.add_column(sa.Column('order_price', sa.Numeric(precision=14, scale=2), nullable=True))

    with op.batch_alter_table('sales', schema=None) as batch_op:
        batch_op.add_column(sa.Column('order_id', sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column('order_advance', sa.Numeric(precision=14, scale=2), server_default='0', nullable=False))
        batch_op.create_unique_constraint(batch_op.f('uq_sales_order_id'), ['order_id'])
        batch_op.create_foreign_key(batch_op.f('fk_sales_order_id_product_orders'), 'product_orders', ['order_id'], ['id'])



def downgrade() -> None:
    bind = op.get_bind()
    if n := bind.execute(sa.text("SELECT count(*) FROM product_orders")).scalar():
        raise RuntimeError(
            f"Downgrade refused: {n} product order(s) exist. Removing them would lose customers' advances and the "
            "acquisition records of their pieces. Restore a backup taken before revision a8d3f6c1e9b5 instead.")
    with op.batch_alter_table('sales', schema=None) as batch_op:
        batch_op.drop_constraint(batch_op.f('fk_sales_order_id_product_orders'), type_='foreignkey')
        batch_op.drop_constraint(batch_op.f('uq_sales_order_id'), type_='unique')
        batch_op.drop_column('order_advance')
        batch_op.drop_column('order_id')

    with op.batch_alter_table('sale_items', schema=None) as batch_op:
        batch_op.drop_column('order_price')

    with op.batch_alter_table('products', schema=None) as batch_op:
        batch_op.drop_constraint(batch_op.f('fk_products_order_item_id_product_order_items'), type_='foreignkey')
        batch_op.drop_index(batch_op.f('ix_products_order_item_id'))
        batch_op.drop_column('order_item_id')

    with op.batch_alter_table('product_order_acquisition_payments', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_product_order_acquisition_payments_acquisition_id'))

    op.drop_table('product_order_acquisition_payments')
    with op.batch_alter_table('product_order_pieces', schema=None) as batch_op:
        batch_op.drop_index('uq_product_order_pieces_reserved', sqlite_where=sa.text("status = 'reserved'"), postgresql_where=sa.text("status = 'reserved'"))
        batch_op.drop_index(batch_op.f('ix_product_order_pieces_product_id'))
        batch_op.drop_index(batch_op.f('ix_product_order_pieces_order_item_id'))
        batch_op.drop_index(batch_op.f('ix_product_order_pieces_order_id'))
        batch_op.drop_index(batch_op.f('ix_product_order_pieces_acquisition_id'))

    op.drop_table('product_order_pieces')
    with op.batch_alter_table('product_order_payments', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_product_order_payments_order_id'))
        batch_op.drop_index(batch_op.f('ix_product_order_payments_event_id'))

    op.drop_table('product_order_payments')
    with op.batch_alter_table('product_order_acquisitions', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_product_order_acquisitions_order_item_id'))
        batch_op.drop_index(batch_op.f('ix_product_order_acquisitions_order_id'))
        batch_op.drop_index(batch_op.f('ix_product_order_acquisitions_acquired_on'))

    op.drop_table('product_order_acquisitions')
    with op.batch_alter_table('product_order_items', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_product_order_items_order_id'))

    op.drop_table('product_order_items')
    with op.batch_alter_table('product_order_events', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_product_order_events_order_id'))

    op.drop_table('product_order_events')
    with op.batch_alter_table('product_orders', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_product_orders_status'))
        batch_op.drop_index(batch_op.f('ix_product_orders_order_date'))
        batch_op.drop_index(batch_op.f('ix_product_orders_delivery_date'))
        batch_op.drop_index(batch_op.f('ix_product_orders_customer_id'))

    op.drop_table('product_orders')
    codes = ", ".join(f"'{c}'" for c in _PERMS)
    ids = f"SELECT id FROM permissions WHERE code IN ({codes})"
    bind.execute(sa.text(f"DELETE FROM role_permissions WHERE permission_id IN ({ids})"))
    bind.execute(sa.text(f"DELETE FROM user_permissions WHERE permission_id IN ({ids})"))
    bind.execute(sa.text(f"DELETE FROM permissions WHERE code IN ({codes})"))
