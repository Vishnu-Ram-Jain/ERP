/** The PDF printer row of WhatsApp Settings (backend: whatsapp/preflight.py, tests/test_whatsapp_pdf_check.py). */
import assert from "node:assert/strict";
import { test } from "node:test";
import { type PdfPrinter, pdfPrinterView } from "../src/features/whatsapp/pdfCheckRules.ts";

const when = (iso: string) => `[${iso}]`;
const base: PdfPrinter = {
  state: "not_checked", checked_at: null, pages: null, size_bytes: null, duration_ms: null,
  message: "Not checked since the API started.", package_installed: true,
};

test("before a check in this API process", () => {
  assert.deepEqual(pdfPrinterView(base, when),
    { tag: "Not checked", color: "default", detail: "Not checked since the API started." });
});

test("a passed check shows what was printed, when, the size and the time it took", () => {
  const ok = { ...base, state: "ok" as const, checked_at: "T", pages: 2, size_bytes: 81_000, duration_ms: 2_345,
    message: "A sample invoice was printed to a PDF (2 pages)." };
  assert.deepEqual(pdfPrinterView(ok, when), {
    tag: "Works", color: "green",
    detail: "A sample invoice was printed to a PDF (2 pages). Checked [T], 79 KB, 2.3 s.",
  });
  assert.equal(pdfPrinterView({ ...ok, size_bytes: 10 }, when).detail.includes(", 1 KB,"), true);
});

test("a failed check shows the server's reason", () => {
  const failed = { ...base, state: "failed" as const, checked_at: "T",
    message: "The PDF printer (Chromium) is not installed on this computer." };
  assert.deepEqual(pdfPrinterView(failed, when), {
    tag: "Failed", color: "red",
    detail: "The PDF printer (Chromium) is not installed on this computer. Checked [T].",
  });
});

test("a package this API cannot import is shown first, whatever the last check said", () => {
  for (const state of ["not_checked", "ok", "failed"] as const) {
    const v = pdfPrinterView({ ...base, state, package_installed: false }, when);
    assert.equal(v.tag, "Not installed");
    assert.equal(v.color, "red");
    assert.match(v.detail, /Playwright package is not installed.*restart the API/);
  }
});
