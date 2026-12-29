"""Alembic migration environment (async)."""
import asyncio
from logging.config import fileConfig

from alembic import context
from sqlalchemy import pool
from sqlalchemy.ext.asyncio import async_engine_from_config

from app.core.config import settings
from app.core.database import Base

# Import every module's models so they register on Base.metadata.
import app.rbac.models  # noqa: F401,E402
import app.audit.models  # noqa: F401,E402
import app.modules.branches.models  # noqa: F401,E402
import app.modules.instance.models  # noqa: F401,E402
import app.modules.metal_rates.models  # noqa: F401,E402
import app.modules.lookups.models  # noqa: F401,E402
import app.modules.geo.models  # noqa: F401,E402
import app.modules.employees.models  # noqa: F401,E402
import app.modules.customers.models  # noqa: F401,E402
import app.modules.product_types.models  # noqa: F401,E402
import app.modules.dealers.models  # noqa: F401,E402
import app.modules.metal_standards.models  # noqa: F401,E402
import app.modules.product_categories.models  # noqa: F401,E402
import app.modules.product_subcategories.models  # noqa: F401,E402
import app.modules.product_specifications.models  # noqa: F401,E402
import app.modules.product_labels.models  # noqa: F401,E402
import app.modules.product_sections.models  # noqa: F401,E402
import app.modules.taxes.models  # noqa: F401,E402
import app.modules.hsn_codes.models  # noqa: F401,E402
import app.modules.inventory.models  # noqa: F401,E402
import app.modules.purchases.models  # noqa: F401,E402
import app.modules.dealers.ledger  # noqa: F401,E402
import app.modules.dealer_transactions.models  # noqa: F401,E402
import app.modules.customers.ledger  # noqa: F401,E402
import app.modules.orders.models  # noqa: F401,E402
import app.modules.sales.models  # noqa: F401,E402
import app.modules.print_settings.models  # noqa: F401,E402
import app.modules.purchase_returns.models  # noqa: F401,E402
import app.modules.old_silver.models  # noqa: F401,E402
import app.modules.metal_stock.models  # noqa: F401,E402
import app.modules.expenses.models  # noqa: F401,E402
import app.modules.tag_print.models  # noqa: F401,E402
import app.modules.tag_print.physical_models  # noqa: F401,E402
import app.modules.tag_print.outcome_models  # noqa: F401,E402
import app.modules.coupons.models  # noqa: F401,E402
import app.modules.whatsapp.models  # noqa: F401,E402
import app.modules.schemes.models  # noqa: F401,E402
import app.modules.gst.models  # noqa: F401,E402
import app.modules.gst.document_models  # noqa: F401,E402
import app.modules.gst.dealer_models  # noqa: F401,E402
import app.modules.gst.return_models  # noqa: F401,E402
import app.modules.itc.models  # noqa: F401,E402
import app.modules.gst.portal_models  # noqa: F401,E402
import app.modules.transfers.models  # noqa: F401,E402
import app.modules.cash_book.models  # noqa: F401,E402
import app.auth.models  # noqa: F401,E402

config = context.config
config.set_main_option("sqlalchemy.url", settings.database_url)

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def run_migrations_offline() -> None:
    context.configure(
        url=settings.database_url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        render_as_batch=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection) -> None:
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        render_as_batch=True,
        compare_type=True,
    )
    with context.begin_transaction():
        context.run_migrations()


async def run_migrations_online() -> None:
    connectable = async_engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    async with connectable.connect() as connection:
        await connection.run_sync(do_run_migrations)
    await connectable.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    asyncio.run(run_migrations_online())
