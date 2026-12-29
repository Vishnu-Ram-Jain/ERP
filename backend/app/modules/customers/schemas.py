import datetime as dt
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field


class LookupRef(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    label: str


class CustomerBase(BaseModel):
    # Trim input so a value of only spaces never satisfies a mandatory field.
    model_config = ConfigDict(str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=150)
    mobile: str = Field(min_length=1, max_length=20)
    email: str = ""
    customer_type_id: int | None = None
    is_chit_customer: bool = False

    address: str = ""          # optional (Phase 3, item 6)
    # Optional since 2026-12-22 (owner: the quick "New Customer" from Sales may leave it out);
    # absent = "" like the other optional text fields. The full Customer form still asks for it.
    pincode: str = Field(default="", max_length=10)
    gstin: str = ""            # optional (Sales Stage 3); checked in full when new or changed (party_gst)
    # GST Phase 1A: State code and registration type; a request without them keeps what is stored.
    state_code: str | None = None
    gst_reg_type: str | None = None
    city: str = ""
    state: str = ""
    district: str = ""
    home_country: str = "LOCAL"

    id_proof: str = ""
    dob: dt.date | None = None
    anniversary_date: dt.date | None = None
    religion_id: int | None = None

    crm_status_id: int | None = None
    is_active: bool = True
    enquiry_source_id: int | None = None
    enroll_date: dt.date | None = None

    referred_by_id: int | None = None
    referrer_name: str = ""
    referrer_mobile: str = ""
    referral_count: int = Field(default=0, ge=0)
    referral_points: Decimal = Field(default=Decimal("0"), ge=0)
    referral_value: Decimal = Field(default=Decimal("0"), ge=0)


class CustomerCreate(CustomerBase):
    pass


class CustomerUpdate(CustomerBase):
    pass


# Financials: calculated live from the bills and the customer ledger (customers/financials.py,
# owner 2026-12-12). Last Visit stays empty until a Visits module exists.
class CustomerAggregates(BaseModel):
    no_of_sales: int = 0
    sales_value: Decimal = Decimal("0")
    last_purchase_date: dt.date | None = None
    last_visit_date: dt.date | None = None
    txn_value: Decimal = Decimal("0")
    credit_value: Decimal = Decimal("0")
    debit_value: Decimal = Decimal("0")


class CustomerListRow(CustomerAggregates):
    model_config = ConfigDict(from_attributes=True)

    id: int
    code: str
    name: str
    mobile: str
    email: str
    customer_type: LookupRef | None = None
    is_chit_customer: bool
    address: str
    pincode: str
    gstin: str = ""
    home_country: str
    id_proof: str
    dob: dt.date | None
    anniversary_date: dt.date | None
    crm_status: LookupRef | None = None
    is_active: bool
    enquiry_source: LookupRef | None = None
    referred_by: LookupRef | None = None
    referrer_name: str
    referrer_mobile: str
    referral_count: int
    referral_points: Decimal
    referral_value: Decimal
    religion: LookupRef | None = None
    enroll_date: dt.date | None
    created_by_name: str = ""


class CustomerDetail(CustomerListRow):
    city: str
    state: str
    state_code: str | None = None
    gst_reg_type: str | None = None
    district: str
    id_proof: str


class ReferralDetail(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    referred_by: LookupRef | None = None
    referrer_name: str
    referrer_mobile: str
    referral_count: int
    referral_points: Decimal
    referral_value: Decimal


class PagedCustomers(BaseModel):
    items: list[CustomerListRow]
    total: int
    page: int
    page_size: int


class SetActiveIn(BaseModel):
    is_active: bool


class MobileCheckCustomer(BaseModel):
    id: int
    code: str
    name: str
    is_active: bool


class MobileCheck(BaseModel):
    """Whether a mobile number is free (Phase 3, item 7). ``customer`` names the holder
    only for a user allowed to read customers."""
    normalized: str | None
    available: bool
    customer: MobileCheckCustomer | None = None
