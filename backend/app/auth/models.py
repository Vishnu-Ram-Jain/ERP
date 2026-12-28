"""Login safety (docs/LOGIN_SAFETY.md): who is logged in, the second step, and the tries."""
import datetime as dt

from sqlalchemy import JSON, BigInteger, CheckConstraint, ForeignKey, Index, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.common.models import PKMixin, TimestampMixin
from app.common.types import UTCDateTime
from app.core.database import Base

# why a session ended
LOGOUT, BY_ADMIN, PASSWORD_CHANGED, EMPLOYEE_LEFT, SECOND_STEP_RESET, TOKEN_REUSED, EXPIRED = (
    "logout", "admin", "password_changed", "employee_left", "second_step_reset", "token_reused", "expired")
# steps and results of a try
PASSWORD, CODE, RECOVERY = "password", "code", "recovery"
OK, WRONG, WAITING, CLEARED = "ok", "wrong", "waiting", "cleared"


class LoginSession(PKMixin, Base):
    """One login on one computer. The token itself is only in that computer's cookie."""

    __tablename__ = "login_sessions"

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False, index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    previous_token_hash: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    device_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    device_name: Mapped[str] = mapped_column(String(200), nullable=False)
    ip_address: Mapped[str] = mapped_column(String(45), nullable=False)
    created_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), server_default=func.now(), nullable=False)
    last_used_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), nullable=False)      # the last renewal
    expires_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), nullable=False)
    ended_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    ended_reason: Mapped[str] = mapped_column(String(20), default="", server_default="", nullable=False)


class UserSecondStep(PKMixin, TimestampMixin, Base):
    """The secret behind the codes of a person's phone app, encrypted; the key is in the server settings."""

    __tablename__ = "user_second_step"

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), unique=True, nullable=False)
    secret_encrypted: Mapped[str] = mapped_column(Text, nullable=False)
    key_version: Mapped[int] = mapped_column(Integer, nullable=False)
    confirmed_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    last_used_step: Mapped[int] = mapped_column(BigInteger, default=0, server_default="0", nullable=False)
    recovery_codes: Mapped[list] = mapped_column(JSON, nullable=False)       # [{"hash", "used_at"}]


class LoginAttempt(PKMixin, Base):
    """One try. The name typed is kept only as a fingerprint: people sometimes type their password there."""

    __tablename__ = "login_attempts"
    __table_args__ = (
        CheckConstraint("step IN ('password', 'code', 'recovery')", name="step_valid"),
        CheckConstraint("result IN ('ok', 'wrong', 'waiting', 'cleared')", name="result_valid"),
        Index("ix_login_attempts_name_time", "name_hash", "created_at"),
        Index("ix_login_attempts_address_time", "ip_address", "created_at"),
        Index("ix_login_attempts_device_time", "device_hash", "created_at"),
    )

    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    name_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    ip_address: Mapped[str] = mapped_column(String(45), nullable=False)
    device_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    step: Mapped[str] = mapped_column(String(10), nullable=False)
    result: Mapped[str] = mapped_column(String(10), nullable=False)
    created_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), nullable=False)
