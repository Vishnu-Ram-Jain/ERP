/** The shop's branding on receipts and vouchers (owner 2026-12-22): the name, address and GSTIN of the Bill Print
 *  Configuration and the logo printed on every invoice, read from the read-only shop header (any signed-in user; no
 *  other print setting). */
import { useQuery } from "@tanstack/react-query";
import { api } from "@/core/api";
import { loadShopHeader } from "@/core/printWindow";

export function useShopBranding() {
  const shop = useQuery({ queryKey: ["shop-header"], queryFn: loadShopHeader, staleTime: 10 * 60_000 });
  const hasLogo = Boolean(shop.data?.has_logo);
  const logo = useQuery({
    queryKey: ["shop-logo"], enabled: hasLogo, staleTime: Infinity, retry: false,
    queryFn: async () => URL.createObjectURL((await api.get<Blob>("/reports/shop-header/logo", { responseType: "blob" })).data),
  });
  return { shop: shop.data ?? null, logoUrl: logo.data ?? null, loading: shop.isLoading || (hasLogo && logo.isLoading) };
}
