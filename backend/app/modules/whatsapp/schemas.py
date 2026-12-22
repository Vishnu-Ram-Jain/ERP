"""Request and response models of the WhatsApp endpoints. No model carries a secret value."""
import datetime as dt

from pydantic import BaseModel, ConfigDict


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
