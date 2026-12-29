import datetime as dt
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field


class LookupRef(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    label: str


class DealerBase(BaseModel):
    # Trim input so a value of only spaces never satisfies a mandatory field.
    model_config = ConfigDict(str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=150)
    short_code: str = Field(min_length=4, max_length=40, description="More than 3 characters")
    # Mandatory per dealers.md §3: Type, Metal/Product Type, Enrolment Date.
    type_id: int
    metal_type_id: int
    country_code: str = "+91"
    contact_number: str = Field(min_length=1, max_length=20)
    email: str = ""
    landline: str = ""
    enroll_date: dt.date

    credit_value: Decimal = Decimal("0")
    debit_value: Decimal = Decimal("0")
    credit_metal: Decimal = Decimal("0")
    debit_metal: Decimal = Decimal("0")
    min_credit_value: Decimal = Decimal("0")
    max_credit_value: Decimal = Decimal("0")
    min_debit_value: Decimal = Decimal("0")
    max_debit_value: Decimal = Decimal("0")
    dealer_tax: Decimal = Decimal("0")
    smith_tax: Decimal = Decimal("0")

    address1: str = ""
    address2: str = ""
    landmark: str = ""
    pincode: str = ""
    country: str = "India"
    state: str = ""
    district: str = ""
    taluk: str = ""
    latitude: str = ""
    longitude: str = ""
    digi_pincode: str = ""
    description: str = ""

    proof_type_id: int | None = None
    id_proof_number: str = ""
    gstin_number: str = Field(default="", max_length=20)
    # GST Phase 1A: State code and registration type; a request without them keeps what is stored.
    state_code: str | None = None
    gst_reg_type: str | None = None
    bill_adjust_type_id: int | None = None
    is_active: bool = True


class DealerCreate(DealerBase):
    pass


class DealerUpdate(DealerBase):
    pass


class DealerListRow(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    unique_id: str
    name: str
    short_code: str
    type: LookupRef | None = None
    metal_type: LookupRef | None = None
    contact_number: str
    enroll_date: dt.date | None
    address1: str
    proof_type: LookupRef | None = None
    id_proof_number: str
    credit_value: Decimal
    debit_value: Decimal
    min_debit_value: Decimal
    max_debit_value: Decimal
    min_credit_value: Decimal
    max_credit_value: Decimal
    landline: str
    credit_metal: Decimal
    debit_metal: Decimal
    state: str
    district: str
    taluk: str
    dealer_tax: Decimal
    smith_tax: Decimal
    bill_adjust_type: LookupRef | None = None
    is_active: bool
    # Current Balance (ERP-DEV-011): opening position (the Credit/Debit fields above, shown
    # as "Opening Balance") + every dealer ledger entry. Signed: + Credit (the shop owes the
    # dealer), - Debit (the dealer owes the shop). Value (INR) and metal (g) are separate.
    balance_value: Decimal = Decimal("0")
    balance_metal: Decimal = Decimal("0")
    # The GST details still to be recorded (GST Phase 1A); empty = complete.
    gst_missing: list[str] = []


class DealerDetail(DealerListRow):
    country_code: str
    email: str
    address2: str
    landmark: str
    pincode: str
    country: str
    latitude: str
    longitude: str
    digi_pincode: str
    description: str
    gstin_number: str
    state_code: str | None = None
    gst_reg_type: str | None = None


class DealerPageTotals(BaseModel):
    count: int
    credit_value: Decimal
    debit_value: Decimal
    credit_metal: Decimal
    debit_metal: Decimal


class DealerTotals(BaseModel):
    """Totals over EVERY dealer matching the filters (not only the page)."""
    count: int
    credit_value: Decimal
    debit_value: Decimal
    credit_metal: Decimal
    debit_metal: Decimal
    # Signed Current Balance (+ Credit / - Debit): opening + ledger.
    balance_value: Decimal
    balance_metal: Decimal


class PagedDealers(BaseModel):
    items: list[DealerListRow]
    total: int
    page: int
    page_size: int
    page_totals: DealerPageTotals
    totals: DealerTotals | None = None


class SetActiveIn(BaseModel):
    is_active: bool
