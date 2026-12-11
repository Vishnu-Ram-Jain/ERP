"""Sales core (Sales Stage 3, owner approval 2026-12-11, decisions 1-10)

Additive only: seven new tables and one new column; no existing row is changed.

* sales                    one row per bill (Bill No S + FY + "-" + 5-digit counter, unique),
                           with party, seller, rate, tax and total snapshots, the bill's own
                           paid / credit used / due, due date, what was done with an exchange
                           excess (credit / cash and its mode), status, Idempotency-Key,
                           cancellation.
* sale_items               one row per piece sold, with its snapshot, pricing, cost and
                           markup, and delivery. Partial unique index: one ACTIVE line per piece.
* sale_events              one row per action on a bill (sale, collection, delivery, cancel).
* sale_payments            money by mode per event (payments; refunds at cancellation; an
                           exchange excess paid out in cash and paid back at cancellation).
* old_silver_items         exchange rows, status received / cancelled.
* customer_ledger_entries  the append-only customer balance (+ Cr shop owes / - Dr customer owes).
* print_settings           one JSON settings row per printable document type (sale_invoice).
* customers.gstin          optional, format-checked by the application.

No schema change is needed for the piece status ``sold`` (``products.status`` is a plain
string) or for dealer ledger entries of sales (``source_type = 'sale'``, money only). The five
new permissions are added by the seed (``python -m app.seed``), like every other permission.

DOWNGRADE LOSES DATA: it deletes every dealer ledger entry with source 'sale', returns every
'sold' piece to 'in_stock' (the bills that sold them are dropped), removes the five permission
codes and their grants, drops the seven tables and the GSTIN column. Every bill, payment,
customer balance movement, print setting and customer GSTIN recorded after the upgrade is
lost. Development / scratch databases only; export first anywhere else.

Revision ID: e3b9d5a7c2f4
Revises: d2f7b4a9c1e6
Create Date: 2026-12-11 20:08:50
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'e3b9d5a7c2f4'
down_revision: Union[str, None] = 'd2f7b4a9c1e6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table('print_settings',
    sa.Column('document_type', sa.String(length=40), nullable=False),
    sa.Column('settings', sa.JSON(), nullable=False),
    sa.Column('version', sa.Integer(), nullable=False),
    sa.Column('logo_path', sa.String(length=255), server_default='', nullable=False),
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=False),
    sa.Column('created_by', sa.Integer(), nullable=True),
    sa.Column('updated_by', sa.Integer(), nullable=True),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_print_settings')),
    sa.UniqueConstraint('document_type', name=op.f('uq_print_settings_document_type'))
    )
    op.create_table('sales',
    sa.Column('bill_no', sa.String(length=20), nullable=False),
    sa.Column('bill_date', sa.Date(), nullable=False),
    sa.Column('branch_id', sa.Integer(), nullable=False),
    sa.Column('party_type', sa.String(length=10), nullable=False),
    sa.Column('customer_id', sa.Integer(), nullable=True),
    sa.Column('dealer_id', sa.Integer(), nullable=True),
    sa.Column('party_code', sa.String(length=40), server_default='', nullable=False),
    sa.Column('party_name', sa.String(length=150), nullable=False),
    sa.Column('party_mobile', sa.String(length=20), server_default='', nullable=False),
    sa.Column('party_address', sa.Text(), server_default='', nullable=False),
    sa.Column('party_state', sa.String(length=120), server_default='', nullable=False),
    sa.Column('b2b', sa.Boolean(), nullable=False),
    sa.Column('buyer_gstin', sa.String(length=15), server_default='', nullable=False),
    sa.Column('supply', sa.String(length=10), nullable=False),
    sa.Column('seller', sa.JSON(), nullable=True),
    sa.Column('silver_rate', sa.Numeric(precision=12, scale=2), nullable=True),
    sa.Column('taxes', sa.JSON(), nullable=True),
    sa.Column('cgst_rate', sa.Numeric(precision=6, scale=3), nullable=False),
    sa.Column('sgst_rate', sa.Numeric(precision=6, scale=3), nullable=False),
    sa.Column('igst_rate', sa.Numeric(precision=6, scale=3), nullable=False),
    sa.Column('subtotal', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.Column('discount_mode', sa.String(length=10), nullable=False),
    sa.Column('discount_pct', sa.Numeric(precision=7, scale=3), nullable=True),
    sa.Column('final_amount', sa.Numeric(precision=14, scale=2), nullable=True),
    sa.Column('line_discount', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.Column('bill_discount', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.Column('taxable_value', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.Column('cgst', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.Column('sgst', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.Column('igst', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.Column('bill_total', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.Column('exchange_value', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.Column('net_payable', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.Column('exchange_excess', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.Column('purchase_value', sa.Numeric(precision=14, scale=2), nullable=True),
    sa.Column('markup', sa.Numeric(precision=14, scale=2), nullable=True),
    sa.Column('amount_paid', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.Column('credit_used', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.Column('amount_due', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.Column('payment_status', sa.String(length=12), nullable=False),
    sa.Column('delivery_status', sa.String(length=20), nullable=False),
    sa.Column('status', sa.String(length=12), nullable=False),
    sa.Column('remark', sa.Text(), server_default='', nullable=False),
    sa.Column('idempotency_key', sa.String(length=128), nullable=True),
    sa.Column('request_hash', sa.String(length=64), server_default='', nullable=False),
    sa.Column('cancel_reason', sa.Text(), server_default='', nullable=False),
    sa.Column('cancelled_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('cancelled_by', sa.Integer(), nullable=True),
    sa.Column('cancel_settlement', sa.String(length=10), server_default='', nullable=False),
    sa.Column('due_date', sa.Date(), nullable=True),
    sa.Column('excess_settlement', sa.String(length=10), server_default='', nullable=False),
    sa.Column('excess_payout_mode', sa.String(length=30), server_default='', nullable=False),
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=False),
    sa.Column('created_by', sa.Integer(), nullable=True),
    sa.Column('updated_by', sa.Integer(), nullable=True),
    sa.Column('is_deleted', sa.Boolean(), nullable=False),
    sa.Column('deleted_at', sa.DateTime(timezone=True), nullable=True),
    sa.CheckConstraint("(party_type = 'customer' AND customer_id IS NOT NULL AND dealer_id IS NULL) OR (party_type = 'dealer' AND dealer_id IS NOT NULL AND customer_id IS NULL)", name=op.f('ck_sales_party_matches_type')),
    sa.CheckConstraint("delivery_status IN ('delivered', 'partly_delivered', 'not_delivered')", name=op.f('ck_sales_delivery_status_valid')),
    sa.CheckConstraint("discount_mode IN ('none', 'line', 'percent', 'final')", name=op.f('ck_sales_discount_mode_valid')),
    sa.CheckConstraint("party_type IN ('customer', 'dealer')", name=op.f('ck_sales_party_type_valid')),
    sa.CheckConstraint("payment_status IN ('paid', 'partly_paid', 'unpaid')", name=op.f('ck_sales_payment_status_valid')),
    sa.CheckConstraint("status IN ('active', 'cancelled')", name=op.f('ck_sales_status_valid')),
    sa.CheckConstraint("supply IN ('intra', 'inter')", name=op.f('ck_sales_supply_valid')),
    sa.CheckConstraint("excess_settlement IN ('', 'credit', 'cash')", name=op.f('ck_sales_excess_settlement_valid')),
    sa.CheckConstraint('amount_paid >= 0 AND credit_used >= 0 AND amount_due >= 0 AND net_payable >= 0 AND exchange_excess >= 0', name=op.f('ck_sales_amounts_not_negative')),
    sa.ForeignKeyConstraint(['branch_id'], ['branches.id'], name=op.f('fk_sales_branch_id_branches')),
    sa.ForeignKeyConstraint(['customer_id'], ['customers.id'], name=op.f('fk_sales_customer_id_customers')),
    sa.ForeignKeyConstraint(['dealer_id'], ['dealers.id'], name=op.f('fk_sales_dealer_id_dealers')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_sales')),
    sa.UniqueConstraint('bill_no', name=op.f('uq_sales_bill_no')),
    sa.UniqueConstraint('idempotency_key', name=op.f('uq_sales_idempotency_key'))
    )
    with op.batch_alter_table('sales', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_sales_bill_date'), ['bill_date'], unique=False)
        batch_op.create_index(batch_op.f('ix_sales_customer_id'), ['customer_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_sales_dealer_id'), ['dealer_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_sales_delivery_status'), ['delivery_status'], unique=False)
        batch_op.create_index(batch_op.f('ix_sales_is_deleted'), ['is_deleted'], unique=False)
        batch_op.create_index(batch_op.f('ix_sales_party_type'), ['party_type'], unique=False)
        batch_op.create_index(batch_op.f('ix_sales_payment_status'), ['payment_status'], unique=False)
        batch_op.create_index(batch_op.f('ix_sales_status'), ['status'], unique=False)

    op.create_table('old_silver_items',
    sa.Column('sale_id', sa.Integer(), nullable=False),
    sa.Column('line_no', sa.Integer(), nullable=False),
    sa.Column('category_id', sa.Integer(), nullable=True),
    sa.Column('category_name', sa.String(length=120), server_default='', nullable=False),
    sa.Column('subcategory_id', sa.Integer(), nullable=True),
    sa.Column('subcategory_name', sa.String(length=120), server_default='', nullable=False),
    sa.Column('gross_wt', sa.Numeric(precision=12, scale=3), nullable=False),
    sa.Column('less_wt', sa.Numeric(precision=12, scale=3), nullable=False),
    sa.Column('net_wt', sa.Numeric(precision=12, scale=3), nullable=False),
    sa.Column('purity_pct', sa.Numeric(precision=6, scale=3), nullable=False),
    sa.Column('rate_per_g', sa.Numeric(precision=12, scale=2), nullable=False),
    sa.Column('pure_wt', sa.Numeric(precision=12, scale=3), nullable=False),
    sa.Column('value', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.Column('status', sa.String(length=12), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=False),
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.CheckConstraint("status IN ('received', 'cancelled')", name=op.f('ck_old_silver_items_status_valid')),
    sa.CheckConstraint('gross_wt > 0 AND less_wt >= 0 AND net_wt > 0 AND rate_per_g > 0 AND value >= 0', name=op.f('ck_old_silver_items_amounts_valid')),
    sa.CheckConstraint('purity_pct > 0 AND purity_pct <= 100', name=op.f('ck_old_silver_items_purity_range')),
    sa.ForeignKeyConstraint(['category_id'], ['product_categories.id'], name=op.f('fk_old_silver_items_category_id_product_categories')),
    sa.ForeignKeyConstraint(['sale_id'], ['sales.id'], name=op.f('fk_old_silver_items_sale_id_sales')),
    sa.ForeignKeyConstraint(['subcategory_id'], ['product_subcategories.id'], name=op.f('fk_old_silver_items_subcategory_id_product_subcategories')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_old_silver_items')),
    sa.UniqueConstraint('sale_id', 'line_no', name='uq_old_silver_items_sale_line')
    )
    with op.batch_alter_table('old_silver_items', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_old_silver_items_sale_id'), ['sale_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_old_silver_items_status'), ['status'], unique=False)

    op.create_table('sale_events',
    sa.Column('sale_id', sa.Integer(), nullable=False),
    sa.Column('event_no', sa.Integer(), nullable=False),
    sa.Column('kind', sa.String(length=12), nullable=False),
    sa.Column('event_date', sa.Date(), nullable=False),
    sa.Column('idempotency_key', sa.String(length=128), nullable=True),
    sa.Column('request_hash', sa.String(length=64), server_default='', nullable=False),
    sa.Column('reason', sa.Text(), server_default='', nullable=False),
    sa.Column('details', sa.JSON(), nullable=True),
    sa.Column('created_by', sa.Integer(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=False),
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.CheckConstraint("kind IN ('sale', 'collection', 'delivery', 'cancel', 'edit')", name=op.f('ck_sale_events_kind_valid')),
    sa.ForeignKeyConstraint(['sale_id'], ['sales.id'], name=op.f('fk_sale_events_sale_id_sales')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_sale_events')),
    sa.UniqueConstraint('idempotency_key', name=op.f('uq_sale_events_idempotency_key')),
    sa.UniqueConstraint('sale_id', 'event_no', name='uq_sale_events_sale_event_no')
    )
    with op.batch_alter_table('sale_events', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_sale_events_sale_id'), ['sale_id'], unique=False)

    op.create_table('customer_ledger_entries',
    sa.Column('customer_id', sa.Integer(), nullable=False),
    sa.Column('entry_date', sa.Date(), nullable=False),
    sa.Column('source_type', sa.String(length=20), nullable=False),
    sa.Column('source_id', sa.Integer(), nullable=False),
    sa.Column('source_ref', sa.String(length=40), server_default='', nullable=False),
    sa.Column('event_id', sa.Integer(), nullable=True),
    sa.Column('operation', sa.String(length=20), nullable=False),
    sa.Column('amount', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.Column('reverses_id', sa.Integer(), nullable=True),
    sa.Column('narration', sa.Text(), server_default='', nullable=False),
    sa.Column('created_by', sa.Integer(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=False),
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.ForeignKeyConstraint(['customer_id'], ['customers.id'], name=op.f('fk_customer_ledger_entries_customer_id_customers')),
    sa.ForeignKeyConstraint(['event_id'], ['sale_events.id'], name=op.f('fk_customer_ledger_entries_event_id_sale_events')),
    sa.ForeignKeyConstraint(['reverses_id'], ['customer_ledger_entries.id'], name=op.f('fk_customer_ledger_entries_reverses_id_customer_ledger_entries')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_customer_ledger_entries'))
    )
    with op.batch_alter_table('customer_ledger_entries', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_customer_ledger_entries_customer_id'), ['customer_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_customer_ledger_entries_reverses_id'), ['reverses_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_customer_ledger_entries_source_id'), ['source_id'], unique=False)

    op.create_table('sale_items',
    sa.Column('sale_id', sa.Integer(), nullable=False),
    sa.Column('line_no', sa.Integer(), nullable=False),
    sa.Column('product_id', sa.Integer(), nullable=False),
    sa.Column('is_active', sa.Boolean(), nullable=False),
    sa.Column('tag_number', sa.String(length=60), nullable=False),
    sa.Column('item_name', sa.String(length=200), server_default='', nullable=False),
    sa.Column('transaction_type', sa.String(length=10), nullable=True),
    sa.Column('category_id', sa.Integer(), nullable=True),
    sa.Column('category_name', sa.String(length=120), server_default='', nullable=False),
    sa.Column('subcategory_id', sa.Integer(), nullable=True),
    sa.Column('subcategory_name', sa.String(length=120), server_default='', nullable=False),
    sa.Column('hsn_code', sa.String(length=30), server_default='', nullable=False),
    sa.Column('purity_id', sa.Integer(), nullable=True),
    sa.Column('purity', sa.Numeric(precision=6, scale=3), nullable=True),
    sa.Column('pcs', sa.Integer(), nullable=False),
    sa.Column('gross_wt', sa.Numeric(precision=12, scale=3), nullable=False),
    sa.Column('net_wt', sa.Numeric(precision=12, scale=3), nullable=False),
    sa.Column('wastage', sa.Numeric(precision=12, scale=3), nullable=False),
    sa.Column('wastage_type', sa.String(length=10), server_default='%', nullable=False),
    sa.Column('wastage_wt', sa.Numeric(precision=12, scale=3), nullable=False),
    sa.Column('sale_mc', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.Column('mc_type', sa.String(length=10), server_default='/gm', nullable=False),
    sa.Column('pricing', sa.String(length=12), nullable=False),
    sa.Column('sale_price', sa.Numeric(precision=14, scale=2), nullable=True),
    sa.Column('line_rate', sa.Numeric(precision=12, scale=2), nullable=True),
    sa.Column('metal_value', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.Column('mc_value', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.Column('sale_value', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.Column('discount_type', sa.String(length=10), nullable=True),
    sa.Column('discount_input', sa.Numeric(precision=14, scale=2), nullable=True),
    sa.Column('discount_amount', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.Column('line_value', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.Column('purchase_value', sa.Numeric(precision=14, scale=2), nullable=True),
    sa.Column('markup', sa.Numeric(precision=14, scale=2), nullable=True),
    sa.Column('markup_pct', sa.Numeric(precision=9, scale=2), nullable=True),
    sa.Column('delivered', sa.Boolean(), nullable=False),
    sa.Column('delivered_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('delivered_by', sa.Integer(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=False),
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.CheckConstraint("pricing IN ('fixed', 'calculated')", name=op.f('ck_sale_items_pricing_valid')),
    sa.CheckConstraint('sale_value >= 0 AND discount_amount >= 0 AND line_value >= 0', name=op.f('ck_sale_items_amounts_not_negative')),
    sa.ForeignKeyConstraint(['product_id'], ['products.id'], name=op.f('fk_sale_items_product_id_products')),
    sa.ForeignKeyConstraint(['sale_id'], ['sales.id'], name=op.f('fk_sale_items_sale_id_sales')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_sale_items')),
    sa.UniqueConstraint('sale_id', 'line_no', name='uq_sale_items_sale_line')
    )
    with op.batch_alter_table('sale_items', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_sale_items_product_id'), ['product_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_sale_items_sale_id'), ['sale_id'], unique=False)
        batch_op.create_index('uq_sale_items_active_product', ['product_id'], unique=True, sqlite_where=sa.text('is_active = 1'), postgresql_where=sa.text('is_active'))

    op.create_table('sale_payments',
    sa.Column('sale_id', sa.Integer(), nullable=False),
    sa.Column('event_id', sa.Integer(), nullable=False),
    sa.Column('kind', sa.String(length=10), nullable=False),
    sa.Column('mode', sa.String(length=30), nullable=False),
    sa.Column('amount', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.Column('reference', sa.String(length=60), server_default='', nullable=False),
    sa.Column('ledger_entry_id', sa.Integer(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=False),
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.CheckConstraint("kind IN ('payment', 'refund', 'payout', 'paid_back')", name=op.f('ck_sale_payments_kind_valid')),
    sa.CheckConstraint('amount > 0', name=op.f('ck_sale_payments_amount_positive')),
    sa.ForeignKeyConstraint(['event_id'], ['sale_events.id'], name=op.f('fk_sale_payments_event_id_sale_events')),
    sa.ForeignKeyConstraint(['ledger_entry_id'], ['customer_ledger_entries.id'], name=op.f('fk_sale_payments_ledger_entry_id_customer_ledger_entries')),
    sa.ForeignKeyConstraint(['sale_id'], ['sales.id'], name=op.f('fk_sale_payments_sale_id_sales')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_sale_payments')),
    sa.UniqueConstraint('event_id', 'mode', name='uq_sale_payments_event_mode')
    )
    with op.batch_alter_table('sale_payments', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_sale_payments_event_id'), ['event_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_sale_payments_sale_id'), ['sale_id'], unique=False)

    with op.batch_alter_table('customers', schema=None) as batch_op:
        batch_op.add_column(sa.Column('gstin', sa.String(length=15), server_default='', nullable=False))



_NEW_PERMISSIONS = "('sale:read', 'sale:create', 'sale:collect', 'sale:cancel', 'print_settings:manage')"


def downgrade() -> None:
    # Data loss (see the docstring).
    op.execute("DELETE FROM dealer_ledger_entries WHERE source_type = 'sale'")
    op.execute("UPDATE products SET status = 'in_stock' WHERE status = 'sold'")
    for table in ("role_permissions", "user_permissions"):
        op.execute(f"DELETE FROM {table} WHERE permission_id IN "
                   f"(SELECT id FROM permissions WHERE code IN {_NEW_PERMISSIONS})")
    op.execute(f"DELETE FROM permissions WHERE code IN {_NEW_PERMISSIONS}")
    with op.batch_alter_table('customers', schema=None) as batch_op:
        batch_op.drop_column('gstin')

    with op.batch_alter_table('sale_payments', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_sale_payments_sale_id'))
        batch_op.drop_index(batch_op.f('ix_sale_payments_event_id'))

    op.drop_table('sale_payments')
    with op.batch_alter_table('sale_items', schema=None) as batch_op:
        batch_op.drop_index('uq_sale_items_active_product', sqlite_where=sa.text('is_active = 1'), postgresql_where=sa.text('is_active'))
        batch_op.drop_index(batch_op.f('ix_sale_items_sale_id'))
        batch_op.drop_index(batch_op.f('ix_sale_items_product_id'))

    op.drop_table('sale_items')
    with op.batch_alter_table('customer_ledger_entries', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_customer_ledger_entries_source_id'))
        batch_op.drop_index(batch_op.f('ix_customer_ledger_entries_reverses_id'))
        batch_op.drop_index(batch_op.f('ix_customer_ledger_entries_customer_id'))

    op.drop_table('customer_ledger_entries')
    with op.batch_alter_table('sale_events', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_sale_events_sale_id'))

    op.drop_table('sale_events')
    with op.batch_alter_table('old_silver_items', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_old_silver_items_status'))
        batch_op.drop_index(batch_op.f('ix_old_silver_items_sale_id'))

    op.drop_table('old_silver_items')
    with op.batch_alter_table('sales', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_sales_status'))
        batch_op.drop_index(batch_op.f('ix_sales_payment_status'))
        batch_op.drop_index(batch_op.f('ix_sales_party_type'))
        batch_op.drop_index(batch_op.f('ix_sales_is_deleted'))
        batch_op.drop_index(batch_op.f('ix_sales_delivery_status'))
        batch_op.drop_index(batch_op.f('ix_sales_dealer_id'))
        batch_op.drop_index(batch_op.f('ix_sales_customer_id'))
        batch_op.drop_index(batch_op.f('ix_sales_bill_date'))

    op.drop_table('sales')
    op.drop_table('print_settings')
