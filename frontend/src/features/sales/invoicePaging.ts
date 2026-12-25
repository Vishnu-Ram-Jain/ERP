/**
 * The closing block of the A4 invoice (amount in words, payments, totals, signatures, Place of Supply) ends at the
 * bottom of the last invoice page, just above the footer (owner 2026-12-24). CSS cannot place a block at the bottom of
 * the last printed page, so the pages are counted here first and the block is anchored to the end of the last one.
 * The block's height stays reserved in the flow, so it never covers an item, even if a printer breaks pages elsewhere.
 */

/** A part of the invoice that is not split: the space above it, its height, and the table heading repeated above it
 *  when it starts a page. */
export interface FlowUnit { gap: number; height: number; head?: number }

/** How many pages the parts and the closing block take. The closing block is never split. */
export function pagesNeeded(units: FlowUnit[], closing: number, pageHeight: number): number {
  let pages = 1;
  let y = 0;
  const spill = () => { while (y > pageHeight) { pages += 1; y -= pageHeight; } };
  for (const u of units) {
    if (y > 0 && y + u.gap + u.height > pageHeight) {
      pages += 1;
      y = (u.head ?? 0) + u.height;
    } else y += u.gap + u.height;
    spill();
  }
  if (y > 0 && y + closing > pageHeight) pages += 1;
  return pages;
}

const PAGE_WIDTH_MM = 210;
/** Counting uses slightly less than the page, so a printer's rounding cannot push the block over the page's end; the
 *  anchored block then ends 1 mm above it, so no empty page follows. */
const COUNT_MARGIN_MM = 1.5;
const END_MARGIN_MM = 1;

/** Anchors the closing block of a drawn InvoiceSheet. Measures only; safe to repeat (images, fonts, settings change). */
export function fitClosing(root: ParentNode | null): void {
  const page = root?.querySelector<HTMLElement>(".inv-page");
  const body = page?.querySelector<HTMLElement>(".inv-body");
  const closing = body?.querySelector<HTMLElement>(".inv-closing");
  const space = body?.querySelector<HTMLElement>(".inv-closing-space");
  if (!page || !body || !closing || !space) return;
  const perMm = page.getBoundingClientRect().width / PAGE_WIDTH_MM;
  const pageMm = Number(body.dataset.pageMm);
  if (!perMm || !pageMm) return;
  const units: FlowUnit[] = [];
  let bottom = body.getBoundingClientRect().top;
  const add = (top: number, end: number, head = 0) => {
    units.push({ gap: (top - bottom) / perMm, height: (end - top) / perMm, head: head / perMm });
    bottom = end;
  };
  for (const el of Array.from(body.children)) {
    if (el === closing || el === space || el.classList.contains("inv-stamp")) continue;
    const box = el.getBoundingClientRect();
    if (el instanceof HTMLTableElement && el.tHead && el.tBodies[0]?.rows.length) {
      const head = el.tHead.getBoundingClientRect().height;
      Array.from(el.tBodies[0].rows).forEach((row, i) => {
        const r = row.getBoundingClientRect();
        add(i ? r.top : box.top, r.bottom, i ? head : 0);
      });
    } else add(box.top, box.bottom);
  }
  const closingMm = closing.getBoundingClientRect().height / perMm;
  const pages = pagesNeeded(units, closingMm, pageMm - COUNT_MARGIN_MM);
  space.style.height = `${closingMm.toFixed(2)}mm`;
  body.style.minHeight = `${pages * pageMm - END_MARGIN_MM}mm`;
  body.dataset.fitted = String(pages);
}
