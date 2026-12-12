"""What the sale invoice may show, and the settings schema (owner decisions 2026-12-11).

The column catalogue is FIXED here. Settings may show, hide, re-order and re-label these
columns only; any other key is refused. Internal cost fields (Purchase Value, Purchase Rate,
Purchase Piece Price, Purchase MC, markup, dealer costs) are deliberately NOT in the
catalogue, for anyone, Admin included, and the invoice model sent to the browser has no
such field at all (sales/invoice.py).

Mandatory columns and the "always printed" parts of the invoice (title, Bill No and date,
seller and buyer details, supply type, Taxable Value, GST, Bill Total, exchange deduction,
Net Payable, paid and due, CANCELLED mark) cannot be switched off. The final statutory list
must be confirmed with the shop's accountant before production use (decision 9).
"""
from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.common import gstin as gstin_rules


@dataclass(frozen=True)
class Column:
    key: str
    heading: str
    visible: bool       # shown by default
    mandatory: bool     # cannot be hidden


COLUMNS: tuple[Column, ...] = (
    Column("serial", "S.No", True, False),
    Column("tag", "Tag", True, False),
    Column("category", "Category", False, False),
    Column("description", "Description", True, True),
    Column("hsn", "HSN", True, True),
    Column("purity", "Purity", True, False),
    Column("gross_wt", "Gross Wt (g)", False, False),
    Column("net_wt", "Net Wt (g)", True, True),
    Column("rate", "Rate (₹/g)", False, False),
    Column("wastage", "Wastage", False, False),
    Column("sale_mc", "MC", True, False),
    Column("sale_value", "Value (₹)", False, False),
    Column("discount", "Discount", True, False),
    Column("amount", "Amount (₹)", True, True),
)
BY_KEY = {c.key: c for c in COLUMNS}
MANDATORY = frozenset(c.key for c in COLUMNS if c.mandatory)

# Optional sections, with their defaults.
SECTIONS: dict[str, bool] = {
    "customer_contact": True,
    "payment_breakdown": True,
    "payment_references": False,
    "delivery_info": False,
    "exchange_breakdown": True,
    "terms": True,
    "footer": True,
    "signature": True,
}

HEADING_MAX = 40


class ColumnSetting(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    key: str
    heading: str = Field(min_length=1, max_length=HEADING_MAX)
    visible: bool = True


class GeneralSettings(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    company_name: str = Field(default="", max_length=150)
    address: str = Field(default="", max_length=500)
    gstin: str = ""
    invoice_title: str = Field(default="Tax Invoice", min_length=1, max_length=60)
    paper_size: Literal["A4", "A5"] = "A4"
    header_text: str = Field(default="", max_length=500)
    footer_message: str = Field(default="", max_length=500)
    terms: str = Field(default="", max_length=2000)
    signature_label: str = Field(default="Authorised Signatory", max_length=60)
    show_logo: bool = True

    @field_validator("gstin")
    @classmethod
    def _gstin(cls, v: str) -> str:
        return gstin_rules.check(v)


class InvoiceSettings(BaseModel):
    """The whole sale-invoice configuration (stored as JSON in print_settings.settings)."""
    model_config = ConfigDict(extra="forbid")
    general: GeneralSettings = Field(default_factory=GeneralSettings)
    columns: list[ColumnSetting] = Field(default_factory=list)
    sections: dict[str, bool] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _check(self):
        seen: set[str] = set()
        for c in self.columns:
            if c.key not in BY_KEY:
                raise ValueError(f"'{c.key}' is not a column the invoice can show")
            if c.key in seen:
                raise ValueError(f"Column '{c.key}' is listed twice")
            if c.key in MANDATORY and not c.visible:
                raise ValueError(f"'{BY_KEY[c.key].heading}' is mandatory on the invoice and cannot be hidden")
            seen.add(c.key)
        # Columns not listed keep their default place at the end (a catalogue that grows
        # later never breaks saved settings).
        for col in COLUMNS:
            if col.key not in seen:
                self.columns.append(ColumnSetting(key=col.key, heading=col.heading,
                                                  visible=col.visible or col.mandatory))
        for k in self.sections:
            if k not in SECTIONS:
                raise ValueError(f"'{k}' is not an invoice section")
        self.sections = {k: self.sections.get(k, v) for k, v in SECTIONS.items()}
        return self


def defaults() -> InvoiceSettings:
    return InvoiceSettings()


def catalogue() -> list[dict]:
    """The column catalogue for the configuration screen."""
    return [{"key": c.key, "heading": c.heading, "visible": c.visible, "mandatory": c.mandatory}
            for c in COLUMNS]
