/**
 * The one way every module opens the Tag Print Preview (P5): a new tab, like the Sales bill
 * print (`window.open('/sales/:id/print', '_blank')`). The opening page is left as it is, so its
 * filters, scroll position and selection are still there when the preview tab is closed.
 */
import { previewUrl } from "./printFlow.ts";

export function openTagPrintPreview(productIds: readonly number[], from: string): void {
  window.open(previewUrl("labels", productIds, from), "_blank");
}

export function openTestLabelPreview(from: string): void {
  window.open(previewUrl("test", [], from), "_blank");
}
