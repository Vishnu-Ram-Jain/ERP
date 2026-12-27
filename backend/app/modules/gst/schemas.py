"""Request and response bodies of Settings → GST."""
import datetime as dt
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator, model_validator

from app.common import gstin as gstin_rules
from app.modules.gst.reference import UNITS

Reason = Annotated[str, StringConstraints(strip_whitespace=True, min_length=5, max_length=500)]
RegType = Literal["unregistered", "regular", "composition"]


class _In(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")


# ------------------------------------------------------------------ registration
class RegistrationIn(_In):
    """The shop's details as on its registration certificate. The State comes from the GSTIN."""
    legal_name: str = Field(min_length=1, max_length=150)
    trade_name: str = Field(min_length=1, max_length=150)
    gstin: str
    address: str = Field(min_length=1, max_length=500)
    pincode: str = Field(pattern=r"^[1-9][0-9]{5}$")
    registration_type: Literal["regular", "composition"] = "regular"
    registered_on: dt.date
    filing_frequency: Literal["monthly", "quarterly"] = "monthly"
    status: Literal["active", "suspended", "cancelled"] = "active"
    valid_from: dt.date
    # Asked on every change; only the first entry may leave it out (checked by the service).
    reason: str = Field(default="", max_length=500)

    @field_validator("gstin")
    @classmethod
    def _gstin(cls, v: str) -> str:
        v = gstin_rules.normalise(v)
        if (why := gstin_rules.problem(v)) or not v:
            raise ValueError(why or "GSTIN is required")
        return v

    @model_validator(mode="after")
    def _dates(self):
        if self.valid_from < self.registered_on:
            raise ValueError("These details cannot apply before the registration date on the certificate")
        return self


class RegistrationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    legal_name: str
    trade_name: str
    gstin: str
    address: str
    pincode: str
    state_code: str
    state: str = ""
    registration_type: str
    registered_on: dt.date
    filing_frequency: str
    status: str
    valid_from: dt.date
    valid_to: dt.date | None
    change_reason: str
    changed_by: str = ""
    updated_at: dt.datetime


# ------------------------------------------------------------------ rates
def _unit(v: str) -> str:
    if v not in UNITS:
        raise ValueError(f"Unit must be one of {', '.join(u for u in UNITS if u)}, or empty")
    return v


class RateIn(_In):
    """A new code, or a new rate of a code from a date (the row in force until then is ended the day before)."""
    code: str = Field(pattern=r"^([0-9]{4}|[0-9]{6}|[0-9]{8})$")
    variant: str = Field(default="", max_length=30)
    kind: Literal["HSN", "SAC"]
    description: str = Field(min_length=1, max_length=200)
    unit_code: str = ""
    treatment: Literal["taxable", "nil", "exempt", "non_gst"] = "taxable"
    rate: Decimal = Field(ge=0, le=100, max_digits=6, decimal_places=3)
    valid_from: dt.date
    statutory_from: dt.date | None = None
    reference: str = Field(default="", max_length=200)
    reason: Reason

    _unit_ok = field_validator("unit_code")(_unit)

    @model_validator(mode="after")
    def _agree(self):
        if self.treatment != "taxable" and self.rate != 0:
            raise ValueError("Only a taxable code has a rate; enter 0")
        if (self.kind == "SAC") != self.code.startswith("99"):
            raise ValueError("Service (SAC) codes start with 99; goods (HSN) codes do not")
        return self


class RateEdit(_In):
    """What may change on a saved row. Code, rate, treatment and start date never do."""
    description: str = Field(min_length=1, max_length=200)
    unit_code: str = ""
    statutory_from: dt.date | None = None
    reference: str = Field(default="", max_length=200)
    valid_to: dt.date | None = None
    reason: Reason

    _unit_ok = field_validator("unit_code")(_unit)


class RateChangeIn(_In):
    """One new GST rate from a date for all silver goods, or for repairs."""
    group: Literal["goods", "repair"]
    rate: Decimal = Field(ge=0, le=100, max_digits=6, decimal_places=3)      # the total GST %
    valid_from: dt.date
    reference: str = Field(default="", max_length=200)
    reason: Reason


class RateOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    code: str
    variant: str
    kind: str
    description: str
    unit_code: str
    treatment: str
    rate: Decimal
    valid_from: dt.date
    valid_to: dt.date | None
    statutory_from: dt.date | None
    reference: str


class ComparisonRow(BaseModel):
    """One use of the Tax Master against the statutory reference, on one date."""
    code: str
    description: str
    use: str
    reference_rate: Decimal | None
    tax_master_rate: Decimal | None
    result: Literal["same", "different", "no_reference", "no_tax_row"]


# ------------------------------------------------------------------ missing details
class MissingRow(BaseModel):
    id: int
    name: str
    missing: list[str]


class MissingList(BaseModel):
    total: int
    items: list[MissingRow]


class MissingOut(BaseModel):
    dealers: MissingList
    purchases: MissingList
    imports: MissingList


# ------------------------------------------------------------------ import records
class ImportOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    source_system: str
    entity_type: str
    entity_id: int
    source_ref: str
    source_doc_no: str
    source_doc_date: dt.date | None
    batch: str
    gst_status: str
    note: str


class ImportStatusIn(_In):
    gst_status: Literal["review", "reported_elsewhere", "reportable"]
    reason: Reason


# ------------------------------------------------------------------ options and documents (GST Phase 1B)
class OptionIn(_In):
    option_key: Literal["register", "metal_two_supply", "reverse_charge", "cash_limit", "rcm_rent", "rcm_transport", "rcm_advocate",
                        "rcm_security", "match_tolerance", "reversal_interest", "late_interest", "late_fee_day", "late_fee_nil_day",
                        "late_fee_cap", "turnover_band", "late_fee_cap_nil", "late_fee_cap_small", "late_fee_cap_medium"]
    value: str = Field(min_length=1, max_length=40)
    valid_from: dt.date | None = None          # only for an amount or rate of the law that changes on a later day
    reason: Reason


class OptionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    option_key: str
    value: str
    valid_from: dt.date
    valid_to: dt.date | None
    reason: str
    updated_at: dt.datetime


class SilverCode(BaseModel):
    code: str
    description: str


class RegisterState(BaseModel):
    """What the screens need to know. ``active``: the register has started, and its rules for dates and corrections apply.
    ``register_on``: a bill saved now gets its tax documents."""
    starts_on: dt.date | None
    active: bool
    register_on: bool
    metal_two_supply: bool
    reverse_charge: bool
    cash_limit: Decimal | None
    today: dt.date
    shop_state: str
    silver_codes: list[SilverCode] = []        # for silver given to or received from a dealer, from GST codes and rates
    silver_code: str = ""                      # the one filled in first


class BuyerState(BaseModel):
    state_code: str
    address_missing: bool


class AddressIn(_In):
    address: str = Field(min_length=3, max_length=500)
    state_code: str
    reason: Reason
