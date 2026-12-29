"""GSTIN, State code and GST registration type of a customer or dealer (GST Phase 1A).

A new or changed GSTIN must be correct down to its check character. A value that is not being changed never blocks a
save, and a field the request does not send keeps what is stored.
"""
from app.common import gstin as rules
from app.common.gst_states import STATES, code_of
from app.common.references import raise_field_errors

REG_TYPES = ("unregistered", "regular", "composition")


def apply(row, data, *, gstin_field: str, is_new: bool, type_needs_gstin: bool) -> dict:
    """Set the three fields on ``row``; returns ``{"before": ..., "after": ...}`` for the audit, or ``{}`` when nothing
    changed. ``row`` still holds its stored values; the State name (``state``) may be the new one in ``data``."""
    names = (gstin_field, "state_code", "gst_reg_type")
    before = {n: None if is_new else getattr(row, n) for n in names}
    sent = data.model_fields_set
    errors: dict[str, str] = {}

    stored = before[gstin_field] or ""
    gstin = getattr(data, gstin_field) if is_new or gstin_field in sent else stored
    if rules.normalise(gstin) == rules.normalise(stored):
        gstin = stored
    elif why := rules.problem(gstin):
        errors[gstin_field] = f"{why}."
    else:
        gstin = rules.normalise(gstin)
    # Only a correct number says anything about the State; an old free text does not.
    gstin_state = gstin[:2] if gstin and rules.problem(gstin) is None else None

    state = (data.state_code or None) if "state_code" in sent else before["state_code"]
    if state is None and (is_new or data.state != row.state):
        state = code_of(data.state)                       # the State's name as it was typed, when it is one
    if state is not None and state not in STATES:
        errors["state_code"] = "Choose a State from the list."
    elif gstin_state:
        if "state_code" in sent and data.state_code and data.state_code != gstin_state:
            errors["state_code"] = f"The GSTIN belongs to {STATES[gstin_state]}; the State must be the same."
        state = gstin_state

    kind = (data.gst_reg_type or None) if "gst_reg_type" in sent else before["gst_reg_type"]
    if kind is not None and kind not in REG_TYPES:
        errors["gst_reg_type"] = "Choose Unregistered, Regular or Composition."
    elif kind == "unregistered" and gstin:
        errors["gst_reg_type"] = "An unregistered party has no GSTIN: clear the GSTIN or choose another registration type."
    elif kind in ("regular", "composition") and not gstin and type_needs_gstin:
        errors["gst_reg_type"] = "Enter the GSTIN of a registered customer, or clear the registration type."
    raise_field_errors(errors, "Check the GST details: ")

    after = {gstin_field: gstin, "state_code": state, "gst_reg_type": kind}
    for n, v in after.items():
        setattr(row, n, v)
    changed = {n for n in names if (before[n] or "") != (after[n] or "")}
    return {"before": {n: before[n] for n in names if n in changed}, "after": {n: after[n] for n in names if n in changed}} if changed else {}
