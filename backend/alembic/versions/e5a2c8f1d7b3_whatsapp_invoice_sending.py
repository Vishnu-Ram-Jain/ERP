"""WhatsApp invoice sending (owner decisions D1-D16, 2026-12-22; docs/WHATSAPP_MODULE.md)

Additive: seven new tables, their indexes and the triggers that refuse deleting history or changing what was saved
(a WhatsApp number, a prepared invoice PDF, a recorded upload, the facts of a send attempt, a status Meta reported).
They refer to sales, customers and users; none of those tables or their rows change. The four permissions
whatsapp:send, whatsapp:resend, whatsapp_history:read and whatsapp_settings:manage are added by the application's
seed, as always (Admin only: the Employee role gets none).

The delivery-status table (whatsapp_status_events) is created now so that switching delivery status on later needs
no migration (owner decision D2: webhook-ready V1).

DOWNGRADE IS REFUSED once anything was recorded (a saved number, a prepared PDF, a send attempt, a status): those
rows explain what a customer received. Otherwise it drops the tables, and the four permissions with their grants.

Revision ID: e5a2c8f1d7b3
Revises: c4e7a1d9b2f6
Create Date: 2026-12-22 23:30:00
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "e5a2c8f1d7b3"
down_revision: Union[str, Sequence[str], None] = "c4e7a1d9b2f6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

PERMISSIONS = ("whatsapp:send", "whatsapp:resend", "whatsapp_history:read", "whatsapp_settings:manage")
HISTORY = ("customer_whatsapp_numbers", "whatsapp_documents", "whatsapp_messages", "whatsapp_status_events")
IN_FLIGHT = "status IN ('pending', 'rendering', 'uploading', 'ready_to_send', 'sending')"
E164 = "substr({c}, 1, 1) = '+' AND length({c}) BETWEEN 9 AND 16"
NOW = sa.text("(CURRENT_TIMESTAMP)")


def _when(table):
    def fk(column: str, target: str) -> sa.ForeignKeyConstraint:
        return sa.ForeignKeyConstraint([column], [f"{target}.id"], name=op.f(f"fk_{table}_{column}_{target}"))

    def ck(name: str, condition: str) -> sa.CheckConstraint:
        return sa.CheckConstraint(condition, name=op.f(f"ck_{table}_{name}"))

    def pk() -> sa.PrimaryKeyConstraint:
        return sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{table}"))

    return fk, ck, pk


def _dt(name: str, nullable: bool = True, now: bool = False) -> sa.Column:
    return sa.Column(name, sa.DateTime(timezone=True), server_default=NOW if now else None, nullable=nullable)


def _text(name: str, length: int) -> sa.Column:
    return sa.Column(name, sa.String(length=length), server_default="", nullable=False)


# ---------------------------------------------------------------------------------------------
# Frozen copy of app/modules/whatsapp/models.py statements() (a test compares the two)
# ---------------------------------------------------------------------------------------------
def _changed(*columns: str) -> str:
    return " OR ".join(f"CAST(OLD.{c} AS TEXT) {{ne}} CAST(NEW.{c} AS TEXT)" for c in columns)


REFUSED_UPDATES = (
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


def _statements(dialect: str, table: str) -> list[str]:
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
        if table in NO_DELETE:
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


def upgrade() -> None:
    t = "whatsapp_settings"
    fk, ck, pk = _when(t)
    op.create_table(
        t,
        sa.Column("id", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column("enabled", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("webhooks_enabled", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("version", sa.Integer(), server_default="0", nullable=False),
        _dt("last_test_at"),
        sa.Column("last_test_ok", sa.Boolean(), nullable=True),
        _text("last_test_detail", 500),
        _dt("last_webhook_at"),
        sa.Column("updated_by", sa.Integer(), nullable=True),
        _dt("updated_at", nullable=False, now=True),
        ck("single_row", "id = 1"),
        fk("updated_by", "users"),
        pk(),
    )

    t = "customer_whatsapp_numbers"
    fk, ck, pk = _when(t)
    op.create_table(
        t,
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("customer_id", sa.Integer(), nullable=False),
        sa.Column("number_e164", sa.String(length=16), nullable=True),
        sa.Column("no_whatsapp", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("source", sa.String(length=20), nullable=False),
        sa.Column("is_current", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column("set_by", sa.Integer(), nullable=False),
        _dt("set_at", nullable=False, now=True),
        sa.Column("source_sale_id", sa.Integer(), nullable=True),
        sa.Column("ended_by", sa.Integer(), nullable=True),
        _dt("ended_at"),
        _text("end_reason", 20),
        ck("number_or_no_whatsapp", "(number_e164 IS NULL) = no_whatsapp"),
        ck("number_e164_format", f"number_e164 IS NULL OR ({E164.format(c='number_e164')})"),
        ck("source_valid", "source IN ('customer_created', 'customer_profile', 'send_dialog')"),
        ck("end_reason_valid", "end_reason IN ('', 'corrected', 'removed', 'no_whatsapp')"),
        ck("current_until_ended", "is_current = (ended_at IS NULL)"),
        ck("end_together", "(ended_at IS NULL) = (ended_by IS NULL) AND (ended_at IS NULL) = (end_reason = '')"),
        fk("customer_id", "customers"),
        fk("set_by", "users"),
        fk("source_sale_id", "sales"),
        fk("ended_by", "users"),
        pk(),
    )
    op.create_index("uq_customer_whatsapp_numbers_current", t, ["customer_id"], unique=True,
                    sqlite_where=sa.text("is_current = 1"), postgresql_where=sa.text("is_current"))
    op.create_index(op.f(f"ix_{t}_customer_id"), t, ["customer_id"], unique=False)

    t = "whatsapp_documents"
    fk, ck, pk = _when(t)
    op.create_table(
        t,
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("sale_id", sa.Integer(), nullable=False),
        sa.Column("revision_no", sa.Integer(), nullable=False),
        sa.Column("bill_no", sa.String(length=20), nullable=False),
        sa.Column("bill_state", sa.String(length=40), nullable=False),
        sa.Column("is_revised", sa.Boolean(), nullable=False),
        sa.Column("print_settings_version", sa.Integer(), nullable=False),
        sa.Column("paper_size", sa.String(length=4), nullable=False),
        sa.Column("storage_key", sa.String(length=200), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("page_count", sa.Integer(), nullable=False),
        sa.Column("created_by", sa.Integer(), nullable=False),
        _dt("created_at", nullable=False, now=True),
        _dt("file_expires_at", nullable=False),
        _dt("file_deleted_at"),
        ck("revision_positive", "revision_no >= 1"),
        ck("file_not_empty", "size_bytes > 0 AND page_count >= 1"),
        ck("paper_size_valid", "paper_size IN ('A4', 'A5')"),
        ck("sha256_length", "length(sha256) = 64"),
        fk("sale_id", "sales"),
        fk("created_by", "users"),
        pk(),
        sa.UniqueConstraint("sale_id", "revision_no", name="uq_whatsapp_documents_sale_revision"),
        sa.UniqueConstraint("storage_key", name=op.f(f"uq_{t}_storage_key")),
    )
    op.create_index(op.f(f"ix_{t}_sale_id"), t, ["sale_id"], unique=False)

    t = "whatsapp_media_uploads"
    fk, ck, pk = _when(t)
    op.create_table(
        t,
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("document_id", sa.Integer(), nullable=False),
        sa.Column("provider_media_id", sa.String(length=128), nullable=False),
        _dt("uploaded_at", nullable=False, now=True),
        _dt("expires_at", nullable=False),
        fk("document_id", "whatsapp_documents"),
        pk(),
    )
    op.create_index(op.f(f"ix_{t}_document_id"), t, ["document_id"], unique=False)

    t = "whatsapp_messages"
    fk, ck, pk = _when(t)
    op.create_table(
        t,
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("sale_id", sa.Integer(), nullable=False),
        sa.Column("bill_no", sa.String(length=20), nullable=False),
        sa.Column("customer_id", sa.Integer(), nullable=False),
        sa.Column("customer_name", sa.String(length=150), nullable=False),
        sa.Column("recipient_e164", sa.String(length=16), nullable=False),
        sa.Column("recipient_source", sa.String(length=20), nullable=False),
        sa.Column("number_saved", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("kind", sa.String(length=10), nullable=False),
        sa.Column("retry_of_id", sa.Integer(), nullable=True),
        sa.Column("acknowledged_uncertain", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("document_id", sa.Integer(), nullable=True),
        sa.Column("media_upload_id", sa.Integer(), nullable=True),
        sa.Column("template_name", sa.String(length=100), nullable=False),
        sa.Column("template_language", sa.String(length=20), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        _text("failure_stage", 16),
        _text("error_code", 20),
        _text("error_title", 200),
        _text("error_detail", 500),
        sa.Column("auto_attempts", sa.Integer(), server_default="0", nullable=False),
        _dt("next_attempt_at"),
        sa.Column("lease_token", sa.String(length=64), nullable=True),
        _dt("lease_until"),
        _dt("send_started_at"),
        sa.Column("provider_message_id", sa.String(length=128), nullable=True),
        _dt("accepted_at"),
        _dt("sent_at"),
        _dt("delivered_at"),
        _dt("read_at"),
        _dt("failed_at"),
        sa.Column("requested_by", sa.Integer(), nullable=False),
        _dt("requested_at", nullable=False, now=True),
        sa.Column("idempotency_key", sa.String(length=128), nullable=False),
        sa.Column("request_hash", sa.String(length=64), nullable=False),
        _dt("updated_at", nullable=False, now=True),
        ck("status_valid", "status IN ('pending', 'rendering', 'uploading', 'ready_to_send', 'sending', 'accepted', "
                           "'sent', 'delivered', 'read', 'failed', 'uncertain')"),
        ck("kind_valid", "kind IN ('send', 'retry', 'resend')"),
        ck("recipient_source_valid", "recipient_source IN ('stored_whatsapp', 'registered_mobile', 'entered')"),
        ck("failure_stage_valid", "failure_stage IN ('', 'eligibility', 'render', 'upload', 'send', 'delivery')"),
        ck("recipient_e164_format", E164.format(c="recipient_e164")),
        ck("retry_has_origin", "(kind = 'retry') = (retry_of_id IS NOT NULL)"),
        ck("auto_attempts_non_negative", "auto_attempts >= 0"),
        ck("failure_has_stage", "status <> 'failed' OR failure_stage <> ''"),
        fk("sale_id", "sales"),
        fk("customer_id", "customers"),
        fk("retry_of_id", "whatsapp_messages"),
        fk("document_id", "whatsapp_documents"),
        fk("media_upload_id", "whatsapp_media_uploads"),
        fk("requested_by", "users"),
        pk(),
        sa.UniqueConstraint("provider_message_id", name=op.f(f"uq_{t}_provider_message_id")),
        sa.UniqueConstraint("idempotency_key", name=op.f(f"uq_{t}_idempotency_key")),
    )
    op.create_index("uq_whatsapp_messages_in_flight", t, ["sale_id"], unique=True,
                    sqlite_where=sa.text(IN_FLIGHT), postgresql_where=sa.text(IN_FLIGHT))
    op.create_index("ix_whatsapp_messages_due", t, ["status", "next_attempt_at"], unique=False)
    for column in ("sale_id", "customer_id", "requested_at"):
        op.create_index(op.f(f"ix_{t}_{column}"), t, [column], unique=False)

    t = "whatsapp_render_tickets"
    fk, ck, pk = _when(t)
    op.create_table(
        t,
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("ticket_hash", sa.String(length=64), nullable=False),
        sa.Column("sale_id", sa.Integer(), nullable=False),
        sa.Column("message_id", sa.Integer(), nullable=False),
        _dt("created_at", nullable=False, now=True),
        _dt("expires_at", nullable=False),
        _dt("used_at"),
        ck("hash_length", "length(ticket_hash) = 64"),
        fk("sale_id", "sales"),
        fk("message_id", "whatsapp_messages"),
        pk(),
        sa.UniqueConstraint("ticket_hash", name=op.f(f"uq_{t}_ticket_hash")),
    )
    op.create_index(op.f(f"ix_{t}_message_id"), t, ["message_id"], unique=False)

    t = "whatsapp_status_events"
    fk, ck, pk = _when(t)
    op.create_table(
        t,
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("message_id", sa.Integer(), nullable=True),
        sa.Column("provider_message_id", sa.String(length=128), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        _dt("provider_timestamp"),
        _text("error_code", 20),
        _text("error_title", 200),
        _dt("received_at", nullable=False, now=True),
        ck("status_valid", "status IN ('sent', 'delivered', 'read', 'failed')"),
        fk("message_id", "whatsapp_messages"),
        pk(),
        sa.UniqueConstraint("provider_message_id", "status", name="uq_whatsapp_status_events_message_status"),
    )
    op.create_index(op.f(f"ix_{t}_message_id"), t, ["message_id"], unique=False)

    dialect = op.get_bind().dialect.name
    for table in NO_DELETE:
        for stmt in _statements(dialect, table):
            op.execute(stmt)


def downgrade() -> None:
    bind = op.get_bind()
    used = [t for t in HISTORY if bind.execute(sa.text(f"SELECT count(*) FROM {t}")).scalar()]
    if used:
        raise RuntimeError(
            "Downgrade refused: WhatsApp records exist (" + ", ".join(used) + "). They explain which invoice was "
            "sent to which number. Restore a backup taken before revision e5a2c8f1d7b3 instead.")
    for table in ("whatsapp_status_events", "whatsapp_render_tickets", "whatsapp_messages", "whatsapp_media_uploads",
                  "whatsapp_documents", "customer_whatsapp_numbers", "whatsapp_settings"):
        op.drop_table(table)                  # its indexes and triggers go with it
    if bind.dialect.name == "postgresql":
        op.execute("DROP FUNCTION IF EXISTS whatsapp_refuse()")
    ids = "(SELECT id FROM permissions WHERE code IN (" + ", ".join(f"'{c}'" for c in PERMISSIONS) + "))"
    for link in ("role_permissions", "user_permissions"):
        op.execute(f"DELETE FROM {link} WHERE permission_id IN {ids}")
    op.execute("DELETE FROM permissions WHERE code IN (" + ", ".join(f"'{c}'" for c in PERMISSIONS) + ")")
