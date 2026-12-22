/**
 * The coupon print tab, by the method of the Tag Print Preview. Two addresses, one page:
 *
 * - `/utility/coupons/lots/:lotId/print?quantity=40` (or `coupons=1,2`): what Print would send. Nothing is reserved.
 * - `/utility/coupons/print/:requestId`: a recorded print, for the answer to "What came out of the printer?".
 *
 * Print records the request, then that the dialog is about to open (once per request, ever), draws exactly the coupons
 * the server recorded, and opens the browser's dialog. The browser cannot tell what came out, so a person does.
 * Ctrl+P prints nothing: the sheets are visible to the printer only while this page's own dialog is open.
 */
import { useEffect, useRef, useState } from "react";
import { flushSync } from "react-dom";
import { useNavigate, useParams, useSearchParams } from "react-router-dom";
import { Alert, App, Button, Card, Checkbox, Input, Radio, Space, Spin, Typography } from "antd";
import { PrinterOutlined } from "@ant-design/icons";
import axios from "axios";
import { errorMessage } from "@/core/api";
import { newIdempotencyKey } from "@/features/inventory/api";
import { type PrintBody, type PrintRequest, handover, requestPrint, useCouponLogo, useDesign, useOutcome, usePrintPreview, usePrintRequest } from "./api";
import { plural } from "./CouponDialogs";
import { CouponSheets, PAGE_CSS } from "./CouponDocument";
import { type OutcomeBody, outcomeBody, reasonError, sheetsFor } from "./couponRules";

/** The key of a print whose answer was not seen, kept in this tab: after a reload the same request is sent again. */
const SLOT = "silvix.coupon.print";
function keyFor(lotId: number, body: PrintBody): string {
  const text = JSON.stringify([lotId, body]);
  try {
    const kept = JSON.parse(sessionStorage.getItem(SLOT) ?? "null") as { text: string; key: string } | null;
    if (kept?.text === text) return kept.key;
  } catch { /* nothing usable was kept */ }
  const key = newIdempotencyKey();
  sessionStorage.setItem(SLOT, JSON.stringify({ text, key }));
  return key;
}

export function CouponPrintPage() {
  const { lotId, requestId } = useParams();
  const [params] = useSearchParams();
  const navigate = useNavigate();
  const { message } = App.useApp();
  const ids = (params.get("coupons") ?? "").split(",").map(Number).filter((n) => n > 0);
  const reprint = ids.length > 0;
  const [reason, setReason] = useState("");
  const lot = lotId ? Number(lotId) : null;
  // The server wants a reprint's reason with every request; the preview is shown before one is typed.
  const what: PrintBody = reprint ? { coupon_ids: ids, reason: "Preview" } : { quantity: Number(params.get("quantity")) || 0 };
  const preview = usePrintPreview(lot, what);
  const saved = usePrintRequest(requestId ? Number(requestId) : null);
  const settings = useDesign();
  const logo = useCouponLogo(Boolean(settings.data?.has_logo));
  const [printing, setPrinting] = useState<PrintRequest | null>(null);
  const [busy, setBusy] = useState(false);
  const pageToken = useRef(newIdempotencyKey());
  const area = useRef<HTMLDivElement>(null);

  const request = printing ?? saved.data ?? null;
  const shown = request ?? preview.data;
  useEffect(() => { if (shown) document.title = `Coupons ${shown.lot_no}`; }, [shown]);
  const error = lot ? preview.error : saved.error;
  if (error) return <Alert type="error" showIcon style={{ margin: 24 }} message={errorMessage(error, "Could not open the coupons.")} action={<Button onClick={() => window.close()}>Close</Button>} />;
  if (!shown || settings.isLoading || logo.isLoading) return <div style={{ display: "grid", placeItems: "center", padding: 80 }}><Spin size="large" /></div>;

  const logoUrl = logo.data;
  const logoMissing = shown.design.show_logo && Boolean(settings.data?.has_logo) && !logoUrl;
  const needsReason = lot !== null && reprint ? reasonError(reason) : null;

  async function print() {
    if (needsReason) { message.error(needsReason); return; }
    setBusy(true);
    let id = request?.id ?? null;
    try {
      if (id === null) {
        const body = reprint ? { coupon_ids: ids, reason: reason.trim() } : what;
        id = (await requestPrint(lot!, body, keyFor(lot!, body))).id;
      }
      const recorded = await handover(id, pageToken.current);
      sessionStorage.removeItem(SLOT);
      flushSync(() => setPrinting(recorded));
      await Promise.all(Array.from(area.current?.querySelectorAll("img") ?? [], (i) => i.decode().catch(() => undefined)));
      window.print();                    // returns when the dialog closes
      done(id);
    } catch (e) {
      message.error(errorMessage(e, "No answer from the server. Press Print again: the same coupons are used."), 8);
      // Recorded, but not to be opened from here (already opened, or answered): show what the server has.
      if (id !== null && axios.isAxiosError(e) && e.response?.status === 409) done(id);
    } finally {
      setBusy(false);
    }
  }

  function done(id: number) {
    setPrinting(null);
    if (requestId) void saved.refetch();
    navigate(`/utility/coupons/print/${id}`, { replace: true });
  }

  const canPrint = !request || request.state === "not_opened";
  return (
    <div style={{ background: "#e5e7eb", minHeight: "100vh", padding: 16 }}>
      <style>{`${PAGE_CSS} .coupon-sheet + .coupon-sheet { margin-top: 12px !important; }
        @media print { .no-print { display: none !important; } html, body { background: #fff !important; }
          .coupon-page { padding: 0 !important; overflow: visible !important; } .coupon-sheet + .coupon-sheet { margin-top: 0 !important; }
          ${printing ? "" : ".coupon-page { display: none !important; }"} * { -webkit-print-color-adjust: exact; print-color-adjust: exact; } }`}</style>
      <div className="no-print" style={{ maxWidth: 820, margin: "0 auto 12px" }}>
        {canPrint ? (
          <Card size="small">
            <Space direction="vertical" style={{ width: "100%" }}>
              <Typography.Text strong>{reprint || shown.kind === "reprint" ? "Reprint" : "Print"} {plural(shown.items.length)} of {shown.lot_no} on {sheetsFor(shown.items.length)} A4 sheet(s)</Typography.Text>
              <Typography.Text type="secondary">Use actual size (100%), portrait. Nothing counts as printed until you say what came out.</Typography.Text>
              {lot !== null && reprint && <Input.TextArea autoFocus rows={2} maxLength={500} value={reason} placeholder="Why are these coupons printed again?" aria-label="Reason for the reprint" onChange={(e) => setReason(e.target.value)} />}
              {logoMissing && <Alert type="warning" showIcon message="The shop logo could not be loaded, so it would be missing on the coupons. Reload this page to try again." />}
              <Space>
                <Button type="primary" icon={<PrinterOutlined />} loading={busy} disabled={Boolean(needsReason)} onClick={print}>Print</Button>
                {request ? <CloseUnopened request={request} /> : <Button onClick={() => window.close()}>Close</Button>}
              </Space>
            </Space>
          </Card>
        ) : request.state === "waiting" ? <Answer request={request} busy={busy} /> : <Result request={request} />}
      </div>
      <div ref={area} className="coupon-page" style={{ overflowX: "auto" }}>
        <CouponSheets items={shown.items} design={shown.design} shopName={shown.shop_name} logoUrl={logoUrl} />
      </div>
    </div>
  );
}

/** A recorded print whose dialog never opened can be put back: its coupons are free again. */
function CloseUnopened({ request }: { request: PrintRequest }) {
  const { message } = App.useApp();
  const answer = useOutcome();
  return (
    <Button loading={answer.isPending} onClick={() => answer.mutate({ id: request.id, body: { result: "none", not_printed: [], note: "" } },
      { onError: (e) => message.error(errorMessage(e)) })}>Do not print</Button>
  );
}

function Answer({ request, busy }: { request: PrintRequest; busy: boolean }) {
  const { message } = App.useApp();
  const answer = useOutcome();
  const [result, setResult] = useState<OutcomeBody["result"] | null>(null);
  const [failed, setFailed] = useState<number[]>([]);
  const [note, setNote] = useState("");
  const [tried, setTried] = useState(false);
  const body = outcomeBody(result, failed, note, request.items.length);

  function submit() {
    setTried(true);
    if (typeof body === "string") return;
    answer.mutate({ id: request.id, body }, { onError: (e) => message.error(errorMessage(e, "Could not save your answer. Please try again.")) });
  }

  return (
    <Card size="small" title={`What came out of the printer? (${plural(request.items.length)} of ${request.lot_no})`}>
      <Space direction="vertical" style={{ width: "100%" }}>
        <Typography.Text type="secondary">The ERP cannot see the printer. Look at the paper; your answer is saved with your name and cannot be changed.</Typography.Text>
        <Radio.Group value={result} onChange={(e) => setResult(e.target.value)}>
          <Space direction="vertical">
            <Radio value="all">All of them printed well</Radio>
            <Radio value="some">Some did not print</Radio>
            <Radio value="none">None printed</Radio>
          </Space>
        </Radio.Group>
        {result === "some" && (
          <>
            <Typography.Text>Tick the coupons that did <b>not</b> print (number on the coupon):</Typography.Text>
            <Checkbox.Group style={{ display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(190px, 1fr))", gap: 4, maxHeight: 260, overflowY: "auto" }}
              value={failed} onChange={(v) => setFailed(v as number[])}
              options={request.items.map((i) => ({ value: i.position, label: `${i.values.serial} · ${i.values.code}` }))} />
          </>
        )}
        {(result === "some" || result === "none") && (
          <>
            <Input value={note} maxLength={500} placeholder="What happened? For example: paper jam" aria-label="What happened" onChange={(e) => setNote(e.target.value)} />
            <Typography.Text type="secondary">{request.kind === "reprint" ? "They stay valid." : "They return to Remaining with the same code."} Destroy every spoiled sheet.</Typography.Text>
          </>
        )}
        {tried && typeof body === "string" && <Typography.Text type="danger">{body}</Typography.Text>}
        <Button type="primary" loading={answer.isPending || busy} onClick={submit}>Save answer</Button>
      </Space>
    </Card>
  );
}

function Result({ request }: { request: PrintRequest }) {
  const out = request.items.filter((i) => i.result === "printed").length;
  return (
    <Alert type={out === request.items.length ? "success" : "info"} showIcon message={`${out} of ${plural(request.items.length)} printed`}
      description={`Answered by ${request.outcome_by_name}.${request.kind === "reprint" || !out ? "" : " The printed coupons can be used on their valid dates."}${request.note ? ` Note: ${request.note}` : ""}`}
      action={<Button onClick={() => window.close()}>Close</Button>} />
  );
}
