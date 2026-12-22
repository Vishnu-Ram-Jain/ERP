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


class SettingsOut(BaseModel):
    configuration: Configuration
    state: SettingsState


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
