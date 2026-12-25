"""Dealer master (suppliers the shop buys from)."""
import datetime as dt
from decimal import Decimal

from sqlalchemy import Boolean, Date, ForeignKey, Integer, Numeric, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.common.models import AuditMixin, PKMixin, SoftDeleteMixin, TimestampMixin
from app.core.database import Base
from app.modules.lookups.models import LookupItem
from app.modules.product_types.models import ProductType

_MONEY = Numeric(14, 2)
_METAL = Numeric(12, 3)


# A confirmed answer: a dealer without a GST registration.
UNREGISTERED = "unregistered"


class Dealer(PKMixin, TimestampMixin, AuditMixin, SoftDeleteMixin, Base):
    __tablename__ = "dealers"

    unique_id: Mapped[str] = mapped_column(
        String(40), unique=True, nullable=False, index=True
    )
    dealer_seq: Mapped[int | None] = mapped_column(Integer, nullable=True)

    # Core
    name: Mapped[str] = mapped_column(String(150), nullable=False, index=True)
    short_code: Mapped[str] = mapped_column(
        String(40), unique=True, nullable=False, index=True
    )
    type_id: Mapped[int | None] = mapped_column(
        ForeignKey("lookup_items.id"), nullable=True
    )
    metal_type_id: Mapped[int | None] = mapped_column(
        ForeignKey("product_types.id"), nullable=True
    )
    country_code: Mapped[str] = mapped_column(String(6), default="+91")
    contact_number: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    email: Mapped[str] = mapped_column(String(150), default="")
    landline: Mapped[str] = mapped_column(String(30), default="")
    enroll_date: Mapped[dt.date | None] = mapped_column(Date, nullable=True, index=True)

    # Opening balances (money + metal grams). One side of each pair is 0.
    credit_value: Mapped[Decimal] = mapped_column(_MONEY, default=Decimal("0"))
    debit_value: Mapped[Decimal] = mapped_column(_MONEY, default=Decimal("0"))
    credit_metal: Mapped[Decimal] = mapped_column(_METAL, default=Decimal("0"))
    debit_metal: Mapped[Decimal] = mapped_column(_METAL, default=Decimal("0"))
    # Limits
    min_credit_value: Mapped[Decimal] = mapped_column(_MONEY, default=Decimal("0"))
    max_credit_value: Mapped[Decimal] = mapped_column(_MONEY, default=Decimal("0"))
    min_debit_value: Mapped[Decimal] = mapped_column(_MONEY, default=Decimal("0"))
    max_debit_value: Mapped[Decimal] = mapped_column(_MONEY, default=Decimal("0"))
    # Taxes (percent)
    dealer_tax: Mapped[Decimal] = mapped_column(Numeric(6, 2), default=Decimal("0"))
    smith_tax: Mapped[Decimal] = mapped_column(Numeric(6, 2), default=Decimal("0"))

    # Address
    address1: Mapped[str] = mapped_column(Text, default="")
    address2: Mapped[str] = mapped_column(Text, default="")
    landmark: Mapped[str] = mapped_column(String(200), default="")
    pincode: Mapped[str] = mapped_column(String(10), default="")
    country: Mapped[str] = mapped_column(String(80), default="India")
    state: Mapped[str] = mapped_column(String(120), default="")
    district: Mapped[str] = mapped_column(String(120), default="")
    taluk: Mapped[str] = mapped_column(String(120), default="")
    latitude: Mapped[str] = mapped_column(String(30), default="")
    longitude: Mapped[str] = mapped_column(String(30), default="")
    digi_pincode: Mapped[str] = mapped_column(String(30), default="")
    description: Mapped[str] = mapped_column(Text, default="")

    # Identity / tax
    proof_type_id: Mapped[int | None] = mapped_column(
        ForeignKey("lookup_items.id"), nullable=True
    )
    id_proof_number: Mapped[str] = mapped_column(String(60), default="")
    gstin_number: Mapped[str] = mapped_column(String(20), default="")
    # GST Phase 1A. Empty = not recorded; "unregistered" is a confirmed answer.
    state_code: Mapped[str | None] = mapped_column(String(2), nullable=True)
    gst_reg_type: Mapped[str | None] = mapped_column(String(20), nullable=True)
    bill_adjust_type_id: Mapped[int | None] = mapped_column(
        ForeignKey("lookup_items.id"), nullable=True
    )

    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False, index=True)

    # Relationships (label display)
    type: Mapped[LookupItem | None] = relationship(foreign_keys=[type_id], lazy="joined")
    metal_type: Mapped[ProductType | None] = relationship(
        foreign_keys=[metal_type_id], lazy="joined"
    )
    proof_type: Mapped[LookupItem | None] = relationship(
        foreign_keys=[proof_type_id], lazy="joined"
    )
    bill_adjust_type: Mapped[LookupItem | None] = relationship(
        foreign_keys=[bill_adjust_type_id], lazy="joined"
    )

    @property
    def gst_missing(self) -> list[str]:
        """The GST details still to be recorded (GST Phase 1A); empty = complete. Never blocks anything."""
        out = []
        if not self.gst_reg_type:
            out.append("GST registration type")
        if not self.state_code:
            out.append("State")
        if self.gst_reg_type != UNREGISTERED and not (self.gstin_number or "").strip():
            out.append("GSTIN")
        return out
