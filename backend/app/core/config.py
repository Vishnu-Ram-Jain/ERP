"""Application configuration, loaded from environment / .env file."""
from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )

    # Application
    app_name: str = "Silvix"
    environment: str = "development"
    api_prefix: str = "/api"

    # Database
    database_url: str = "sqlite+aiosqlite:///./silvix.db"

    # Security
    secret_key: str = "dev-secret-change-me-to-a-long-random-string"
    access_token_expire_minutes: int = 60
    refresh_token_expire_days: int = 7
    jwt_algorithm: str = "HS256"

    # CORS
    cors_origins: list[str] = ["http://localhost:5173"]

    # Localisation
    timezone: str = "Asia/Kolkata"

    # File uploads — PRIVATE storage: never mounted as static files; served only
    # through authenticated, permission-checked endpoints (app/core/uploads.py).
    storage_dir: str = "storage"
    max_upload_mb: int = 5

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

    @property
    def is_sqlite(self) -> bool:
        return self.database_url.startswith("sqlite")


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
