"""Customer master.

Holds the manually-entered customer fields. Aggregates shown in the Zinger list
(No of Sales, Sales/Txn/Credit/Debit Value, Last Purchase/Visit dates) come from
future modules (Sales, Advances, Visits) and are returned as 0/None for now.
"""
import datetime as dt
from decimal import Decimal

from sqlalchemy import Boolean, Date, ForeignKey, Index, Integer, Numeric, String, Text, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.common.models import AuditMixin, PKMixin, SoftDeleteMixin, TimestampMixin
from app.core.database import Base
from app.modules.lookups.models import LookupItem


class Customer(PKMixin, TimestampMixin, AuditMixin, SoftDeleteMixin, Base):
    __tablename__ = "customers"
    __table_args__ = (
        # Phase 3, item 7: one customer per mobile number among customers that are not
        # deleted (active and inactive alike), compared in the normalised form.
        Index(
            "ux_customers_mobile_normalized_active", "mobile_normalized", unique=True,
            sqlite_where=text("is_deleted = 0"), postgresql_where=text("is_deleted = false"),
        ),
    )

    code: Mapped[str] = mapped_column(String(40), unique=True, nullable=False, index=True)
    cust_seq: Mapped[int | None] = mapped_column(Integer, nullable=True)

    # Core
    name: Mapped[str] = mapped_column(String(150), nullable=False, index=True)
    mobile: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    # The mobile without formatting, country prefix or trunk zero (customers/mobile.py);
    # set on every save. Unique among customers that are not deleted (index above).
    mobile_normalized: Mapped[str | None] = mapped_column(String(20), nullable=True)
    email: Mapped[str] = mapped_column(String(150), default="")
    customer_type_id: Mapped[int | None] = mapped_column(
        ForeignKey("lookup_items.id"), nullable=True
    )
    is_chit_customer: Mapped[bool] = mapped_column(Boolean, default=False, index=True)

    # Address
    address: Mapped[str] = mapped_column(Text, default="")
    pincode: Mapped[str] = mapped_column(String(10), default="")
    # Sales Stage 3 (owner 2026-12-11): optional; format-checked (app/common/gstin.py).
    gstin: Mapped[str] = mapped_column(String(15), default="", server_default="")
    # GST Phase 1A. Empty = not recorded; "unregistered" is a confirmed answer.
    state_code: Mapped[str | None] = mapped_column(String(2), nullable=True)
    gst_reg_type: Mapped[str | None] = mapped_column(String(20), nullable=True)
    city: Mapped[str] = mapped_column(String(120), default="")
    state: Mapped[str] = mapped_column(String(120), default="")
    district: Mapped[str] = mapped_column(String(120), default="")
    home_country: Mapped[str] = mapped_column(String(60), default="LOCAL")

    # Identity / personal
    id_proof: Mapped[str] = mapped_column(String(120), default="")
    dob: Mapped[dt.date | None] = mapped_column(Date, nullable=True)
    anniversary_date: Mapped[dt.date | None] = mapped_column(Date, nullable=True)
    religion_id: Mapped[int | None] = mapped_column(
        ForeignKey("lookup_items.id"), nullable=True
    )

    # CRM
    crm_status_id: Mapped[int | None] = mapped_column(
        ForeignKey("lookup_items.id"), nullable=True
    )
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False, index=True)
    enquiry_source_id: Mapped[int | None] = mapped_column(
        ForeignKey("lookup_items.id"), nullable=True
    )
    enroll_date: Mapped[dt.date | None] = mapped_column(Date, nullable=True, index=True)

    # Referral
    referred_by_id: Mapped[int | None] = mapped_column(
        ForeignKey("lookup_items.id"), nullable=True
    )
    referrer_name: Mapped[str] = mapped_column(String(150), default="")
    referrer_mobile: Mapped[str] = mapped_column(String(20), default="")
    referral_count: Mapped[int] = mapped_column(Integer, default=0)
    referral_points: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal("0"))
    referral_value: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=Decimal("0"))

    # Relationships for label display
    customer_type: Mapped[LookupItem | None] = relationship(
        foreign_keys=[customer_type_id], lazy="joined"
    )
    religion: Mapped[LookupItem | None] = relationship(
        foreign_keys=[religion_id], lazy="joined"
    )
    crm_status: Mapped[LookupItem | None] = relationship(
        foreign_keys=[crm_status_id], lazy="joined"
    )
    enquiry_source: Mapped[LookupItem | None] = relationship(
        foreign_keys=[enquiry_source_id], lazy="joined"
    )
    referred_by: Mapped[LookupItem | None] = relationship(
        foreign_keys=[referred_by_id], lazy="joined"
    )
