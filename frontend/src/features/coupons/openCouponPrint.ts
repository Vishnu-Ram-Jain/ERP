/** Every coupon print opens in a new tab, like the bill and tag previews; the page it came from stays as it is. */
export function openCouponPrint(lotId: number, what: { quantity: number } | { couponIds: number[] }): void {
  const query = "quantity" in what ? `quantity=${what.quantity}` : `coupons=${what.couponIds.join(",")}`;
  window.open(`/utility/coupons/lots/${lotId}/print?${query}`, "_blank");
}

export const openPrintRequest = (id: number) => window.open(`/utility/coupons/print/${id}`, "_blank");
