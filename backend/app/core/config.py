"""Application configuration, loaded from environment / .env file."""
from functools import lru_cache

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )

    # Application
    app_name: str = "Mayuri 360"
    environment: str = "development"
    api_prefix: str = "/api"

    # Database
    database_url: str = "sqlite+aiosqlite:///./silvix.db"

    # Security
    secret_key: str = "dev-secret-change-me-to-a-long-random-string"
    access_token_expire_minutes: int = 60
    refresh_token_expire_days: int = 7
    jwt_algorithm: str = "HS256"
    # Login safety (docs/LOGIN_SAFETY.md). ENVIRONMENT=production starts only when all of it is set.
    public_url: str = ""                                   # the exact address of this instance, https://…
    second_step_keys: SecretStr = SecretStr("")            # "1:<32 random bytes, base64>"; never in the database or its backup
    admin_networks: list[str] = []                         # e.g. ["10.8.0.0/24"]: an Admin logs in only from there; empty = anywhere

    # CORS
    cors_origins: list[str] = ["http://localhost:5173"]

    # Localisation
    timezone: str = "Asia/Kolkata"

    # File uploads — PRIVATE storage: never mounted as static files; served only
    # through authenticated, permission-checked endpoints (app/core/uploads.py).
    storage_dir: str = "storage"
    max_upload_mb: int = 5

    screens_dir: str = ""                  # the built screens, on a server only (app/core/screens.py)

    # Which instance this is (docs/ARCHITECTURE.md). Written into the database once, by the setup, and compared with it
    # at every start: the ERP does not start on the database of another instance.
    instance_letter: str = ""              # empty: Main. Another instance has B, C or D in front of its numbers
    instance_name: str = "Main"
    instance_uid: str = ""                 # compared when set

    # Default branch for single-branch setups / code generation
    default_branch_code: str = "M"
    default_branch_name: str = "Manikonda"

    # Seed admin (created on first run if it does not exist)
    seed_admin_username: str = "admin"
    seed_admin_password: str = "admin123"

    # Tag Printing: the owner's identity for owner decisions (app/modules/tag_print/owner.py). Blank = every
    # owner decision is refused. The second value is an Argon2 hash, never the passphrase.
    tag_print_owner_username: str = ""
    tag_print_owner_passphrase_hash: str = ""
    # Owner decision 2026-12-21: real inventory tags do not wait for the P6 printer acceptance. True brings back
    # the whole P6 gate and its 20-label pilot (needed to carry out a formal P6). Confirmed tag measurements, a
    # valid layout and text that fits are always required.
    tag_print_require_p6: bool = False

    # WhatsApp invoice sending (docs/WHATSAPP_MODULE.md, docs/WHATSAPP_SETUP.md). Every value is the owner's to set
    # in .env; blank = not configured, and nothing is ever sent. The three secrets are SecretStr: never logged,
    # never returned by the API, never sent to the frontend. The webhook values are needed only when delivery
    # status is switched on (Settings → WhatsApp Integration); the application works fully without them.
    whatsapp_access_token: SecretStr = SecretStr("")
    whatsapp_phone_number_id: str = ""
    whatsapp_business_account_id: str = ""
    whatsapp_graph_api_version: str = ""
    whatsapp_template_name: str = ""
    whatsapp_template_language: str = ""
    whatsapp_render_base_url: str = ""
    whatsapp_pdf_retention_days: int = Field(default=90, ge=1, le=3650)
    whatsapp_worker_enabled: bool = True
    whatsapp_graph_base_url: str = "https://graph.facebook.com"
    whatsapp_app_secret: SecretStr = SecretStr("")
    whatsapp_webhook_verify_token: SecretStr = SecretStr("")
    # Business analytics stock outlook (ERP-DEV-098; owner 2026-12-28): the stock-cover target, and a piece held this
    # many days without a recorded sale is slow-moving.
    analytics_cover_target_days: int = Field(default=30, ge=1, le=365)
    analytics_slow_moving_days: int = Field(default=90, ge=1, le=3650)

    @property
    def is_production(self) -> bool:
        return self.environment.strip().lower() == "production"

    @property
    def is_sqlite(self) -> bool:
        return self.database_url.startswith("sqlite")


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
