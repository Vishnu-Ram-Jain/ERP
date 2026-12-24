import { useEffect, useState } from "react";
import type { Invoice, PrintSettings } from "@/features/sales/api";
import { InvoiceSheet } from "@/features/sales/InvoiceSheet";
import { pageCss } from "@/features/sales/invoiceFormat";
import { fitClosing } from "@/features/sales/invoicePaging";

/** What POST /api/whatsapp/render returns: the bill's invoice as Print shows it to the requesting employee. */
interface RenderPayload {
  invoice: Invoice; settings: PrintSettings; settings_version: number; logo: string | null; coupon: string | null;
  /** The digital copy's heading artwork and watermark (owner 2026-12-24): data URIs or null. */
  heading_artwork?: string | null; watermark?: string | null;
}

declare global {
  interface Window { __SILVIX_RENDER_TICKET__?: string }
}

const RENDER_URL = `${import.meta.env.VITE_API_BASE_URL ?? "/api"}/whatsapp/render`;

/** The ticket is read once and removed from the page; it is sent only in a header, never in a URL. */
let request: Promise<RenderPayload> | null = null;
function load(): Promise<RenderPayload> {
  if (!request) {
    const ticket = window.__SILVIX_RENDER_TICKET__;
    delete window.__SILVIX_RENDER_TICKET__;
    request = typeof ticket === "string" && ticket
      ? fetch(RENDER_URL, { method: "POST", headers: { "X-Render-Ticket": ticket }, credentials: "omit", cache: "no-store",
          referrerPolicy: "no-referrer" }).then((r) => (r.ok ? r.json() : Promise.reject(new Error(String(r.status)))))
      : Promise.reject(new Error("no ticket"));
  }
  return request;
}

const mark = (state: "ready" | "error") => { document.body.dataset.renderState = state; };

/**
 * /render/invoice: printed to a PDF by the server's headless browser (WhatsApp, D1). Outside the signed-in layout: it
 * uses no sign-in and shows nothing without a ticket. The digital copy of Print (SalePrintPage, "Digital Copy (PDF)"):
 * the same `InvoiceSheet`, A4, with the branding, watermark, contact footer and Terms page (owner 2026-12-24).
 * It marks `body[data-render-state]` "ready" once the invoice, its fonts and its logo are drawn, or "error".
 */
export function InvoiceRenderPage() {
  const [data, setData] = useState<RenderPayload | null>(null);
  useEffect(() => {
    load().then(setData, () => mark("error"));
  }, []);
  useEffect(() => {
    if (!data) return;
    document.title = `Invoice ${data.invoice.bill_no}`;
    const images = Array.from(document.images).map((img) => img.decode().catch(() => undefined));
    Promise.all([document.fonts.ready, ...images]).then(() => requestAnimationFrame(() => {
      fitClosing(document);
      mark("ready");
    }));
  }, [data]);
  if (!data) return null;
  return (
    <>
      <style>{`${pageCss("digital", data.settings.physical)} html, body { background: #fff !important; margin: 0; }`}</style>
      <InvoiceSheet invoice={data.invoice} settings={data.settings} mode="digital" coupon={data.coupon ?? undefined}
        images={{ logo: data.logo, heading: data.heading_artwork, watermark: data.watermark }} />
    </>
  );
}
