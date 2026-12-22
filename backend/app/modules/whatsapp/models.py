"""WhatsApp invoice sending tables (owner decisions D1-D16, 2026-12-22; docs/WHATSAPP_MODULE.md section 3).

Seven new tables; none changes an existing one. Sales, customers and every financial table are only referred to.

* ``whatsapp_settings``          one row: the Admin's switches and the last connection test (nothing secret)
* ``customer_whatsapp_numbers``  each customer's WhatsApp number as a history: a change adds a row and ends the old one
* ``whatsapp_documents``         the invoice PDFs that were prepared for sending: immutable revisions per bill
* ``whatsapp_media_uploads``     a document uploaded to Meta (the media id lasts 30 days)
* ``whatsapp_messages``          one send attempt each: send, retry or resend
* ``whatsapp_render_tickets``    one-time passes for the server's headless browser (only a hash is kept)
* ``whatsapp_status_events``     delivery statuses from Meta's webhook (used once delivery status is switched on)

The triggers at the end let the database itself refuse what must never happen: deleting history, changing a saved
number or a prepared PDF, rewriting a status Meta reported. The migration carries its own copy; a test compares them.
"""
import datetime as dt

from sqlalchemy import (
    DDL, Boolean, CheckConstraint, ForeignKey, Index, Integer, String, UniqueConstraint, event, false, func, text,
    true,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.common.models import PKMixin
from app.common.types import UTCDateTime
from app.core.database import Base

# whatsapp_messages.status. IN_FLIGHT: at most one per bill (partial unique index).
PENDING, RENDERING, UPLOADING, READY, SENDING = "pending", "rendering", "uploading", "ready_to_send", "sending"
ACCEPTED, SENT, DELIVERED, READ, FAILED, UNCERTAIN = "accepted", "sent", "delivered", "read", "failed", "uncertain"
IN_FLIGHT = (PENDING, RENDERING, UPLOADING, READY, SENDING)
STATUSES = IN_FLIGHT + (ACCEPTED, SENT, DELIVERED, READ, FAILED, UNCERTAIN)
SEND, RETRY, RESEND = "send", "retry", "resend"                                # whatsapp_messages.kind
STORED, MOBILE, ENTERED = "stored_whatsapp", "registered_mobile", "entered"    # whatsapp_messages.recipient_source
FAILURE_STAGES = ("", "eligibility", "render", "upload", "send", "delivery")
NUMBER_SOURCES = ("customer_created", "customer_profile", "send_dialog")       # customer_whatsapp_numbers.source
END_REASONS = ("", "corrected", "removed", "no_whatsapp")
WEBHOOK_STATUSES = (SENT, DELIVERED, READ, FAILED)                             # whatsapp_status_events.status


def _in(column: str, values) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


_E164 = "substr({c}, 1, 1) = '+' AND length({c}) BETWEEN 9 AND 16"


class WhatsAppSettings(Base):
    """The single settings row (id 1). Credentials are never here: they live in the backend .env (D5)."""
    __tablename__ = "whatsapp_settings"
    __table_args__ = (CheckConstraint("id = 1", name="single_row"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=false())
    # D2 (webhook-ready V1): delivery status from Meta's webhook; off until a public HTTPS route exists.
    webhooks_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False,
                                                   server_default=false())
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    last_test_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    last_test_ok: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    last_test_detail: Mapped[str] = mapped_column(String(500), nullable=False, default="", server_default="")
    last_webhook_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    updated_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    updated_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), server_default=func.now(), nullable=False)


class CustomerWhatsAppNumber(PKMixin, Base):
    """One saved WhatsApp number of a customer (D6). The current row has ``is_current``; a correction ends it and
    adds a new one, so the history stays. ``no_whatsapp``: the customer has none or does not want invoices on it."""
    __tablename__ = "customer_whatsapp_numbers"
    __table_args__ = (
        CheckConstraint("(number_e164 IS NULL) = no_whatsapp", name="number_or_no_whatsapp"),
        CheckConstraint(f"number_e164 IS NULL OR ({_E164.format(c='number_e164')})", name="number_e164_format"),
        CheckConstraint(_in("source", NUMBER_SOURCES), name="source_valid"),
        CheckConstraint(_in("end_reason", END_REASONS), name="end_reason_valid"),
        CheckConstraint("is_current = (ended_at IS NULL)", name="current_until_ended"),
        CheckConstraint("(ended_at IS NULL) = (ended_by IS NULL) AND (ended_at IS NULL) = (end_reason = '')",
                        name="end_together"),
        Index("uq_customer_whatsapp_numbers_current", "customer_id", unique=True,
              sqlite_where=text("is_current = 1"), postgresql_where=text("is_current")),
    )

    customer_id: Mapped[int] = mapped_column(ForeignKey("customers.id"), nullable=False, index=True)
    number_e164: Mapped[str | None] = mapped_column(String(16), nullable=True)
    no_whatsapp: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=false())
    source: Mapped[str] = mapped_column(String(20), nullable=False)
    is_current: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default=true())
    set_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    set_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), server_default=func.now(), nullable=False)
    source_sale_id: Mapped[int | None] = mapped_column(ForeignKey("sales.id"), nullable=True)
    ended_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    ended_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    end_reason: Mapped[str] = mapped_column(String(20), nullable=False, default="", server_default="")


class WhatsAppDocument(PKMixin, Base):
    """An invoice PDF prepared for sending (D9, correction 1). Never changed: an edited bill gets a new revision.
    Only ``file_deleted_at`` is set once, when the retention period removes the file (D11); the row stays."""
    __tablename__ = "whatsapp_documents"
    __table_args__ = (
        UniqueConstraint("sale_id", "revision_no", name="uq_whatsapp_documents_sale_revision"),
        CheckConstraint("revision_no >= 1", name="revision_positive"),
        CheckConstraint("size_bytes > 0 AND page_count >= 1", name="file_not_empty"),
        CheckConstraint(_in("paper_size", ("A4", "A5")), name="paper_size_valid"),
        CheckConstraint("length(sha256) = 64", name="sha256_length"),
    )

    sale_id: Mapped[int] = mapped_column(ForeignKey("sales.id"), nullable=False, index=True)
    revision_no: Mapped[int] = mapped_column(Integer, nullable=False)
    bill_no: Mapped[str] = mapped_column(String(20), nullable=False)
    # The bill's state when rendered: status and number of edits (e.g. "active:e2"); a different state = a new revision.
    bill_state: Mapped[str] = mapped_column(String(40), nullable=False)
    is_revised: Mapped[bool] = mapped_column(Boolean, nullable=False)
    print_settings_version: Mapped[int] = mapped_column(Integer, nullable=False)
    paper_size: Mapped[str] = mapped_column(String(4), nullable=False)
    storage_key: Mapped[str] = mapped_column(String(200), nullable=False, unique=True)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    page_count: Mapped[int] = mapped_column(Integer, nullable=False)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    created_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), server_default=func.now(), nullable=False)
    file_expires_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), nullable=False)
    file_deleted_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)


class WhatsAppMediaUpload(PKMixin, Base):
    """A document uploaded to Meta. Append-only; a send reuses an upload that has not expired."""
    __tablename__ = "whatsapp_media_uploads"

    document_id: Mapped[int] = mapped_column(ForeignKey("whatsapp_documents.id"), nullable=False, index=True)
    provider_media_id: Mapped[str] = mapped_column(String(128), nullable=False)
    uploaded_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), server_default=func.now(), nullable=False)
    expires_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), nullable=False)


class WhatsAppMessage(PKMixin, Base):
    """One attempt to send a bill's invoice. Kept for ever (no deletion). ``document_id`` is the exact PDF sent."""
    __tablename__ = "whatsapp_messages"
    __table_args__ = (
        CheckConstraint(_in("status", STATUSES), name="status_valid"),
        CheckConstraint(_in("kind", (SEND, RETRY, RESEND)), name="kind_valid"),
        CheckConstraint(_in("recipient_source", (STORED, MOBILE, ENTERED)), name="recipient_source_valid"),
        CheckConstraint(_in("failure_stage", FAILURE_STAGES), name="failure_stage_valid"),
        CheckConstraint(_E164.format(c="recipient_e164"), name="recipient_e164_format"),
        CheckConstraint("(kind = 'retry') = (retry_of_id IS NOT NULL)", name="retry_has_origin"),
        CheckConstraint("auto_attempts >= 0", name="auto_attempts_non_negative"),
        CheckConstraint("status <> 'failed' OR failure_stage <> ''", name="failure_has_stage"),
        Index("uq_whatsapp_messages_in_flight", "sale_id", unique=True,
              sqlite_where=text(_in("status", IN_FLIGHT)), postgresql_where=text(_in("status", IN_FLIGHT))),
        Index("ix_whatsapp_messages_due", "status", "next_attempt_at"),
    )

    sale_id: Mapped[int] = mapped_column(ForeignKey("sales.id"), nullable=False, index=True)
    bill_no: Mapped[str] = mapped_column(String(20), nullable=False)
    customer_id: Mapped[int] = mapped_column(ForeignKey("customers.id"), nullable=False, index=True)
    customer_name: Mapped[str] = mapped_column(String(150), nullable=False)
    recipient_e164: Mapped[str] = mapped_column(String(16), nullable=False)
    recipient_source: Mapped[str] = mapped_column(String(20), nullable=False)
    number_saved: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=false())
    kind: Mapped[str] = mapped_column(String(10), nullable=False)
    retry_of_id: Mapped[int | None] = mapped_column(ForeignKey("whatsapp_messages.id"), nullable=True)
    acknowledged_uncertain: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False,
                                                         server_default=false())
    document_id: Mapped[int | None] = mapped_column(ForeignKey("whatsapp_documents.id"), nullable=True)
    media_upload_id: Mapped[int | None] = mapped_column(ForeignKey("whatsapp_media_uploads.id"), nullable=True)
    template_name: Mapped[str] = mapped_column(String(100), nullable=False)
    template_language: Mapped[str] = mapped_column(String(20), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default=PENDING)
    failure_stage: Mapped[str] = mapped_column(String(16), nullable=False, default="", server_default="")
    error_code: Mapped[str] = mapped_column(String(20), nullable=False, default="", server_default="")
    error_title: Mapped[str] = mapped_column(String(200), nullable=False, default="", server_default="")
    error_detail: Mapped[str] = mapped_column(String(500), nullable=False, default="", server_default="")
    auto_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    next_attempt_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    lease_token: Mapped[str | None] = mapped_column(String(64), nullable=True)
    lease_until: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    send_started_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    provider_message_id: Mapped[str | None] = mapped_column(String(128), nullable=True, unique=True)
    accepted_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    sent_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    delivered_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    read_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    failed_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    requested_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    requested_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), server_default=func.now(), nullable=False,
                                                      index=True)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False, unique=True)
    request_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    updated_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), server_default=func.now(), onupdate=func.now(),
                                                    nullable=False)


class WhatsAppRenderTicket(PKMixin, Base):
    """A one-time pass for the headless browser to read one bill's invoice (correction 2). Only the SHA-256 of the
    ticket is stored; it lasts 60 seconds and works once. Old rows are purged."""
    __tablename__ = "whatsapp_render_tickets"
    __table_args__ = (CheckConstraint("length(ticket_hash) = 64", name="hash_length"),)

    ticket_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    sale_id: Mapped[int] = mapped_column(ForeignKey("sales.id"), nullable=False)
    message_id: Mapped[int] = mapped_column(ForeignKey("whatsapp_messages.id"), nullable=False, index=True)
    created_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), server_default=func.now(), nullable=False)
    expires_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), nullable=False)
    used_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)


class WhatsAppStatusEvent(PKMixin, Base):
    """A status Meta reported through the webhook. Append-only; the same (message, status) is kept once."""
    __tablename__ = "whatsapp_status_events"
    __table_args__ = (
        UniqueConstraint("provider_message_id", "status", name="uq_whatsapp_status_events_message_status"),
        CheckConstraint(_in("status", WEBHOOK_STATUSES), name="status_valid"),
    )

    message_id: Mapped[int | None] = mapped_column(ForeignKey("whatsapp_messages.id"), nullable=True, index=True)
    provider_message_id: Mapped[str] = mapped_column(String(128), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    provider_timestamp: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    error_code: Mapped[str] = mapped_column(String(20), nullable=False, default="", server_default="")
    error_title: Mapped[str] = mapped_column(String(200), nullable=False, default="", server_default="")
    received_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), server_default=func.now(), nullable=False)


TABLES = ("whatsapp_settings", "customer_whatsapp_numbers", "whatsapp_documents", "whatsapp_media_uploads",
          "whatsapp_messages", "whatsapp_render_tickets", "whatsapp_status_events")


# ---------------------------------------------------------------------------------------------
# What the database itself refuses. The migration carries its own copy; a test compares the two.
# ---------------------------------------------------------------------------------------------
def _changed(*columns: str) -> str:
    return " OR ".join(f"CAST(OLD.{c} AS TEXT) {{ne}} CAST(NEW.{c} AS TEXT)" for c in columns)


# (table, trigger name, WHEN condition or None for "every update", message)
REFUSED_UPDATES: tuple[tuple[str, str, str | None, str], ...] = (
    ("customer_whatsapp_numbers", "fixed",
     "OLD.ended_at IS NOT NULL OR " + _changed("customer_id", "number_e164", "no_whatsapp", "source", "set_by",
                                               "set_at", "source_sale_id"),
     "A saved WhatsApp number cannot be changed; save a new one instead"),
    ("whatsapp_documents", "fixed",
     "OLD.file_deleted_at IS NOT NULL OR " + _changed(
         "sale_id", "revision_no", "bill_no", "bill_state", "is_revised", "print_settings_version", "paper_size",
         "storage_key", "sha256", "size_bytes", "page_count", "created_by", "created_at", "file_expires_at"),
     "A prepared invoice PDF cannot be changed"),
    ("whatsapp_media_uploads", "no_update", None, "A recorded upload cannot be changed"),
    ("whatsapp_messages", "facts_fixed",
     _changed("sale_id", "bill_no", "customer_id", "customer_name", "recipient_e164", "recipient_source", "kind",
              "retry_of_id", "requested_by", "requested_at", "idempotency_key", "request_hash")
     + " OR (OLD.document_id IS NOT NULL AND " + _changed("document_id") + ")"
     + " OR (OLD.provider_message_id IS NOT NULL AND " + _changed("provider_message_id") + ")",
     "The recipient, bill and document of a WhatsApp attempt cannot be changed"),
    ("whatsapp_status_events", "no_update", None, "A status reported by WhatsApp cannot be changed"),
)
NO_DELETE = ("customer_whatsapp_numbers", "whatsapp_documents", "whatsapp_media_uploads", "whatsapp_messages",
             "whatsapp_status_events")


def statements(dialect: str, table: str) -> list[str]:
    """The triggers of one table."""
    out = []
    if dialect == "sqlite":
        for t, name, when, message in REFUSED_UPDATES:
            if t == table:
                cond = f"WHEN {when.format(ne='IS NOT')} " if when else ""
                out.append(f"CREATE TRIGGER {t}_{name} BEFORE UPDATE ON {t} {cond}"
                           f"BEGIN SELECT RAISE(ABORT, '{message}'); END")
        if table in NO_DELETE:
            out.append(f"CREATE TRIGGER {table}_no_delete BEFORE DELETE ON {table} "
                       f"BEGIN SELECT RAISE(ABORT, '{table} rows cannot be deleted'); END")
    elif dialect == "postgresql":
        if table in NO_DELETE:            # each table brings it: create_all may make them in any order
            out.append("CREATE OR REPLACE FUNCTION whatsapp_refuse() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN "
                       "RAISE EXCEPTION USING MESSAGE = TG_ARGV[0], ERRCODE = 'integrity_constraint_violation'; END $$")
        for t, name, when, message in REFUSED_UPDATES:
            if t == table:
                cond = f"WHEN ({when.format(ne='IS DISTINCT FROM')}) " if when else ""
                out.append(f"CREATE TRIGGER {t}_{name} BEFORE UPDATE ON {t} FOR EACH ROW {cond}"
                           f"EXECUTE FUNCTION whatsapp_refuse('{message}')")
        if table in NO_DELETE:
            for what, each in (("DELETE", "ROW"), ("TRUNCATE", "STATEMENT")):
                out.append(f"CREATE TRIGGER {table}_no_{what.lower()} BEFORE {what} ON {table} FOR EACH {each} "
                           f"EXECUTE FUNCTION whatsapp_refuse('{table} rows cannot be deleted')")
    return out


for _model in (CustomerWhatsAppNumber, WhatsAppDocument, WhatsAppMediaUpload, WhatsAppMessage, WhatsAppStatusEvent):
    for _dialect in ("sqlite", "postgresql"):
        for _stmt in statements(_dialect, _model.__tablename__):
            event.listen(_model.__table__, "after_create", DDL(_stmt).execute_if(dialect=_dialect))
