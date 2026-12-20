/**
 * Opens the printed document of a report or list (owner 2026-12-20) in a new window, with the shop
 * header read once per session. The layout itself is core/printDocument.ts (pure, unit-tested).
 */
import { api } from "@/core/api";
import { type PrintDoc, type ShopHeader, printedAt, reportHtml } from "@/core/printDocument";

let shopPromise: Promise<ShopHeader | null> | null = null;

/** The shop header, read once per session (null if it cannot be read: the document still prints). */
export function loadShopHeader(): Promise<ShopHeader | null> {
  if (!shopPromise) {
    shopPromise = api.get<ShopHeader>("/reports/shop-header")
      .then((r) => r.data)
      .catch(() => {
        shopPromise = null;
        return null;
      });
  }
  return shopPromise;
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
      const shop = await loadShopHeader();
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
