"""The "GST bill" block of Expenses, order tagging and Non-Tag Entry. Kept apart from its rules (``bills``) so that the
schemas of those screens can use it."""
import datetime as dt
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.common import gstin as gstins
from app.common.gst_states import STATES
from app.common.money import Money
from app.modules.itc.amounts import Tax, TaxOut
from app.modules.itc.models import YES

_ZERO = Decimal("0")


class GstBillIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    supplier_name: str = Field(min_length=2, max_length=200)
    supplier_gstin: str = Field(default="", max_length=20)
    state_code: str = Field(default="", max_length=2)
    invoice_no: str = Field(default="", max_length=60)
    invoice_date: dt.date | None = None
    hsn_code: str = Field(default="", max_length=8, pattern="^([0-9]{4,8})?$")
    taxable: Money = Field(gt=0, le=Decimal("999999999999"))
    rate: Decimal = Field(default=_ZERO, ge=0, le=100, max_digits=6, decimal_places=3)
    cgst: Money = Field(default=_ZERO, ge=0)
    sgst: Money = Field(default=_ZERO, ge=0)
    igst: Money = Field(default=_ZERO, ge=0)
    round_off: Money = Field(default=_ZERO, ge=-1, le=1)
    claim: Literal["yes", "no", "part"] = YES
    claim_cgst: Money = Field(default=_ZERO, ge=0)
    claim_sgst: Money = Field(default=_ZERO, ge=0)
    claim_igst: Money = Field(default=_ZERO, ge=0)
    reason: str = Field(default="", max_length=300)
    reverse_charge_case: str = Field(default="", max_length=20)
    received_on: dt.date | None = None
    paid_on: dt.date | None = None             # Non-Tag Entry only: that screen records no payment

    @field_validator("supplier_gstin")
    @classmethod
    def _gstin(cls, v: str) -> str:
        if p := gstins.problem(v):
            raise ValueError(p)
        return gstins.normalise(v)

    @model_validator(mode="after")
    def _state(self):
        if self.supplier_gstin:
            self.state_code = self.supplier_gstin[:2]
        if self.state_code and self.state_code not in STATES:
            raise ValueError("Choose the supplier's State")
        return self

    @property
    def tax(self) -> Tax:
        return Tax(self.cgst, self.sgst, self.igst)


class GstBillOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    version: int
    supplier_name: str
    supplier_gstin: str
    state_code: str
    invoice_no: str
    invoice_date: dt.date
    hsn_code: str
    taxable: Decimal
    rate: Decimal
    cgst: Decimal
    sgst: Decimal
    igst: Decimal
    round_off: Decimal
    total: Decimal
    claim: str
    claim_cgst: Decimal
    claim_sgst: Decimal
    claim_igst: Decimal
    reason: str
    reverse_charge_case: str
    received_on: dt.date | None
    time_of_supply: dt.date | None
    time_rule: str
    paid_on: dt.date | None
    # Read only: what became of its GST, and whether the GST fields are still open.
    itc_document_id: int | None = None
    states: dict[str, TaxOut] = {}
    locked: str = ""
    self_invoice_no: str = ""
    self_invoice_id: int | None = None
