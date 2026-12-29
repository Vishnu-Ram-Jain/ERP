"""Print settings (Sales Stage 3, owner decisions 2026-12-11).

One row per printable document type (``sale_invoice``, ``purchase_return``) for the shop (``scope`` 0); a branch may have
its own (``scope`` = the branch). ``settings`` holds the
whole configuration as JSON, checked by ``catalog.InvoiceSettings`` on every save, so no
table per column preference is needed and a new document type needs no schema change.
``version`` goes up with each save; every save is audited (before and after).
"""
from sqlalchemy import CheckConstraint, ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.types import JSON

from app.common.models import AuditMixin, PKMixin, TimestampMixin
from app.core.database import Base

SALE_INVOICE = "sale_invoice"
PURCHASE_RETURN = "purchase_return"
# Not a printed document: Settings → Sales Configuration (owner 2026-12-24), stored the same way (no schema change).
SALES_CONFIG = "sales_config"


class PrintSetting(PKMixin, TimestampMixin, AuditMixin, Base):
    __tablename__ = "print_settings"
    __table_args__ = (
        UniqueConstraint("document_type", "scope", name="uq_print_settings_document_type_scope"),
        CheckConstraint("(branch_id IS NULL AND scope = 0) OR (branch_id IS NOT NULL AND scope = branch_id)", name="scope_valid"),
    )

    document_type: Mapped[str] = mapped_column(String(40), nullable=False)
    branch_id: Mapped[int | None] = mapped_column(ForeignKey("branches.id"), nullable=True)
    scope: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    settings: Mapped[dict] = mapped_column(JSON, nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    # Storage key of the uploaded logo (app/core/uploads.py); "" = none.
    logo_path: Mapped[str] = mapped_column(String(255), default="", server_default="")
