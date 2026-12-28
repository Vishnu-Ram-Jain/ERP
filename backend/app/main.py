"""Silvix ERP — FastAPI application entrypoint."""
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.auth.router import router as auth_router
from app.core import screens, start_check
from app.core.config import settings
from app.core.database import AsyncSessionLocal
from sqlalchemy.exc import DBAPIError, IntegrityError

from app.core.exceptions import (
    AppError,
    app_error_handler,
    database_error_handler,
    integrity_error_handler,
)
from app.core.uploads import UploadSizeLimitMiddleware
from app.modules.branches.router import router as branches_router
from app.modules.customers.router import router as customers_router
from app.modules.dealers.router import router as dealers_router
from app.modules.dealer_transactions.router import router as dealer_transactions_router
from app.modules.employees.router import router as employees_router
from app.modules.hsn_codes.router import router as hsn_codes_router
from app.modules.instance import identity
from app.modules.inventory.router import router as inventory_router
from app.modules.geo.router import router as geo_router
from app.modules.lookups.router import router as lookups_router
from app.modules.metal_rates.router import router as metal_rates_router
from app.modules.metal_standards.router import router as metal_standards_router
from app.modules.product_categories.router import router as product_categories_router
from app.modules.product_labels.router import router as product_labels_router
from app.modules.product_specifications.router import (
    router as product_specifications_router,
)
from app.modules.product_sections.router import router as product_sections_router
from app.modules.product_subcategories.router import (
    router as product_subcategories_router,
)
from app.modules.product_types.router import router as product_types_router
from app.modules.purchases.router import router as purchases_router
from app.modules.purchase_returns.router import router as purchase_returns_router
from app.modules.old_silver.router import metal_router as shop_metal_router
from app.modules.old_silver.router import router as old_silver_router
from app.modules.orders.router import router as orders_router
from app.modules.expenses.router import router as expenses_router
from app.modules.reports.router import router as reports_router
from app.modules.print_settings.router import branding_router
from app.modules.print_settings.router import router as print_settings_router
from app.modules.tag_print.router import router as tag_print_router
from app.modules.sales.router import router as sales_router
from app.modules.coupons.router import router as coupons_router
from app.modules.whatsapp import worker as whatsapp_worker
from app.modules.whatsapp.router import router as whatsapp_router
from app.modules.schemes.router import router as schemes_router
from app.modules.gst.return_router import router as gst_return_router
from app.modules.itc.router import router as itc_router
from app.modules.itc.unpaid_router import router as unpaid_router
from app.modules.gst.router import router as gst_router
from app.modules.dashboard.router import router as dashboard_router
from app.modules.cash_book.router import book_router as cash_book_router
from app.modules.cash_book.router import transfer_router as cash_transfers_router
from app.modules.transfers.router import router as stock_transfers_router
from app.modules.analytics.router import router as analytics_router
from app.modules.taxes.router import router as taxes_router
from app.rbac.router import router as rbac_router


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """The WhatsApp send worker runs inside the API process (WHATSAPP_WORKER_ENABLED, default on). It does
    nothing while sending is switched off; queued attempts survive a restart. Before that, the database must belong to
    this instance."""
    await identity.at_start()
    async with AsyncSessionLocal() as session:
        await start_check.check(session)
    if settings.whatsapp_worker_enabled:
        whatsapp_worker.start()
    yield
    await whatsapp_worker.stop()


# The help pages of the API are for development only.
_help = {"docs_url": None, "redoc_url": None, "openapi_url": None} if settings.is_production else {}
app = FastAPI(title=f"{settings.app_name} ERP API", version="0.1.0", lifespan=lifespan, **_help)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[] if settings.is_production else settings.cors_origins,       # there the pages and the API have one address
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Reject oversized uploads before the body is parsed (parsing precedes auth).
app.add_middleware(UploadSizeLimitMiddleware)

app.add_exception_handler(AppError, app_error_handler)
app.add_exception_handler(IntegrityError, integrity_error_handler)
# Lock timeouts -> 503 "database_busy" (nothing saved, retry); other DB errors re-raised.
app.add_exception_handler(DBAPIError, database_error_handler)

# Uploaded files are NOT served statically: they live in private storage and are
# returned only by authenticated, permission-checked endpoints (app/core/uploads.py).


@app.get(f"{settings.api_prefix}/health", tags=["health"])
async def health():
    return {"status": "ok", "app": settings.app_name}


app.include_router(auth_router, prefix=settings.api_prefix)
app.include_router(rbac_router, prefix=settings.api_prefix)
app.include_router(branches_router, prefix=settings.api_prefix)
app.include_router(lookups_router, prefix=settings.api_prefix)
app.include_router(geo_router, prefix=settings.api_prefix)
app.include_router(employees_router, prefix=settings.api_prefix)
app.include_router(customers_router, prefix=settings.api_prefix)
app.include_router(dealers_router, prefix=settings.api_prefix)
app.include_router(metal_rates_router, prefix=settings.api_prefix)
app.include_router(product_types_router, prefix=settings.api_prefix)
app.include_router(metal_standards_router, prefix=settings.api_prefix)
app.include_router(product_categories_router, prefix=settings.api_prefix)
app.include_router(product_subcategories_router, prefix=settings.api_prefix)
app.include_router(product_specifications_router, prefix=settings.api_prefix)
app.include_router(product_labels_router, prefix=settings.api_prefix)
app.include_router(product_sections_router, prefix=settings.api_prefix)
app.include_router(taxes_router, prefix=settings.api_prefix)
app.include_router(hsn_codes_router, prefix=settings.api_prefix)
app.include_router(inventory_router, prefix=settings.api_prefix)
app.include_router(purchases_router, prefix=settings.api_prefix)
app.include_router(purchase_returns_router, prefix=settings.api_prefix)
app.include_router(old_silver_router, prefix=settings.api_prefix)
app.include_router(expenses_router, prefix=settings.api_prefix)
app.include_router(reports_router, prefix=settings.api_prefix)
app.include_router(shop_metal_router, prefix=settings.api_prefix)
app.include_router(dealer_transactions_router, prefix=settings.api_prefix)
app.include_router(sales_router, prefix=settings.api_prefix)
app.include_router(orders_router, prefix=settings.api_prefix)
app.include_router(print_settings_router, prefix=settings.api_prefix)
app.include_router(branding_router, prefix=settings.api_prefix)
app.include_router(tag_print_router, prefix=settings.api_prefix)
app.include_router(coupons_router, prefix=settings.api_prefix)
app.include_router(whatsapp_router, prefix=settings.api_prefix)
app.include_router(schemes_router, prefix=settings.api_prefix)
app.include_router(gst_router, prefix=settings.api_prefix)
app.include_router(gst_return_router, prefix=settings.api_prefix)
app.include_router(itc_router, prefix=settings.api_prefix)
app.include_router(unpaid_router, prefix=settings.api_prefix)
app.include_router(stock_transfers_router, prefix=settings.api_prefix)
app.include_router(cash_transfers_router, prefix=settings.api_prefix)
app.include_router(cash_book_router, prefix=settings.api_prefix)
app.include_router(dashboard_router, prefix=settings.api_prefix)
app.include_router(analytics_router, prefix=settings.api_prefix)
screens.mount(app, settings.screens_dir)          # last: it answers whatever is left
