/** The PDF printer row of Settings -> WhatsApp Integration (backend: whatsapp/preflight.py). */

/** GET /whatsapp/settings `pdf_printer` and POST /whatsapp/settings/pdf-check: this API process's PDF printer. */
export interface PdfPrinter {
  state: "not_checked" | "ok" | "failed"; checked_at: string | null; pages: number | null; size_bytes: number | null;
  duration_ms: number | null; message: string; package_installed: boolean;
}

export interface PdfPrinterView { tag: string; color: "green" | "red" | "default"; detail: string }

const NO_PACKAGE = "The Playwright package is not installed for this API: install it, then restart the API.";

/** The tag and the line under it. A package the API cannot import wins: no check can work until it is installed. */
export function pdfPrinterView(p: PdfPrinter, when: (iso: string) => string): PdfPrinterView {
  if (!p.package_installed) return { tag: "Not installed", color: "red", detail: NO_PACKAGE };
  const at = p.checked_at ? ` Checked ${when(p.checked_at)}.` : "";
  if (p.state === "ok") {
    const size = p.size_bytes != null ? `, ${Math.max(1, Math.round(p.size_bytes / 1024))} KB` : "";
    const took = p.duration_ms != null ? `, ${(p.duration_ms / 1000).toFixed(1)} s` : "";
    return { tag: "Works", color: "green", detail: `${p.message}${at.slice(0, -1)}${size}${took}.` };
  }
  if (p.state === "failed") return { tag: "Failed", color: "red", detail: `${p.message}${at}` };
  return { tag: "Not checked", color: "default", detail: p.message };
}
