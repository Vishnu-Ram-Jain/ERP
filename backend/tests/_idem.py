"""Idempotency keys for receipt-tagging requests in tests.

Every POST /inventory/tag needs an ``Idempotency-Key``: one per tagging operation, the
same key only when retrying that operation. Tests that are not about idempotency use a
fresh key per call, exactly like a client starting a new operation.
"""
import uuid


def new_key() -> str:
    return f"test-{uuid.uuid4().hex}"


def tag_headers(h: dict, key: str | None = None) -> dict:
    return {**h, "Idempotency-Key": key or new_key()}
