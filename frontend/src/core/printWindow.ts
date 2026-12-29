/**
 * Opens the printed document of a report or list (owner 2026-12-20) in a new window, with the shop
 * header read once per session. The layout itself is core/printDocument.ts (pure, unit-tested).
 */
import { api } from "@/core/api";
import { requestBranch } from "@/core/branch";
import { type PrintDoc, type ShopHeader, printedAt, reportHtml } from "@/core/printDocument";

/** By branch: each prints its own address. */
const shopPromises = new Map<string, Promise<ShopHeader | null>>();
let logoPromise: Promise<string | null> | null = null;

/** The shop header, read once per session (null if it cannot be read: the document still prints). */
export function loadShopHeader(): Promise<ShopHeader | null> {
  const branch = requestBranch();
  let shop = shopPromises.get(branch);
  if (!shop) {
    shop = api.get<ShopHeader>("/reports/shop-header")
      .then((r) => ({ ...r.data, logo: null }))
      .catch(() => {
        shopPromises.delete(branch);
        return null;
      });
    shopPromises.set(branch, shop);
  }
  return shop;
}

/** Read the shop header again (its GSTIN changed in Settings → GST, or the address of a branch). */
export function forgetShopHeader(): void {
  shopPromises.clear();
}

/** The invoice logo as a data: URL for printed documents (owner 2026-12-22), read once per session;
 *  null when the shop prints no logo or it cannot be read (the document still prints). */
function loadShopLogo(shop: ShopHeader | null): Promise<string | null> {
  if (!shop?.has_logo) return Promise.resolve(null);
  if (!logoPromise) {
    logoPromise = api.get<Blob>("/reports/shop-header/logo", { responseType: "blob" })
      .then((r) => new Promise<string | null>((resolve) => {
        const reader = new FileReader();
        reader.onload = () => resolve(typeof reader.result === "string" ? reader.result : null);
        reader.onerror = () => resolve(null);
        reader.readAsDataURL(r.data);
      }))
      .catch(() => {
        logoPromise = null;
        return null;
      });
  }
  return logoPromise;
}

/** The shop header with its logo, for a printed document. */
export async function loadPrintShop(): Promise<ShopHeader | null> {
  const shop = await loadShopHeader();
  return shop ? { ...shop, logo: await loadShopLogo(shop) } : null;
}

/**
 * Open the document in a new window and start printing. The window is opened at once (inside the
 * click, so it is not blocked as a pop-up); the rows may come later. "pdf" only changes the hint.
 */
export function openPrintWindow(mode: "print" | "pdf" = "print") {
  const w = window.open("", "_blank");
  if (w) {
    w.document.write(`<p style="font-family:Arial;padding:16px;color:#555">Preparing the ${mode === "pdf" ? "PDF" : "print"}…</p>`);
  }
  return {
    window: w,
    async show(doc: PrintDoc | ((shop: ShopHeader | null, at: string) => string)) {
      if (!w) return false;
      const shop = await loadPrintShop();
      w.document.open();
      w.document.write(typeof doc === "function" ? doc(shop, printedAt()) : reportHtml(doc, shop, printedAt()));
      w.document.close();
      w.focus();
      // Let the layout settle before the dialog (choose "Save as PDF" as the printer for a PDF).
      setTimeout(() => w.print(), 250);
      return true;
    },
    close() {
      w?.close();
    },
  };
}
