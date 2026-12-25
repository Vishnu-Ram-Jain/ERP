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

Purchase Return Note (owner 2026-12-16): its own catalogue (``RETURN_COLUMNS``,
``RETURN_SECTIONS``) and settings model (``ReturnNoteSettings``), validated by the same rules.
The note is an operational document between the shop and its dealer, not a tax document; it
may show the returned goods' Purchase Value (what the dealer is debited).
"""
from dataclasses import dataclass
import re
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
    # Invoice formats (owner 2026-12-24): the piece count, hidden by default (saved settings keep their columns).
    Column("pcs", "Qty", False, False),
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
    # Owner 2026-12-24: the day's silver rate on customer prints, for the invoice (every format) and, separately, the
    # Savings Scheme receipt, passbook and disbursement. Print only: saved rates and staff screens are unaffected.
    "silver_rate": True,
    "scheme_silver_rate": True,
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
    # Owner 2026-12-24: every document prints on A4 (Tag Printing apart). An older saved "A5" is read as A4.
    paper_size: Literal["A4"] = "A4"

    @field_validator("paper_size", mode="before")
    @classmethod
    def _a4(cls, v):
        return "A4" if v in ("A4", "A5", None, "") else v
    header_text: str = Field(default="", max_length=500)
    footer_message: str = Field(default="", max_length=500)
    terms: str = Field(default="", max_length=2000)
    signature_label: str = Field(default="Authorised Signatory", max_length=60)
    show_logo: bool = True

    @field_validator("gstin")
    @classmethod
    def _gstin(cls, v: str) -> str:
        return gstin_rules.check(v)


# ------------------------------------------------------------------ invoice formats (owner 2026-12-24)
# Two presentations of the same saved invoice: the physical print (on the shop's pre-printed A4 letterhead, or plain
# paper) and the branded digital copy (PDF, WhatsApp). Presentation only: no figure is computed from these settings.

# The wording printed on the back of the shop's letterhead (owner 2026-12-24). Offered on the configuration screen
# when the Terms are empty; it is saved only when someone with print_settings:manage saves it (audited).
STANDARD_TERMS = """1. Product Authenticity
• All silver jewellery sold is of genuine silver, with purity details mentioned on the invoice.
• Any claims regarding authenticity must be supported by a certification or independent testing within 7 days of purchase.
2. Pricing and Payment
• Prices are exclusive of taxes (as applicable and mentioned on the invoice).
3. Returns and Exchanges
• Returns or exchanges of purchased jewellery are not accepted.
4. Warranty
• The jewellery is not covered for any manufacturing defects once taken out of the shop.
5. Care Instructions
• Avoid exposure to harsh chemicals, perfumes and water to maintain the shine and quality of the silver jewellery.
• Store in a cool, dry place, ideally in the provided pouch or box.
6. Liability
• The company shall not be held liable for any indirect or consequential loss resulting from the use or misuse of the jewellery.
7. Contact Information
• For any inquiries or complaints please contact us at sreemayurijewellery@gmail.com"""

_PHONE = re.compile(r"^[0-9+()\- ]{0,20}$")
_EMAIL = re.compile(r"^$|^[^@\s]+@[^@\s]+\.[^@\s]+$")


class PhysicalPrintSettings(BaseModel):
    """A4 physical print. On pre-printed letterhead the page keeps the reserved top and bottom free (the sheet's
    printed heading and contact footer) and prints no logo, heading, watermark, footer or Terms (on its back)."""
    model_config = ConfigDict(extra="forbid")
    letterhead: bool = True
    top_mm: int = Field(default=45, ge=0, le=120)
    bottom_mm: int = Field(default=30, ge=0, le=100)
    left_mm: int = Field(default=12, ge=5, le=40)
    right_mm: int = Field(default=12, ge=5, le=40)


class DigitalCopySettings(BaseModel):
    """The branded digital copy (A4): heading (uploaded artwork, else these lines), watermark, contact footer and a
    Terms page."""
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    heading_line1: str = Field(default="SREE MAYURI", max_length=60)
    heading_line2: str = Field(default="SILVER JEWELLERY", max_length=60)
    tagline: str = Field(default="\u201cSilver That Speaks\u201d", max_length=80)
    show_watermark: bool = True
    watermark_opacity: int = Field(default=14, ge=3, le=40)          # percent
    show_contact_footer: bool = True


class ContactSettings(BaseModel):
    """The shop's contact details printed at the foot of the digital copy."""
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    phone1: str = Field(default="+91 9010329596", max_length=20)
    phone2: str = Field(default="+91 8575256789", max_length=20)
    email: str = Field(default="sreemayurijewellery@gmail.com", max_length=120)
    address: str = Field(default="Manikonda, Puppalguda Road, Opp. Canara Bank, Hyderabad.", max_length=200)

    @field_validator("phone1", "phone2")
    @classmethod
    def _phone(cls, v: str) -> str:
        if not _PHONE.match(v):
            raise ValueError("A phone number may hold only digits, spaces, +, - and brackets (20 characters at most)")
        return v

    @field_validator("email")
    @classmethod
    def _email(cls, v: str) -> str:
        if not _EMAIL.match(v):
            raise ValueError("Enter a valid email address or leave it blank")
        return v


ARTWORK_KINDS = ("heading", "watermark")
_KEY = re.compile(r"^print_artwork/0/[0-9a-f]{32}\.(jpg|png)$")


class ArtworkKeys(BaseModel):
    """Storage keys of the uploaded digital-copy artwork. Kept by the server: a save never takes them from the
    request (service.save), and they are never sent to the browser (``exclude``)."""
    model_config = ConfigDict(extra="forbid")
    heading: str = ""
    watermark: str = ""

    @field_validator("heading", "watermark")
    @classmethod
    def _key(cls, v: str) -> str:
        if v and not _KEY.match(v):
            raise ValueError("not an artwork file")
        return v


class InvoiceSettings(BaseModel):
    """The whole sale-invoice configuration (stored as JSON in print_settings.settings)."""
    model_config = ConfigDict(extra="forbid")
    general: GeneralSettings = Field(default_factory=GeneralSettings)
    columns: list[ColumnSetting] = Field(default_factory=list)
    sections: dict[str, bool] = Field(default_factory=dict)
    physical: PhysicalPrintSettings = Field(default_factory=PhysicalPrintSettings)
    digital: DigitalCopySettings = Field(default_factory=DigitalCopySettings)
    contact: ContactSettings = Field(default_factory=ContactSettings)
    assets: ArtworkKeys = Field(default_factory=ArtworkKeys, exclude=True)

    @model_validator(mode="after")
    def _check(self):
        _normalise(self, COLUMNS, SECTIONS, "invoice")
        return self


def _normalise(settings, columns: tuple[Column, ...], sections: dict[str, bool], document: str) -> None:
    """Check the columns and sections against the document's catalogue and complete them."""
    by_key = {c.key: c for c in columns}
    seen: set[str] = set()
    for c in settings.columns:
        if c.key not in by_key:
            raise ValueError(f"'{c.key}' is not a column the {document} can show")
        if c.key in seen:
            raise ValueError(f"Column '{c.key}' is listed twice")
        if by_key[c.key].mandatory and not c.visible:
            raise ValueError(f"'{by_key[c.key].heading}' is mandatory on the {document} and cannot be hidden")
        seen.add(c.key)
    # Columns not listed keep their default place at the end (a catalogue that grows
    # later never breaks saved settings).
    for col in columns:
        if col.key not in seen:
            settings.columns.append(ColumnSetting(key=col.key, heading=col.heading,
                                                  visible=col.visible or col.mandatory))
    for k in settings.sections:
        if k not in sections:
            raise ValueError(f"'{k}' is not a {document} section")
    settings.sections = {k: settings.sections.get(k, v) for k, v in sections.items()}


def defaults() -> InvoiceSettings:
    return InvoiceSettings()


def catalogue() -> list[dict]:
    """The column catalogue for the configuration screen."""
    return _catalogue(COLUMNS)


def _catalogue(columns: tuple[Column, ...]) -> list[dict]:
    return [{"key": c.key, "heading": c.heading, "visible": c.visible, "mandatory": c.mandatory}
            for c in columns]


# ------------------------------------------------------------------ Purchase Return Note
RETURN_COLUMNS: tuple[Column, ...] = (
    Column("serial", "S.No", True, False),
    Column("tag", "Tag / Purchase ID", True, True),
    Column("purchase", "Purchase ID", True, False),
    Column("category", "Category", True, False),
    Column("subcategory", "Subcategory", False, False),
    Column("qty", "Pcs", True, True),
    Column("gross_wt", "Gross Wt (g)", True, False),
    Column("net_wt", "Net Wt (g)", False, False),
    Column("purity", "Purity", True, False),
    Column("pure_wt", "Pure Wt (g)", True, False),
    Column("mc", "MC (₹)", False, False),
    Column("purchase_value", "Purchase Value (₹)", True, False),
    Column("settle_metal", "Metal Debited (g)", True, True),
    Column("settle_value", "Amount Debited (₹)", True, True),
)
RETURN_SECTIONS: dict[str, bool] = {
    "company_details": True,
    "dealer_contact": True,
    "dealer_address": True,
    "dealer_gstin": False,
    "purchase_application": True,
    "balance": True,
    "reason": True,
    "remarks": True,
    "signature": True,
    "footer": True,
}


class ReturnGeneralSettings(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    company_name: str = Field(default="", max_length=150)
    address: str = Field(default="", max_length=500)
    contact: str = Field(default="", max_length=150)
    gstin: str = ""
    title: str = Field(default="Purchase Return Note", min_length=1, max_length=60)
    # Owner 2026-12-24: every document prints on A4 (Tag Printing apart). An older saved "A5" is read as A4.
    paper_size: Literal["A4"] = "A4"

    @field_validator("paper_size", mode="before")
    @classmethod
    def _a4(cls, v):
        return "A4" if v in ("A4", "A5", None, "") else v
    header_text: str = Field(default="", max_length=500)
    footer_message: str = Field(default="", max_length=500)
    signature_label: str = Field(default="Authorised Signatory", max_length=60)
    dealer_signature_label: str = Field(default="Dealer's Signature", max_length=60)
    show_logo: bool = True

    @field_validator("gstin")
    @classmethod
    def _gstin(cls, v: str) -> str:
        return gstin_rules.check(v)


class ReturnNoteSettings(BaseModel):
    """The whole Purchase Return Note configuration (print_settings.settings JSON)."""
    model_config = ConfigDict(extra="forbid")
    general: ReturnGeneralSettings = Field(default_factory=ReturnGeneralSettings)
    columns: list[ColumnSetting] = Field(default_factory=list)
    sections: dict[str, bool] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _check(self):
        _normalise(self, RETURN_COLUMNS, RETURN_SECTIONS, "return note")
        return self


class SalesConfigSettings(BaseModel):
    """Settings → Sales Configuration (owner 2026-12-24). Read by Add Sale; changed with print_settings:manage."""
    model_config = ConfigDict(extra="forbid")

    # Add Sale's Non-Tag Entry button (Batch 2): off until the shop switches it on.
    allow_non_tag_entry: bool = False


@dataclass(frozen=True)
class DocumentSpec:
    model: type[BaseModel]
    columns: tuple[Column, ...]
    # Who may read the settings (printing uses them); changing them needs print_settings:manage.
    readers: tuple[str, ...]

    def defaults(self) -> BaseModel:
        return self.model()

    def catalogue(self) -> list[dict]:
        return _catalogue(self.columns)


SPECS: dict[str, DocumentSpec] = {
    "sale_invoice": DocumentSpec(InvoiceSettings, COLUMNS, ("sale:read", "sale:create")),
    "purchase_return": DocumentSpec(ReturnNoteSettings, RETURN_COLUMNS,
                                    ("purchase_return:read", "purchase_return:create", "purchase_return:update")),
    "sales_config": DocumentSpec(SalesConfigSettings, (), ("sale:read", "sale:create", "sale:edit")),
}
