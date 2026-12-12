/**
 * The "Failed" dialog component (src/components/FailedDialog.tsx), rendered to static
 * HTML: red header "Failed", failure icon, the message as given, and one "OK" button.
 * Run with:  npm test
 */
import { test } from "node:test";
import assert from "node:assert/strict";
import { renderToStaticMarkup } from "react-dom/server";
import { FailedDialogContent } from "../src/components/FailedDialog.tsx";

const render = (message: string) => renderToStaticMarkup(<FailedDialogContent message={message} onOk={() => {}} />);

test("header 'Failed' on red, a failure icon, the message and an OK button", () => {
  const html = render("1234568 - Invoice Already Generated. Try Another");
  assert.match(html, /role="alertdialog"/);
  assert.match(html, /background:#D32F2F[^"]*"[^>]*>\s*<svg[^>]*aria-hidden="true"/);
  assert.match(html, /<span id="failed-dialog-title"[^>]*>Failed<\/span>/);
  assert.match(html, /<div id="failed-dialog-message"[^>]*>1234568 - Invoice Already Generated\. Try Another<\/div>/);
  const buttons = html.match(/<button[^>]*>/g) ?? [];
  assert.equal(buttons.length, 1);
  assert.match(html, /<span>OK<\/span><\/button>/);
});

test("the overweight message is shown exactly as given", () => {
  const msg = "Cannot tag 5.000 g. Only 4.500 g is available for tagging against this purchase.";
  assert.ok(render(msg).includes(`>${msg}</div>`));
});

test("the message is text, never markup", () => {
  const html = render("<b>INV-1</b> - Invoice Already Generated. Try Another");
  assert.ok(html.includes("&lt;b&gt;INV-1&lt;/b&gt;"));
  assert.ok(!html.includes("<b>INV-1</b>"));
});
