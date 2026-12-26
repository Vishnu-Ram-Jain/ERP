"""Place of supply and tax type of a bill (GST Phase 1B, owner decision 14). Mirrored by
``frontend/src/features/gst/supplyRules.ts``."""
from dataclasses import dataclass

COLLECTED, DELIVERED, COURIER = "collected", "delivered", "courier"
INTRA, INTER = "intra", "inter"
# The rule saved with the bill and its invoice.
COUNTER, COUNTER_OTHER_STATE, BY_DELIVERY = "counter", "counter_other_state", "delivered"
REGISTERED, SERVICE, DEALER = "registered", "service", "dealer"


@dataclass(frozen=True)
class Supply:
    supply: str
    rule: str
    place: str                 # State code


def suggest(shop: str, *, gstin: str = "", buyer_state: str | None = None, delivery_mode: str = COLLECTED,
            delivery_state: str | None = None, repair: bool = False) -> Supply:
    """The tax type a bill should have. A registered buyer's State is the one of its GSTIN; goods the shop delivers
    follow the delivery State; a counter sale is local even when the customer lives in another State."""
    if repair:
        place, rule = (gstin[:2] if gstin else buyer_state) or shop, SERVICE
    elif gstin:
        place, rule = gstin[:2], REGISTERED
    elif delivery_mode in (DELIVERED, COURIER):
        place, rule = delivery_state or shop, BY_DELIVERY
    else:
        place = shop
        rule = COUNTER_OTHER_STATE if buyer_state and buyer_state != shop else COUNTER
    return Supply(INTRA if place == shop else INTER, rule, place)


def place_of(supply: str, shop: str, *, gstin: str = "", buyer_state: str | None = None,
             delivery_state: str | None = None) -> str | None:
    """The place of supply of a bill whose tax type is already decided. None when an other-State bill names no State."""
    if supply == INTRA:
        return shop
    return next((s for s in (gstin[:2], delivery_state, buyer_state) if s and s != shop), None)
