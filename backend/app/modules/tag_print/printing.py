"""Print, reprint and test-label requests, and the print history (Design v5 sections 5-7, P4).

A request is a print REQUEST: the server returns the saved layout and the label data to render.
Nothing here can know whether a label came out of the printer, and nothing claims it did.

Transaction of an inventory-label request (one transaction, all or nothing):

1. Read checks: the ``Idempotency-Key`` (replay / misuse), the saved configuration (set up and
   current).
2. **Locks**, in the project's lock order: the purchases of the requested items (ascending id),
   then the items themselves (ascending id), with ``lock_row`` (a no-op UPDATE of ``updated_at``
   that changes no value). Every change of an item's stock status (sale, sale cancellation or
   edit, exchange, void, purchase cancellation, asset edit) is an UPDATE of that item's row, and
   sales, voids, cancellations and tagging lock the item's purchase first. So no status change
   can commit between these locks and this request's commit: on PostgreSQL the row locks block
   it, on SQLite the database write lock does.
3. Under the locks: the key again (a concurrent same-key request may have committed while this
   one waited), the configuration again, then each item's eligibility, the print/reprint
   classification from the accepted history, and the permission for every label.
4. Insert the request row and its label rows, commit. Any refusal rolls everything back, so a
   refused request records nothing and does not use up its key.

Physical readiness gate (P5, P0 V2 design sections 15-16): every attempt of every request first
takes the physical guard (``physical.acquire_guard``, no bump: a print never changes readiness),
then the shared gate (``physical.gate``: renderer token, configuration set up and current, P0
active, P6 active for real labels, supported browser, geometric fit), then the P4 checks above,
then the per-label content fit for the whole batch. The request row, its label rows and its
``tag_print_request_physical`` link row (the server-computed fingerprints it relied on) commit
together. A replay re-checks the gate (section 16) and releases the stored response only if the
physical state it relied on is still in force. Lock order: guard, purchases, items.

The print dialog (``outcomes.py``): the page may open it only after ``handover`` recorded that, once per request,
ever. From then on the request's labels are never released again, and its items cannot be requested again before a
person has reported what came out.

Concurrency guarantees: two requests for the same item are serialised by the item locks, so the
second always sees the first's history (and is classified ``reprint``); the partial unique index
"one ``print`` per item" and the unique request key are the database's own final guards. A unique
violation rolls back and the whole request is evaluated again (a same-key duplicate then replays).
"""
import datetime as dt
import hashlib
import json
import re
import unicodedata
from dataclasses import dataclass

from sqlalchemy import case, func, or_, select
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.dates import business_tz
from app.common.locking import lock_row
from app.core.exceptions import AppError, ConflictError, NotFoundError, PermissionDeniedError, ValidationError
from app.modules.branches import service as branches
from app.modules.inventory import numbering
from app.modules.inventory import service as inventory
from app.modules.inventory.models import Product
from app.modules.purchases.models import Purchase, PurchaseItem
from app.modules.tag_print import catalog, labels, outcomes, physical, renderer, service
from app.modules.tag_print.models import (
    ACTION_PRINT, ACTION_REPRINT, KIND_LABELS, KIND_TEST, MAX_LABELS, TagPrintConfigVersion, TagPrintLog,
    TagPrintRequest,
)
from app.modules.tag_print.outcome_models import TagPrintHandover
from app.rbac.models import User

PERM_PRINT = "tag_print:print"
PERM_REPRINT = "tag_print:reprint"
PERM_LOG = "tag_print_log:read"
NEEDS = {ACTION_PRINT: PERM_PRINT, ACTION_REPRINT: PERM_REPRINT}
ACTION_TEST = "test"
REASON_MAX = 200
MAX_ATTEMPTS = 3

PAGE_TOKEN_RE = re.compile(r"^[A-Za-z0-9\-]{16,64}$")
KEY_RE = re.compile(r"^[A-Za-z0-9_\-:.]{8,128}$")    # the project's Idempotency-Key format


NotConfigured = physical.NotConfigured                 # moved to physical (shared gate); names kept
StaleConfigVersion = physical.StaleConfigVersion


class RequestKeyReused(ConflictError):
    code = "request_key_reused"


class AlreadyHandedOver(ConflictError):
    code = "print_already_handed_over"


class LabelsNotPrintable(ValidationError):
    code = "labels_not_printable"


class TestIdentifierInUse(ConflictError):
    code = "test_identifier_in_use"


class PrintBusy(ConflictError):
    code = "tag_print_busy"


@dataclass(frozen=True)
class Actor:
    """The signed-in user's id and permissions, captured once: a rollback expires ORM objects,
    and the request must still know who asked after rolling back a lost race."""
    id: int
    codes: frozenset

    @classmethod
    def of(cls, user: User) -> "Actor":
        return cls(user.id, frozenset(user.effective_permission_codes))


class _Replayed(Exception):
    def __init__(self, response: dict):
        self.response = response


NOT_CONFIGURED = physical.NOT_CONFIGURED
STALE = physical.STALE
KEY_REUSED = ("This request key was already used for a different request. Nothing was recorded by this "
              "request. Start a new print request.")
BUSY = ("Another print request was being recorded at the same moment. Nothing was recorded by this request: "
        "please try again.")


# --------------------------------------------------------------------------------------------
# Input checks
# --------------------------------------------------------------------------------------------
def check_key(key: str | None) -> str:
    key = (key or "").strip()
    if not KEY_RE.match(key):
        message = ("An Idempotency-Key header is required: create one for each print, reprint or test "
                   "label, and send the same key again only when retrying that request."
                   if not key else
                   "Idempotency-Key must be 8-128 characters: letters, digits, '-', '_', ':' or '.'.")
        raise ValidationError(message, details={"field_errors": {"Idempotency-Key": message}})
    return key


def _reason(raw: str | None) -> str | None:
    if raw is None:
        return None
    if not isinstance(raw, str):
        raise ValidationError("Reason must be text.", details={"field_errors": {"reason": "Reason must be text."}})
    text = raw.strip()
    if any(unicodedata.category(ch)[0] == "C" for ch in text):
        msg = "Reason must contain printable characters only."
        raise ValidationError(msg, details={"field_errors": {"reason": msg}})
    if len(text) > REASON_MAX:
        msg = f"Reason must be at most {REASON_MAX} characters."
        raise ValidationError(msg, details={"field_errors": {"reason": msg}})
    return text or None


def _product_ids(ids: list[int]) -> list[int]:
    errors = {}
    if not 1 <= len(ids) <= MAX_LABELS:
        errors["product_ids"] = f"Choose between 1 and {MAX_LABELS} items to print."
    elif any(i < 1 for i in ids):
        errors["product_ids"] = "Item ids must be positive numbers."
    elif len(set(ids)) != len(ids):
        errors["product_ids"] = "Each item can appear only once in a print request."
    if errors:
        raise ValidationError("Cannot accept the print request: " + " ".join(errors.values()),
                              details={"field_errors": errors})
    return list(ids)


def _version(v: int) -> int:
    if v < 0:
        msg = "config_version must be 0 or more."
        raise ValidationError(msg, details={"field_errors": {"config_version": msg}})
    return v


def fingerprint(body: dict) -> str:
    canonical = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


# --------------------------------------------------------------------------------------------
# Shared steps
# --------------------------------------------------------------------------------------------
def _has(user: Actor, code: str) -> bool:
    return "*" in user.codes or code in user.codes


@dataclass(frozen=True)
class Signals:
    """The untrusted compatibility headers of a print-creating call (never part of the request hash)."""
    renderer: str | None = None
    env: str | None = None


async def _replay(session: AsyncSession, key: str, req_hash: str, user: Actor, sig: Signals) -> dict | None:
    """The stored result of the completed request with this key, or None if the key is unused.
    The same key with another body or from another user is refused without disclosing anything.
    A replay is still subject to the caller's current permissions, then to the physical replay gate
    (precedence: key reuse, label permissions, physical state)."""
    rec = (await session.execute(
        select(TagPrintRequest).where(TagPrintRequest.request_key == key)
        .execution_options(populate_existing=True))).scalar_one_or_none()
    if rec is None:
        return None
    if rec.user_id != user.id or rec.request_hash != req_hash:
        raise RequestKeyReused(KEY_REUSED)
    await _check_release(session, rec, user, sig)
    await _refuse_handed_over(session, rec)
    return {**rec.response, "replayed": True}


async def _check_release(session: AsyncSession, rec: TagPrintRequest, user: Actor, sig: Signals) -> None:
    """The caller's current permission for every label, then the physical state the request relied on."""
    needed = {PERM_PRINT} if rec.kind == KIND_TEST else {NEEDS[lb["action"]] for lb in rec.response["labels"]}
    missing = sorted(code for code in needed if not _has(user, code))
    if missing:
        raise PermissionDeniedError(
            "You no longer have permission to receive this print request again. Nothing was recorded.",
            details={"missing_permissions": missing})
    await physical.replay_check(session, rec, sig.renderer, sig.env)


async def _refuse_handed_over(session: AsyncSession, rec: TagPrintRequest) -> None:
    """The labels of a request leave the server for one print dialog only."""
    state = outcomes.state(*await outcomes.records(session, rec.id))
    if state != outcomes.NOT_OPENED:
        raise AlreadyHandedOver(
            f"Request #{rec.id} was already sent to the print dialog, so it is not sent again. "
            + ("Report what came out of the printer." if state == outcomes.AWAITING else
               "What came out is recorded: start a new request if another label is needed.")
            + physical.NOTHING, details={"request_id": rec.id, "state": state})


async def _own_request(session: AsyncSession, user: User, request_id: int) -> TagPrintRequest:
    rec = await session.get(TagPrintRequest, request_id)
    if rec is None:
        raise NotFoundError(f"Print request {request_id} does not exist.")
    if rec.user_id != user.id:
        raise PermissionDeniedError("Only the person who made this print request can print it." + physical.NOTHING)
    return rec


async def resume(session: AsyncSession, user: User, request_id: int, sig: Signals) -> dict:
    """The stored labels of the caller's own request that never opened the print dialog: from any page, browser or
    computer, without its key. The same checks as a replay; nothing is written."""
    try:
        await physical.acquire_guard(session, bump=False)
        rec = await _own_request(session, user, request_id)
        await _check_release(session, rec, Actor.of(user), sig)
        await _refuse_handed_over(session, rec)
        return {**rec.response, "replayed": True}
    finally:
        await session.rollback()


async def handover(session: AsyncSession, user: User, request_id: int, page_token: str, sig: Signals) -> dict:
    """Records, BEFORE the page opens the print dialog, that it is about to. Once per request, ever; everything the
    request relied on is checked again. The page that recorded it may ask again if the answer was lost."""
    if not PAGE_TOKEN_RE.match(page_token):
        msg = "page_token must be 16 to 64 letters, digits or '-'."
        raise ValidationError(msg, details={"field_errors": {"page_token": msg}})
    try:
        await physical.acquire_guard(session, bump=False)
        rec = await _own_request(session, user, request_id)
        await _check_release(session, rec, Actor.of(user), sig)
        done, outcome = await outcomes.records(session, rec.id)
        if outcome is not None or (done is not None and done.page_token != page_token):
            await _refuse_handed_over(session, rec)
        if done is None:
            done = TagPrintHandover(request_id=rec.id, page_token=page_token, handed_over_by_user_id=user.id,
                                    handed_over_at=_now())
            session.add(done)
        out = {"request_id": rec.id, "state": outcomes.AWAITING, "handed_over_at": done.handed_over_at}
        await session.commit()
        return out
    except Exception:
        await session.rollback()
        raise


async def request_status(session: AsyncSession, user: User, key: str | None) -> dict:
    """Read-only: what became of the caller's own earlier request with this key. A reloaded page asks this
    instead of guessing. ``recorded: false`` may still change (the request may be on its way), so the page keeps
    the key and sends the same one again: the key, not this answer, prevents a second request."""
    rec = (await session.execute(select(TagPrintRequest).where(TagPrintRequest.request_key == check_key(key)))
           ).scalar_one_or_none()
    if rec is None:
        return {"recorded": False}
    if rec.user_id != user.id:
        raise RequestKeyReused(KEY_REUSED)
    return {"recorded": True, "request_id": rec.id, "kind": rec.kind, "requested_at": rec.requested_at,
            "label_count": rec.label_count, "config_version": rec.config_version,
            "state": outcomes.state(*await outcomes.records(session, rec.id))}


async def _next_request_id(session: AsyncSession) -> int:
    # Allocated before the insert so the stored response can carry its own request id (the row is
    # append-only and can never be updated). A concurrent request taking the same id fails on the
    # primary key, rolls back and is evaluated again.
    return int((await session.execute(select(func.coalesce(func.max(TagPrintRequest.id), 0)))).scalar_one()) + 1


def _now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0)


def _layout(row: TagPrintConfigVersion) -> dict:
    return {"template": row.config["template"], "physical": row.config["physical"]}


async def _run(session: AsyncSession, key: str, req_hash: str, user: Actor, accept, sig: Signals) -> tuple[dict, bool]:
    """Replay, or accept once; a unique violation (a concurrent duplicate or a concurrent first
    print of the same item) rolls back and evaluates the request again. Any other database error
    (a PostgreSQL deadlock or lock timeout, SQLite "database is locked") rolls the whole request
    back and is re-raised: the app maps lock errors to 503 database_busy, nothing is kept and the
    key stays unused, so the same request may simply be sent again."""
    for _ in range(MAX_ATTEMPTS):
        try:
            generation = await physical.acquire_guard(session, bump=False)   # FIRST statement of the attempt
            done = await _replay(session, key, req_hash, user, sig)
            if done is not None:
                await session.rollback()      # nothing was written; release the guard
                return done, True
            return await accept(generation), False
        except _Replayed as r:
            await session.rollback()          # releases the locks; nothing was written
            return r.response, True
        except AppError:
            await session.rollback()          # a refusal: nothing written, the key stays unused
            raise
        except IntegrityError:
            await session.rollback()          # lost a race on a unique rule: evaluate again
        except DBAPIError:
            await session.rollback()          # deadlock / lock timeout: discard everything, then report
            raise
    raise PrintBusy(BUSY)


# --------------------------------------------------------------------------------------------
# Inventory labels (print and reprint)
# --------------------------------------------------------------------------------------------
async def request_labels(session: AsyncSession, user: User, key: str | None, *, config_version: int,
                         product_ids: list[int], reason: str | None,
                         sig: Signals = Signals()) -> tuple[dict, bool]:
    user = Actor.of(user)
    key = check_key(key)
    ids = _product_ids(product_ids)
    config_version = _version(config_version)
    reason = _reason(reason)
    req_hash = fingerprint({"kind": KIND_LABELS, "config_version": config_version, "product_ids": ids,
                            "reason": reason})

    async def accept(generation: int) -> dict:
        # The guard is held, so readiness and the configuration cannot change until commit.
        ready = await physical.gate(session, config_version=config_version, real_labels=len(ids),
                                    renderer_token=sig.renderer, env=sig.env)
        row, cfg = ready.row, ready.cfg
        purchase_ids = sorted({pid for pid in (await session.execute(
            select(PurchaseItem.purchase_id).join(Product, Product.purchase_item_id == PurchaseItem.id)
            .where(Product.id.in_(ids)))).scalars() if pid})
        existing = sorted((await session.execute(select(Product.id).where(Product.id.in_(ids)))).scalars())
        for pid in purchase_ids:
            await lock_row(session, Purchase, pid, "updated_at")
        for pid in existing:
            await lock_row(session, Product, pid, "updated_at")

        # --- under the locks ---------------------------------------------------------------
        done = await _replay(session, key, req_hash, user, sig)
        if done is not None:
            raise _Replayed(done)
        # An id that did not exist at the first read but does now (created meanwhile) is locked too,
        # so no item is ever checked without its lock. Its purchase is not locked: lock order only.
        late = sorted(set((await session.execute(select(Product.id).where(Product.id.in_(ids)))).scalars())
                      - set(existing))
        for pid in late:
            await lock_row(session, Product, pid, "updated_at")
        products = {p.id: p for p in (await session.execute(
            select(Product).where(Product.id.in_(ids), Product.branch_id == await branches.current_id(session))
            .execution_options(populate_existing=True))).unique().scalars()}
        refused = [{"product_id": pid, "tag_number": products[pid].tag_number if pid in products else None,
                    "reason": why}
                   for pid in ids if (why := labels.refusal(products.get(pid), pid))]
        if refused:
            raise LabelsNotPrintable(
                "Cannot print: " + " ".join(r["reason"] for r in refused) + " Nothing was recorded.",
                details={"labels": refused})
        await outcomes.refuse_open_items(session, ids)

        printed_before = set((await session.execute(
            select(TagPrintLog.product_id).where(TagPrintLog.product_id.in_(ids)).distinct())).scalars())
        action = {pid: ACTION_REPRINT if pid in printed_before else ACTION_PRINT for pid in ids}
        denied = [{"product_id": pid, "tag_number": products[pid].tag_number, "action": action[pid],
                   "missing_permission": NEEDS[action[pid]]}
                  for pid in ids if not _has(user, NEEDS[action[pid]])]
        if denied:
            kinds = sorted({d["action"] for d in denied})
            raise PermissionDeniedError(
                f"You do not have permission to {' or '.join(kinds)}: "
                + ", ".join(d["tag_number"] for d in denied) + ". Nothing was recorded.",
                details={"labels": denied})

        request_id, now = await _next_request_id(session), _now()
        items = []
        for pos, pid in enumerate(ids, start=1):
            p = products[pid]
            items.append({"position": pos, "product_id": pid, "tag_number": p.tag_number,
                          "action": action[pid], **labels.build_label(p, cfg)})
        physical.check_content(ready, items)                           # all or nothing for the batch
        response = {"request_id": request_id, "kind": KIND_LABELS, "requested_at": now.isoformat(),
                    "user_id": user.id, "config_version": row.version, "config_sha256": row.config_sha256,
                    "reason": reason, "test_only": False, "marking": None, "layout": _layout(row), "labels": items,
                    "renderer_version": renderer.LABEL_RENDERER_VERSION,
                    "pilot": ready.p6_required and ready.pilot is not None and not ready.pilot.passed}
        session.add(TagPrintRequest(
            id=request_id, request_key=key, request_hash=req_hash, kind=KIND_LABELS, config_version=row.version,
            config_sha256=row.config_sha256, user_id=user.id, requested_at=now, reason=reason,
            label_count=len(items), response=response))
        await session.flush()
        session.add(physical.link_row(request_id, ready, generation))
        session.add_all([TagPrintLog(request_id=request_id, position=it["position"], product_id=it["product_id"],
                                     tag_number=it["tag_number"], action=it["action"],
                                     printed_values={"values": it["values"], "suppressed": it["suppressed"]})
                         for it in items])
        await session.flush()
        await session.commit()
        return {**response, "replayed": False}

    return await _run(session, key, req_hash, user, accept, sig)


# --------------------------------------------------------------------------------------------
# Test label
# --------------------------------------------------------------------------------------------
async def request_test(session: AsyncSession, user: User, key: str | None, *,
                       config_version: int, sig: Signals = Signals()) -> tuple[dict, bool]:
    user = Actor.of(user)
    key = check_key(key)
    config_version = _version(config_version)
    req_hash = fingerprint({"kind": KIND_TEST, "config_version": config_version})

    async def accept(generation: int) -> dict:
        ready = await physical.gate(session, config_version=config_version, real_labels=0,
                                    renderer_token=sig.renderer, env=sig.env)
        row, cfg = ready.row, ready.cfg
        await outcomes.refuse_open_test(session)
        clash = (await session.execute(select(Product.id).where(
            func.lower(func.trim(Product.tag_number)) == labels.TEST_LABEL_ID.lower()).limit(1))).first()
        if clash is not None:
            raise TestIdentifierInUse(
                f"An inventory item carries the Tag Number '{labels.TEST_LABEL_ID}', so a test label could be "
                "mistaken for it. No test label was recorded.")
        request_id, now = await _next_request_id(session), _now()
        label = {"position": 1, "product_id": None, "tag_number": labels.TEST_LABEL_ID, "action": ACTION_TEST,
                 **labels.build_test_label(cfg)}
        physical.check_content(ready, [label])
        response = {"request_id": request_id, "kind": KIND_TEST, "requested_at": now.isoformat(),
                    "user_id": user.id, "config_version": row.version, "config_sha256": row.config_sha256,
                    "reason": None, "test_only": True, "marking": labels.TEST_MARKING,
                    "layout": _layout(row), "labels": [label], "renderer_version": renderer.LABEL_RENDERER_VERSION}
        session.add(TagPrintRequest(
            id=request_id, request_key=key, request_hash=req_hash, kind=KIND_TEST, config_version=row.version,
            config_sha256=row.config_sha256, user_id=user.id, requested_at=now, reason=None, label_count=1,
            response=response))
        await session.flush()
        session.add(physical.link_row(request_id, ready, generation))
        await session.flush()
        await session.commit()
        return {**response, "replayed": False}

    return await _run(session, key, req_hash, user, accept, sig)


# --------------------------------------------------------------------------------------------
# Read-only: layout and candidates for the print page; the item preview
# --------------------------------------------------------------------------------------------
async def layout(session: AsyncSession) -> dict:
    """The saved layout for the print page (read-only, advisory: the gate decides on each request)."""
    r = await physical.evaluate(session)
    if not r.configured:
        raise NotConfigured(NOT_CONFIGURED, details={"current_version": r.config_version,
                                                     "reason": r.not_configured_reason, "missing_fields": r.missing})
    row = r.row
    return {"version": row.version, "saved_at": row.saved_at, "config_sha256": row.config_sha256,
            "shop": row.config["shop"], **_layout(row), "config_schema": row.config_schema,
            "renderer_version": renderer.LABEL_RENDERER_VERSION, "readiness_state": r.state,
            "derived": r.derived.out() if r.derived else None}


async def candidates(session: AsyncSession, product_ids: list[int], tag_number: str | None) -> dict:
    """Advisory only: whether each item could be printed now and whether it would be a print or a
    reprint. The server decides again when the request is sent."""
    ids = list(dict.fromkeys(product_ids))
    if tag_number is not None and tag_number.strip():
        ids.append((await inventory.get_by_tag(session, tag_number)).id)   # the existing exact lookup
        ids = list(dict.fromkeys(ids))
    if not 1 <= len(ids) <= MAX_LABELS:
        msg = f"Give between 1 and {MAX_LABELS} items."
        raise ValidationError(msg, details={"field_errors": {"product_ids": msg}})
    products = {p.id: p for p in (await session.execute(select(Product).where(
        Product.id.in_(ids), Product.branch_id.in_(await branches.own(session))))).unique().scalars()}
    last = dict((await session.execute(
        select(TagPrintLog.product_id, func.max(TagPrintRequest.requested_at))
        .join(TagPrintRequest, TagPrintRequest.id == TagPrintLog.request_id)
        .where(TagPrintLog.product_id.in_(ids)).group_by(TagPrintLog.product_id))).all())
    row = await service.latest_row(session)
    items = []
    for pid in ids:
        p = products.get(pid)
        why = labels.refusal(p, pid)
        items.append({"product_id": pid, "tag_number": p.tag_number if p else None, "printable": why is None,
                      "reason": why, "would_be": ACTION_REPRINT if pid in last else ACTION_PRINT,
                      "last_requested_at": last.get(pid)})
    return {"config_version": row.version if row else 0, "items": items}


class AmbiguousTagNumber(ValidationError):
    code = "tag_number_ambiguous"


async def _preview_item_by_tag(session: AsyncSession, tag_number: str) -> Product:
    """The preview's own Tag Number lookup: Find the Asset's matching rule (the stored Tag Number,
    any format, letter case and surrounding spaces ignored) over EVERY record, soft-deleted ones
    included, so a deleted item's labels can still be inspected. Find the Asset itself
    (``inventory.get_by_tag``) and every other lookup are unchanged.

    Stored Tag Numbers are unique as typed, so only records differing in letter case can match
    together; then the one stored exactly as entered wins, otherwise the caller must use the id."""
    wanted = tag_number.strip()
    found = (await session.execute(
        select(Product).where(func.lower(Product.tag_number) == wanted.lower(), Product.branch_id.in_(await branches.own(session)))
        .order_by(Product.id)
    )).unique().scalars().all()
    if not found:
        # As Find the Asset: an 8-digit number with a wrong check digit is reported as mistyped.
        raise NotFoundError(numbering.lookup_miss_message(
            tag_number, f"No inventory item found for Tag '{tag_number}'"))
    if len(found) == 1:
        return found[0]
    exact = [p for p in found if p.tag_number == wanted]
    if len(exact) == 1:
        return exact[0]
    msg = (f"Several inventory items carry the Tag Number '{wanted}' in different letter cases. "
           "Enter it exactly as stored, or preview by item id.")
    raise AmbiguousTagNumber(msg, details={"field_errors": {"tag_number": msg},
                                           "product_ids": [p.id for p in found]})


async def preview(session: AsyncSession, product_id: int | None, tag_number: str | None) -> dict:
    """Read-only label data of ONE inventory item (P4a), for the configuration page's preview.

    Exactly one of ``product_id`` / ``tag_number`` (``_preview_item_by_tag``: Find the Asset's
    exact-match rule, soft-deleted items included). Sold, voided, reversed and deleted items are
    shown too, marked not printable. The values come from the same mapping as a print request
    (``labels.item_values`` / ``labels.build_label``) with the current saved configuration (version 0
    = the approved defaults). Nothing is written: no request, no history, no key, no item change."""
    given_tag = tag_number is not None
    if (product_id is None) == (not given_tag) or (given_tag and not tag_number.strip()):
        msg = "Give exactly one of product_id or tag_number."
        raise ValidationError(msg, details={"field_errors": {"product_id": msg, "tag_number": msg}})
    if given_tag:
        p = await _preview_item_by_tag(session, tag_number)
    else:
        p = await branches.known(session, (await session.execute(select(Product).where(Product.id == product_id)))
                                 .unique().scalar_one_or_none())
        if p is None:
            raise NotFoundError(f"Inventory item {product_id} does not exist.")
    cur = await service.current(session)
    why = labels.refusal(p, p.id)
    return {"product_id": p.id, "tag_number": p.tag_number, "status": labels.current_status(p),
            "printable": why is None, "reason": why, "config_version": cur.version,
            "fields": {k: {"value": v, "reason": r} for k, (v, r) in labels.item_values(p, cur.config).items()},
            "label": labels.build_label(p, cur.config)}


# --------------------------------------------------------------------------------------------
# History (never filtered by the items' current stock status)
# --------------------------------------------------------------------------------------------
def _day_bounds(date_from: dt.date | None, date_to: dt.date | None):
    tz = business_tz()
    lo = dt.datetime.combine(date_from, dt.time.min, tz).astimezone(dt.timezone.utc) if date_from else None
    hi = (dt.datetime.combine(date_to + dt.timedelta(days=1), dt.time.min, tz).astimezone(dt.timezone.utc)
          if date_to else None)
    return lo, hi


def _time_filters(col, date_from, date_to) -> list:
    lo, hi = _day_bounds(date_from, date_to)
    return [c for c in ((col >= lo) if lo else None, (col < hi) if hi else None) if c is not None]


async def _shown_items(session: AsyncSession):
    """The pieces that are now in the branches shown."""
    return select(Product.id).where(await branches.shown(session, Product.branch_id))


async def list_requests(session: AsyncSession, *, page: int, page_size: int, kind: str | None,
                        user_id: int | None, date_from: dt.date | None, date_to: dt.date | None) -> tuple[list, int]:
    items = await _shown_items(session)
    where = [*_time_filters(TagPrintRequest.requested_at, date_from, date_to),            # a test label has no item
             or_(TagPrintRequest.kind == KIND_TEST, TagPrintRequest.id.in_(select(TagPrintLog.request_id).where(
                 TagPrintLog.product_id.in_(items))))]
    if kind:
        where.append(TagPrintRequest.kind == kind)
    if user_id:
        where.append(TagPrintRequest.user_id == user_id)
    total = (await session.execute(select(func.count()).select_from(TagPrintRequest).where(*where))).scalar_one()
    counts = (select(TagPrintLog.request_id,
                     func.sum(case((TagPrintLog.action == ACTION_PRINT, 1), else_=0)).label("prints"),
                     func.sum(case((TagPrintLog.action == ACTION_REPRINT, 1), else_=0)).label("reprints"))
              .group_by(TagPrintLog.request_id).subquery())
    rows = (await session.execute(
        select(TagPrintRequest, counts.c.prints, counts.c.reprints)
        .outerjoin(counts, counts.c.request_id == TagPrintRequest.id).where(*where)
        .order_by(TagPrintRequest.id.desc()).offset((page - 1) * page_size).limit(page_size))).all()
    names = await service.user_names(session, {r[0].user_id for r in rows})
    items = [{"request_id": r.id, "kind": r.kind, "requested_at": r.requested_at, "user_id": r.user_id,
              "user_name": names.get(r.user_id), "config_version": r.config_version, "reason": r.reason,
              "label_count": r.label_count, "print_count": int(p or 0), "reprint_count": int(rp or 0)}
             for r, p, rp in rows]
    return items, int(total)


async def get_request(session: AsyncSession, request_id: int) -> dict:
    r = await session.get(TagPrintRequest, request_id)
    if r is None:
        raise NotFoundError(f"Print request {request_id} does not exist.")
    names = await service.user_names(session, {r.user_id})
    handed_over, outcome = await outcomes.records(session, r.id)
    if r.kind == KIND_TEST:
        items = [{**lb, "current_status": None} for lb in r.response["labels"]]
    else:
        logs = (await session.execute(select(TagPrintLog).where(TagPrintLog.request_id == r.id)
                                      .order_by(TagPrintLog.position))).scalars().all()
        products = {p.id: p for p in (await session.execute(
            select(Product).where(Product.id.in_([lg.product_id for lg in logs])))).unique().scalars()}
        items = [{"position": lg.position, "product_id": lg.product_id, "tag_number": lg.tag_number,
                  "action": lg.action, "values": lg.printed_values["values"],
                  "suppressed": lg.printed_values["suppressed"],
                  "current_status": labels.current_status(products.get(lg.product_id))} for lg in logs]
    return {"request_id": r.id, "kind": r.kind, "requested_at": r.requested_at, "user_id": r.user_id,
            "user_name": names.get(r.user_id), "config_version": r.config_version, "config_sha256": r.config_sha256,
            "reason": r.reason, "label_count": r.label_count, "test_only": r.kind == KIND_TEST,
            "layout": r.response["layout"], "labels": items, "state": outcomes.state(handed_over, outcome),
            "handed_over_at": handed_over.handed_over_at if handed_over else None, "outcome": outcomes.outcome_out(outcome)}


async def list_log(session: AsyncSession, *, page: int, page_size: int, tag_number: str | None,
                   product_id: int | None, user_id: int | None, action: str | None,
                   date_from: dt.date | None, date_to: dt.date | None) -> tuple[list, int]:
    where = [*_time_filters(TagPrintRequest.requested_at, date_from, date_to), TagPrintLog.product_id.in_(await _shown_items(session))]
    if tag_number and tag_number.strip():
        where.append(func.lower(TagPrintLog.tag_number) == tag_number.strip().lower())   # as Find the Asset
    if product_id:
        where.append(TagPrintLog.product_id == product_id)
    if user_id:
        where.append(TagPrintRequest.user_id == user_id)
    if action:
        where.append(TagPrintLog.action == action)
    base = select(TagPrintLog, TagPrintRequest).join(TagPrintRequest, TagPrintRequest.id == TagPrintLog.request_id)
    total = (await session.execute(
        select(func.count()).select_from(TagPrintLog)
        .join(TagPrintRequest, TagPrintRequest.id == TagPrintLog.request_id).where(*where))).scalar_one()
    rows = (await session.execute(base.where(*where).order_by(TagPrintLog.id.desc())
                                  .offset((page - 1) * page_size).limit(page_size))).all()
    names = await service.user_names(session, {r.user_id for _, r in rows})
    products = {p.id: p for p in (await session.execute(
        select(Product).where(Product.id.in_({lg.product_id for lg, _ in rows})))).unique().scalars()}
    items = [{"log_id": lg.id, "request_id": r.id, "requested_at": r.requested_at, "user_id": r.user_id,
              "user_name": names.get(r.user_id), "action": lg.action, "position": lg.position,
              "product_id": lg.product_id, "tag_number": lg.tag_number, "config_version": r.config_version,
              "reason": r.reason, "values": lg.printed_values["values"],
              "suppressed": lg.printed_values["suppressed"],
              "current_status": labels.current_status(products.get(lg.product_id))} for lg, r in rows]
    return items, int(total)


# --------------------------------------------------------------------------------------------
# Tag Print Preview (P5): read-only preparation of one batch for the shared preview screen
# --------------------------------------------------------------------------------------------
def _readiness_brief(r: physical.Readiness) -> dict:
    return {"state": r.state, "configured": r.configured, "not_configured_reason": r.not_configured_reason,
            "missing_fields": r.missing, "blockers": r.blockers, "layout_issues": r.layout_issues,
            "test_only_allowed": r.state in (physical.TEST_ONLY_ALLOWED, physical.REAL_PRINT_ALLOWED),
            "real_print_allowed": r.real_print_allowed, "p6_required": r.p6_required,
            "pilot": r.pilot.out() if r.pilot and r.p6_required else None,
            "acceptance_scope": r.acceptance.scope if r.acceptance else None}


def _snapshot(r: physical.Readiness) -> dict:
    """The saved configuration version the preview renders: an immutable stored row."""
    row = r.row
    return {"config_version": row.version, "config_sha256": row.config_sha256, "saved_at": row.saved_at,
            "config_schema": row.config_schema, "shop": row.config["shop"], **_layout(row),
            "derived": r.derived.out() if r.derived else None, "positions": _positions(r)}


def _positions(r: physical.Readiness) -> dict:
    from app.modules.tag_print import slots
    return slots.out(r.derived)


def _fit(r: physical.Readiness, label: dict | None) -> list[dict] | None:
    """Advisory content fit of the REPRESENTATIVE label only (None: cannot be evaluated). It says
    nothing about the other labels of the batch: the server checks every one on Print."""
    if label is None or r.cfg is None or r.derived is None:
        return None
    return renderer.content_fit(r.cfg, r.derived, [label])


async def prepare_labels(session: AsyncSession, product_ids: list[int]) -> dict:
    """Everything the Tag Print Preview needs for an inventory batch, from the latest SAVED
    configuration version. Writes nothing: no request, no history row, no key, no item change.

    The representative label is the first selected item that is printable now (selection order);
    the others are listed with their advisory classification. On Print the server rebuilds and
    checks EVERY label again under the guard (``request_labels``)."""
    ids = _product_ids(product_ids)
    r = await physical.evaluate(session)
    if r.row is None:
        raise NotConfigured(NOT_CONFIGURED, details={"current_version": 0, "reason": "no_configuration"})
    cfg = r.cfg or catalog.parse(r.row.config)
    cand = await candidates(session, ids, None)
    items = cand["items"]
    rep = None
    for it in items:
        if it["printable"]:
            p = (await session.execute(select(Product).where(Product.id == it["product_id"]))).unique().scalar_one()
            rep = {"position": ids.index(it["product_id"]) + 1, "product_id": p.id, "tag_number": p.tag_number,
                   "action": it["would_be"], **labels.build_label(p, cfg)}
            break
    return {"kind": KIND_LABELS, **_snapshot(r), "readiness": _readiness_brief(r), "renderer": renderer.manifest_out(),
            "marking": None, "items": items, "selected_count": len(items),
            "printable_count": sum(1 for it in items if it["printable"]),
            "representative": rep, "representative_fit": _fit(r, rep)}


async def prepare_test(session: AsyncSession) -> dict:
    """The TEST ONLY label of the latest saved version, for the preview. Writes nothing."""
    r = await physical.evaluate(session)
    if r.row is None:
        raise NotConfigured(NOT_CONFIGURED, details={"current_version": 0, "reason": "no_configuration"})
    cfg = r.cfg or catalog.parse(r.row.config)
    rep = {"position": 1, "product_id": None, "tag_number": labels.TEST_LABEL_ID, "action": ACTION_TEST,
           **labels.build_test_label(cfg)}
    return {"kind": KIND_TEST, **_snapshot(r), "readiness": _readiness_brief(r), "renderer": renderer.manifest_out(),
            "marking": labels.TEST_MARKING, "items": [], "selected_count": 1, "printable_count": 1,
            "representative": rep, "representative_fit": _fit(r, rep)}
