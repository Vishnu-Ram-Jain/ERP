"""Request and response models of the WhatsApp endpoints. No model carries a secret value."""
import datetime as dt
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.modules.print_settings import catalog
from app.modules.sales.schemas import InvoiceOut


class ConfigItem(BaseModel):
    name: str
    secret: bool
    required: bool
    set: bool
    value: str | None = None          # always None for a secret


class Configuration(BaseModel):
    items: list[ConfigItem]
    configured: bool
    webhook_configured: bool
    pdf_retention_days: int
    worker_enabled: bool
    webhook_path: str


class SettingsState(BaseModel):
    version: int
    enabled: bool
    webhooks_enabled: bool
    active: bool
    webhooks_active: bool
    last_test_at: dt.datetime | None = None
    last_test_ok: bool | None = None
    last_test_detail: str = ""
    last_webhook_at: dt.datetime | None = None


class PdfPrinterOut(BaseModel):
    """The PDF printer as the running API process sees it: the Playwright package now, the last check since start."""
    state: Literal["not_checked", "ok", "failed"]
    checked_at: dt.datetime | None
    pages: int | None
    size_bytes: int | None
    duration_ms: int | None
    message: str
    package_installed: bool


class SettingsOut(BaseModel):
    configuration: Configuration
    state: SettingsState
    pdf_printer: PdfPrinterOut


class SettingsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    base_version: int
    enabled: bool
    webhooks_enabled: bool


class CheckOut(BaseModel):
    name: str
    ok: bool
    detail: str


class TestOut(BaseModel):
    ok: bool
    checks: list[CheckOut]
    state: SettingsState


class StatusOut(BaseModel):
    """For every signed-in user: whether to show WhatsApp actions at all. No ids, no configuration detail."""
    active: bool
    delivery_status: bool


class NumberRow(BaseModel):
    id: int
    number: str | None = None            # E.164; None when masked or for a "No WhatsApp" row
    display: str
    no_whatsapp: bool
    source: str
    is_current: bool
    set_by_name: str
    set_at: dt.datetime
    source_sale_id: int | None = None
    ended_by_name: str = ""
    ended_at: dt.datetime | None = None
    end_reason: str = ""


class Suggestion(BaseModel):
    number: str | None = None
    display: str
    source: Literal["registered_mobile"]


class CustomerNumberOut(BaseModel):
    customer_id: int
    customer_name: str
    current: NumberRow | None = None
    suggestion: Suggestion | None = None
    history: list[NumberRow]
    can_change: bool
    can_record_first: bool


class CustomerNumberIn(BaseModel):
    """``send_dialog`` is not accepted here: a number saved while sending is recorded by the send itself."""
    model_config = ConfigDict(extra="forbid")
    action: Literal["set", "no_whatsapp", "remove"]
    number: str | None = Field(default=None, max_length=40)
    source: Literal["customer_created", "customer_profile"]
    expected_current_id: int | None = None


class RenderOut(BaseModel):
    """What the render page prints (ticket only): the bill's invoice as Print shows it to the requesting employee."""
    invoice: InvoiceOut
    settings: catalog.InvoiceSettings
    settings_version: int
    logo: str | None            # a data URI, so the page needs no other request
    coupon: str | None
    # The digital copy's heading artwork and watermark (owner 2026-12-24), data URIs or null.
    heading_artwork: str | None = None
    watermark: str | None = None


# ------------------------------------------------------------------ sending (phase 4)
class SendIn(BaseModel):
    """Send, retry or resend a saved customer bill's invoice. Header ``Idempotency-Key`` is required."""
    model_config = ConfigDict(extra="forbid")
    recipient: str = Field(max_length=40)
    kind: Literal["send", "retry", "resend"] = "send"
    retry_of_id: int | None = None
    save_number: bool = False                 # also save it as the customer's WhatsApp number
    acknowledge_uncertain: bool = False       # the last attempt was Not confirmed and the employee accepts a repeat


class DocumentOut(BaseModel):
    id: int
    revision_no: int
    is_revised: bool
    file_name: str
    size_bytes: int
    page_count: int
    created_at: dt.datetime
    file_expires_at: dt.datetime
    file_available: bool


class MessageOut(BaseModel):
    id: int
    sale_id: int
    bill_no: str
    customer_id: int
    customer_name: str
    recipient: str                            # display form; masked without whatsapp:send or customer:update
    recipient_source: str
    number_saved: bool
    kind: str
    retry_of_id: int | None
    acknowledged_uncertain: bool
    status: str
    failure_stage: str
    error_code: str
    error_title: str
    auto_attempts: int
    next_attempt_at: dt.datetime | None
    requested_by_name: str
    requested_at: dt.datetime
    accepted_at: dt.datetime | None
    sent_at: dt.datetime | None
    delivered_at: dt.datetime | None
    read_at: dt.datetime | None
    failed_at: dt.datetime | None
    document: DocumentOut | None


class SendSuggestion(BaseModel):
    number: str | None                        # E.164; None when masked
    display: str
    source: str                               # stored_whatsapp · registered_mobile


class SaleWhatsAppOut(BaseModel):
    sale_id: int
    bill_no: str
    bill_date: dt.date
    customer_id: int | None
    customer_name: str
    eligible: bool
    reason: str | None
    delivery_status: bool
    suggestion: SendSuggestion | None
    no_whatsapp: bool
    can_send: bool
    can_resend: bool
    can_save_number: bool
    accepted: bool
    changed_since_sent: bool                  # the bill changed after the last accepted invoice: a new PDF goes
    in_flight: MessageOut | None
    attempts: list[MessageOut]


class MessageList(BaseModel):
    """WhatsApp History: one page of attempts; the counts cover every attempt of the period and search."""
    items: list[MessageOut]
    total: int
    page: int
    page_size: int
    accepted: int                             # WhatsApp has it (accepted, sent, delivered or read)
    failed: int
    uncertain: int
    in_progress: int
