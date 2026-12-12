"""Generic master/reference data ("lookups").

One table holds every simple dropdown list, keyed by ``category``. This backs the
"+"-add dropdowns in the UI (Department, Designation, Work Shift, Blood Group,
Bank today; Customer Type, Enquiry Source, etc. later) without a table per list.
"""
from sqlalchemy import Boolean, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.common.models import PKMixin, SoftDeleteMixin, TimestampMixin
from app.core.database import Base


class LookupCategory:
    DEPARTMENT = "department"
    DESIGNATION = "designation"
    WORK_SHIFT = "work_shift"
    BLOOD_GROUP = "blood_group"
    BANK = "bank"
    # Customer module
    CUSTOMER_TYPE = "customer_type"
    CRM_STATUS = "crm_status"
    ENQUIRY_SOURCE = "enquiry_source"
    RELIGION = "religion"
    REFERRED_BY = "referred_by"
    # Dealer module
    DEALER_TYPE = "dealer_type"
    METAL_TYPE = "metal_type"
    PROOF_TYPE = "proof_type"
    BILL_ADJUST_TYPE = "bill_adjust_type"
    # Inventory module
    FLOOR = "floor"
    SECTION = "section"
    WEIGHT_RANGE = "weight_range"
    INWARD_TYPE = "inward_type"
    ORDER_TYPE = "order_type"

    ALL = {
        DEPARTMENT, DESIGNATION, WORK_SHIFT, BLOOD_GROUP, BANK,
        CUSTOMER_TYPE, CRM_STATUS, ENQUIRY_SOURCE, RELIGION, REFERRED_BY,
        DEALER_TYPE, METAL_TYPE, PROOF_TYPE, BILL_ADJUST_TYPE,
        FLOOR, SECTION, WEIGHT_RANGE, INWARD_TYPE, ORDER_TYPE,
    }


class LookupItem(PKMixin, TimestampMixin, SoftDeleteMixin, Base):
    __tablename__ = "lookup_items"
    __table_args__ = (
        UniqueConstraint("category", "label", name="uq_lookup_category_label"),
    )

    category: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    label: Mapped[str] = mapped_column(String(120), nullable=False)
    value: Mapped[str] = mapped_column(String(120), default="")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    sort_order: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
