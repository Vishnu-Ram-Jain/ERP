/** Place of supply and tax type of a bill (GST Phase 1B, owner decision 14). The same rule as the server's
 *  ``app/modules/gst/supply.py``: here it fills the tax type in; the server checks it again. */
export type DeliveryMode = "collected" | "delivered" | "courier";
export type SupplyType = "intra" | "inter";

export const DELIVERY_MODES: { value: DeliveryMode; label: string }[] = [
  { value: "collected", label: "Collected" }, { value: "delivered", label: "Delivered by us" }, { value: "courier", label: "Courier" },
];
export const SUPPLY_LABEL: Record<SupplyType, string> = { intra: "CGST + SGST", inter: "IGST" };

export function suggestSupply(shop: string, x: {
  gstin?: string; buyerState?: string | null; deliveryMode?: DeliveryMode; deliveryState?: string | null; repair?: boolean;
}): { supply: SupplyType; rule: string; place: string } {
  const gstState = x.gstin ? x.gstin.slice(0, 2) : "";
  let place = shop;
  let rule = "counter";
  if (x.repair) { place = gstState || x.buyerState || shop; rule = "service"; }
  else if (x.gstin) { place = gstState; rule = "registered"; }
  else if (x.deliveryMode && x.deliveryMode !== "collected") { place = x.deliveryState || shop; rule = "delivered"; }
  else if (x.buyerState && x.buyerState !== shop) rule = "counter_other_state";
  return { supply: place === shop ? "intra" : "inter", rule, place };
}
