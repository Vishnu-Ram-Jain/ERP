/**
 * /tag-print/preview: the ONE Tag Print Preview for every entry point (P5).
 *
 * Same interaction as the Sales bill print (`SalePrintPage`): opened in a new tab with no menu,
 * a Print and a Close button above the document, `window.print()` for the browser's print dialog,
 * print CSS that shows only the document, and Close (`window.close()`) returning to the untouched
 * page that opened it.
 *
 * Differences that tag printing requires:
 * - The preview renders the latest SAVED configuration version (never unsaved editor changes) and
 *   ONE representative tag: the first selected item that can be printed ("Previewing 1 of N").
 *   It writes nothing on the server.
 * - Print first sends the request to the server (`POST /tag-print/requests`, or `/requests/test`
 *   for TEST ONLY) with the previewed version, an idempotency key, the renderer version and the
 *   browser signal. The server checks readiness, every label's eligibility and content fit, and
 *   records the request. Only then are ALL accepted labels drawn, each from its own values, and
 *   the print dialog opened ONCE. A refusal prints nothing.
 * - If the configuration changed after the preview was prepared, the server refuses the stale
 *   version and the page asks for a refresh.
 * - The request and its key are kept in this browser BEFORE they are sent (`sentRequest.ts`). After a
 *   reload or a lost answer the server is asked what became of it, and a retry sends the same one.
 * - The dialog opens only after the server recorded the handover, once per request, ever. The page cannot
 *   see the printer: somebody then says what came out, and until then nothing more is printed for those
 *   tags, on any computer (`OpenRequests.tsx`).
 */
import { useEffect, useMemo, useRef, useState } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import { flushSync } from "react-dom";
import { useQuery } from "@tanstack/react-query";
import axios from "axios";
import { Alert, Button, Descriptions, Input, Radio, Space, Spin, Switch, Table, Tag, Typography } from "antd";
import { CloseOutlined, PrinterOutlined, ReloadOutlined } from "@ant-design/icons";
import { api, errorMessage } from "@/core/api";
import { useAuth } from "@/core/auth";
import { apiError, fetchRequestStatus, printHeaders, recordHandover, resumeRequest, useOpenRequests, type OutcomeAnswer } from "./api";
import { EarlierRequest } from "./EarlierRequest";
import { ensureLabelFonts, type FontStatus } from "./labelFonts.ts";
import { derive, fmtMm } from "./labelGeometry.ts";
import { labelFrame, PhysicalLabel } from "./PhysicalLabel.tsx";
import { PositionsOverlay } from "./LayoutEditor.tsx";
import { OutcomePanel } from "./OutcomePanel";
import { inTheWay } from "./openRequests.ts";
import {
  actionCounts, LIMITED_NOTICE, newIdempotencyKey, openPilot, parseSelection, PILOT_NOTICE, previewCaption, printReadiness,
  snapshotStale, type LatestSaved,
} from "./printFlow.ts";
import type { PrintPreviewOut } from "./printTypes.ts";
import { reasonText } from "./previewValues.ts";
import { answerKnown, canForgetRetry, earlierRequest, forgetSent, readSent, rememberSent, type SentRequest } from "./sentRequest.ts";
import type { PrintRequestOut } from "./types.ts";
import { measureDrawn, problemText, widthProblems } from "./widthCheck.ts";

type Phase =
  | { at: "idle" }
  | { at: "sending" }
  | { at: "refused"; code: string | null; message: string; stale: boolean;
      /** The browser drew a text differently from the font file: the texts concerned. */
      mismatch?: string[] }
  /** `lost`: the labels are drawn, but the server's answer to the handover did not arrive: the dialog has not opened. */
  | { at: "printing"; result: PrintRequestOut; token: string; lost?: boolean }
  /** The dialog was opened. What came out is asked through the open requests. */
  | { at: "done"; result: PrintRequestOut }
  | { at: "reported"; allPrinted: boolean; answer: OutcomeAnswer };

/** The labels are in the page, with the verified fonts, after two frames. */
const drawn = () => new Promise<void>((done) => requestAnimationFrame(() => requestAnimationFrame(() => done())));

async function fetchPrepared(kind: "labels" | "test", ids: number[]): Promise<PrintPreviewOut> {
  if (kind === "test") return (await api.get<PrintPreviewOut>("/tag-print/print-preview/test")).data;
  return (await api.get<PrintPreviewOut>("/tag-print/print-preview", {
    params: { product_ids: ids }, paramsSerializer: { indexes: null },
  })).data;
}

export function TagPrintPreviewPage() {
  const location = useLocation();
  const navigate = useNavigate();
  const sel = useMemo(() => parseSelection(location.search), [location.search]);
  const prepared = useQuery({
    queryKey: ["tag-print-preview", sel.kind, sel.ids],
    queryFn: () => fetchPrepared(sel.kind, sel.ids),
    enabled: !sel.error,
    staleTime: Infinity, refetchOnWindowFocus: false, retry: false,
  });
  const p = prepared.data;
  // The latest saved version and state, re-read on focus and every 30 s: a preview of an older
  // snapshot is flagged before Print is pressed (the server refuses it on Print regardless).
  const latest = useQuery({
    queryKey: ["tag-print-latest-saved"],
    queryFn: async () => (await api.get<LatestSaved>("/tag-print/physical/readiness")).data,
    enabled: Boolean(p),
    refetchOnWindowFocus: true, refetchInterval: 30_000, retry: false,
  });
  const [fonts, setFonts] = useState<FontStatus | null>(null);
  const [zoom, setZoom] = useState(3);
  const [showPositions, setShowPositions] = useState(false);
  const [reason, setReason] = useState("");
  const [phase, setPhase] = useState<Phase>({ at: "idle" });
  const { user } = useAuth();
  const userId = user!.id;
  const [earlier, setEarlier] = useState<SentRequest | null>(() => earlierRequest(readSent(localStorage, userId), sel.kind, sel.ids));
  const open = useOpenRequests();
  // Set synchronously on the first click: a second click delivered before React re-renders
  // (the phase state is still "idle" in its closure) must not send a second request.
  const inFlight = useRef(false);
  const printRoot = useRef<HTMLDivElement>(null);

  useEffect(() => {
    document.title = sel.kind === "test" ? "Tag Print Preview - TEST ONLY" : "Tag Print Preview";
  }, [sel.kind]);
  useEffect(() => {
    if (!p) return;
    let live = true;
    ensureLabelFonts(p.renderer.fonts).then((s) => { if (live) setFonts(s); });
    return () => { live = false; };
  }, [p]);

  const frame = useMemo(() => (p ? labelFrame(p.physical, p.renderer.page.default_basis) : null), [p]);
  // The printed labels come from the ACCEPTED response, with the layout recorded on it.
  const result = phase.at === "printing" || phase.at === "done" ? phase.result : null;
  const printFrame = useMemo(() => (result && "geometry" in result.layout.physical
    ? labelFrame(result.layout.physical, p?.renderer.page.default_basis) : null), [result, p]);

  const busy = phase.at === "sending" || (phase.at === "printing" && !phase.lost);
  const finished = phase.at === "done" || phase.at === "reported" || phase.at === "printing";

  function close() {
    window.close();
    // A tab the user opened directly cannot be closed by script: go back instead.
    window.setTimeout(() => { if (!window.closed) navigate(sel.from || "/", { replace: true }); }, 150);
  }

  async function refresh() {
    inFlight.current = false;
    setPhase({ at: "idle" });
    await Promise.all([prepared.refetch(), latest.refetch(), open.refetch()]);
  }

  /** The unanswered request in the way of a new one: another tab may have sent it after this page was opened. */
  const unanswered = () => earlierRequest(readSent(localStorage, userId), sel.kind, sel.ids);

  async function print() {
    if (!p || inFlight.current || busy || finished) return;
    const before = unanswered();
    if (before) { setEarlier(before); return; }
    const sent: SentRequest = {
      key: newIdempotencyKey(), kind: p.kind, ids: p.kind === "test" ? [] : sel.ids, config_version: p.config_version,
      reason: p.kind === "test" ? null : reason.trim() || null, sent_at: new Date().toISOString(),
    };
    if (!rememberSent(localStorage, userId, sent)) {
      setPhase({ at: "refused", code: null, stale: false,
        message: "This browser cannot keep the print request, so it was not sent: a retry could be recorded twice. Free some browser storage, then try again." });
      return;
    }
    await send(sent, false);
  }

  /** Sends exactly the kept request. `again`: it was sent before, so the server may already have recorded it. */
  async function send(sent: SentRequest, again: boolean) {
    if (inFlight.current) return;
    inFlight.current = true;
    setPhase({ at: "sending" });
    const headers = { "Idempotency-Key": sent.key, ...printHeaders() };
    try {
      const res = sent.kind === "test"
        ? await api.post<PrintRequestOut>("/tag-print/requests/test", { config_version: sent.config_version }, { headers })
        : await api.post<PrintRequestOut>("/tag-print/requests", {
          config_version: sent.config_version, product_ids: sent.ids, reason: sent.reason,
        }, { headers });
      const out = res.data;
      forgetSent(localStorage, userId, sent.key);             // from now on the server's list holds it
      inFlight.current = false;
      setEarlier(null);
      if (out.config_version !== sent.config_version || out.labels.length !== (sent.kind === "test" ? 1 : sent.ids.length)) {
        open.refetch();
        setPhase({ at: "refused", code: null, stale: true,
          message: "The server's answer does not match this preview. Nothing is printed: refresh the preview." });
        return;
      }
      await openDialog(out, crypto.randomUUID());
    } catch (err) {
      const code = axios.isAxiosError(err) ? (err.response?.data as { code?: string } | undefined)?.code ?? null : null;
      const status = axios.isAxiosError(err) ? err.response?.status : undefined;
      const message = errorMessage(err, "The print request was refused.");
      let settled = answerKnown(status, code);
      // A refused retry may still be recorded, or be recorded in a moment by the first attempt: ask first.
      if (settled && again) settled = canForgetRetry(sent, await fetchRequestStatus(sent.key).catch(() => null));
      inFlight.current = false;
      if (settled) {
        forgetSent(localStorage, userId, sent.key);
        setEarlier(null);
      } else {
        setEarlier(sent);
      }
      setPhase(answerKnown(status, code)
        ? { at: "refused", code, message, stale: code === "config_version_stale" || code === "renderer_version_mismatch" }
        : { at: "idle" });
      open.refetch();
    }
  }

  /** The drawn texts are measured first: on a mismatch the dialog stays closed and the request stays open, unprinted.
   *  Then the handover is recorded; only then the dialog opens. `token` belongs to this one dialog: if only the
   *  answer was lost, the same token may ask again, because this page knows the dialog has not opened. */
  async function openDialog(out: PrintRequestOut, token: string) {
    if (inFlight.current) return;
    inFlight.current = true;
    flushSync(() => setPhase({ at: "printing", result: out, token }));
    await drawn();
    const { template, physical } = out.layout;
    const wrong = widthProblems(template, "geometry" in physical ? derive(physical) : null, p?.renderer.fonts ?? [],
      out.labels, measureDrawn(printRoot.current));
    if (wrong.length) {
      inFlight.current = false;
      setPhase({ at: "refused", code: "renderer_mismatch", stale: false,
        message: `Request #${out.request_id} is recorded, but its print window was not opened: this browser does not draw the text as the label font requires. Find the cause before you open it again. To close the request, give this as the reason.`,
        mismatch: wrong.map((w) => problemText(w)) });
      open.refetch();
      return;
    }
    try {
      await recordHandover(out.request_id, token);
    } catch (err) {
      const { status, body } = apiError(err);
      inFlight.current = false;
      setPhase(answerKnown(status ?? undefined, body.code ?? null) && body.code !== "database_busy"
        ? { at: "refused", code: body.code ?? null, message: errorMessage(err, "The print window was not opened."), stale: false }
        : { at: "printing", result: out, token, lost: true });
      open.refetch();
      return;
    }
    window.print();
    inFlight.current = false;
    setPhase({ at: "done", result: out });
    open.refetch();
  }

  /** The user's own request that never opened its dialog, also from another page or computer. */
  async function resume(id: number) {
    if (inFlight.current || busy) return;
    setPhase({ at: "sending" });
    try {
      await openDialog(await resumeRequest(id), crypto.randomUUID());
    } catch (err) {
      setPhase({ at: "refused", code: apiError(err).body.code ?? null, message: errorMessage(err, "The server did not answer."), stale: false });
      open.refetch();
    }
  }

  if (sel.error) return <Alert type="error" showIcon message={sel.error} style={{ margin: 24 }} />;
  if (prepared.isLoading) return <div style={{ display: "grid", placeItems: "center", padding: 80 }}><Spin size="large" /></div>;
  if (prepared.error || !p) {
    return (
      <div style={{ padding: 24 }}>
        <Alert type="error" showIcon message={errorMessage(prepared.error, "The tag print preview could not be prepared.")} />
        <Space style={{ marginTop: 12 }}><Button onClick={close} icon={<CloseOutlined />}>Close</Button></Space>
      </div>
    );
  }

  const ready = printReadiness(p, { fontsReady: Boolean(fonts?.ready), framed: Boolean(frame), placed: Boolean(frame?.derived) });
  // Once the request is accepted the printed labels come from that answer, not from this snapshot.
  const outdated = phase.at === "idle" || phase.at === "refused" ? snapshotStale(p, latest.data) : null;
  const counts = actionCounts(p);
  const physicallyValidated = p.readiness.real_print_allowed || !!p.readiness.acceptance_scope;
  const pilot = openPilot(p);
  const rep = p.representative;
  // Not while this page is on its way to the dialog: its own request is then in the list too.
  const blocking = busy || finished && phase.at !== "done" ? [] : inTheWay(open.data ?? [], p.kind, sel.ids, pilot !== null);
  const pageCss = printFrame
    ? `@page { size: ${printFrame.page.pageW}mm ${printFrame.page.pageH}mm; margin: 0; }`
    : "@page { margin: 0; }";

  return (
    <div className="tp-preview-page" style={{ background: "#e5e7eb", minHeight: "100vh", padding: 16 }}>
      <style>{`${pageCss}
        .tp-print-root { display: none; }
        @media print {
          html, body { margin: 0 !important; padding: 0 !important; background: #fff !important; }
          /* The screen padding and full height would shift every label and spill it onto a second tag. */
          .tp-preview-page { margin: 0 !important; padding: 0 !important; min-height: 0 !important; background: #fff !important; }
          .no-print { display: none !important; }
          .tp-print-root { display: block !important; }
          .tp-print-page { break-after: page; page-break-after: always; overflow: hidden; }
          .tp-print-page:last-child { break-after: auto; page-break-after: auto; }
        }`}</style>

      <div className="no-print">
        <Space style={{ marginBottom: 12, width: "100%", justifyContent: "center" }} wrap>
          <Button type="primary" icon={<PrinterOutlined />} onClick={print} loading={busy}
            disabled={!ready.allowed || finished || Boolean(earlier) || !open.data || blocking.length > 0 || Boolean(outdated) || (phase.at === "refused" && phase.stale)}>
            {p.kind === "test" ? "Print TEST ONLY label" : `Print ${p.selected_count} tag${p.selected_count === 1 ? "" : "s"}`}
          </Button>
          <Button icon={<CloseOutlined />} onClick={close}>Close</Button>
        </Space>

        <div style={{ maxWidth: 1100, margin: "0 auto", background: "#fff", borderRadius: 8, padding: 16 }}>
          <Typography.Title level={4} style={{ marginTop: 0 }}>
            Tag Print Preview {p.kind === "test" ? <Tag color="orange">TEST ONLY</Tag> : null}
          </Typography.Title>
          {earlier ? (
            <EarlierRequest key={earlier.key} sent={earlier} ids={sel.ids} ready={Boolean(fonts?.ready)} busy={busy}
              onSend={(s) => send(s, true)}
              onRecorded={(s) => { forgetSent(localStorage, userId, s.key); setEarlier(unanswered()); open.refetch(); }}
              onDrop={(s) => { forgetSent(localStorage, userId, s.key); setEarlier(unanswered()); }} />
          ) : null}
          {open.isError ? (
            <Alert type="warning" showIcon style={{ marginBottom: 12 }} message="Earlier print requests could not be checked"
              description="Printing waits until the server says whether one of these tags is in a request whose result is not known."
              action={<Button size="small" loading={open.isFetching} onClick={() => open.refetch()}>Check again</Button>} />
          ) : null}
          <OutcomePanel requests={blocking} busy={busy} ready={Boolean(fonts?.ready)} onOpen={(r) => resume(r.request_id)}
            onReported={async (answer, allPrinted) => { await refresh(); setPhase({ at: "reported", allPrinted, answer }); }} />
          {outdated ? (
            <Alert type="warning" showIcon style={{ marginBottom: 12 }} message="This preview is out of date"
              description={`${outdated} Refresh the preview before printing.`}
              action={<Button size="small" icon={<ReloadOutlined />} onClick={refresh}>Refresh preview</Button>} />
          ) : null}
          {!ready.allowed && !finished ? (
            <Alert type="info" showIcon style={{ marginBottom: 12 }} message="Printing is not available"
              description={<ul style={{ margin: 0, paddingLeft: 18 }}>{ready.reasons.map((r) => <li key={r}>{r}</li>)}</ul>} />
          ) : null}
          {phase.at === "refused" ? (
            <Alert type="error" showIcon style={{ marginBottom: 12 }}
              message={phase.mismatch ? "Renderer mismatch: nothing was sent to the printer" : "Nothing was printed"}
              description={<>{phase.message}{phase.mismatch ? (
                <ul style={{ margin: "4px 0 0", paddingLeft: 18 }}>{phase.mismatch.slice(0, 10).map((x) => <li key={x}>{x}</li>)}
                  {phase.mismatch.length > 10 ? <li>and {phase.mismatch.length - 10} more</li> : null}</ul>) : null}</>}
              action={phase.stale ? <Button size="small" icon={<ReloadOutlined />} onClick={refresh}>Refresh preview</Button> : undefined} />
          ) : null}
          {result?.pilot ? <Alert type="warning" showIcon style={{ marginBottom: 12 }} message={PILOT_NOTICE}
            description={`Keep these labels together in the pilot tray and write request #${result.request_id} on the slip.`} /> : null}
          {phase.at === "printing" && phase.lost ? (
            <Alert type="warning" showIcon style={{ marginBottom: 12 }} message="The print window has not opened"
              description={`Request #${phase.result.request_id} is recorded, but the server's last answer did not arrive. Nothing was printed.`}
              action={<Button size="small" type="primary" onClick={() => openDialog(phase.result, phase.token)}>Try again</Button>} />
          ) : null}
          {phase.at === "done" && open.data && !open.isFetching && !open.data.some((r) => r.request_id === phase.result.request_id) ? (
            <Alert type="info" showIcon style={{ marginBottom: 12 }} message={`Request #${phase.result.request_id}: what came out is already recorded`}
              action={<Button size="small" onClick={refresh}>New request</Button>} />
          ) : null}
          {phase.at === "reported" ? (
            <Alert type={phase.answer.pilot_ended ? "error" : "success"} showIcon style={{ marginBottom: 12 }}
              message={phase.answer.pilot_ended ? "The pilot has ended and real tags are stopped" : `Request #${phase.answer.request_id}: the result is recorded`}
              description={phase.answer.pilot_ended
                ? `Do not release any label of this pilot: ${phase.answer.void_labels.map((l) => l.tag_number).join(", ")}. A new pilot needs new TEST ONLY labels, a new test run and a new owner decision.`
                : phase.allPrinted ? undefined : "To print a missing label, start a new request. It is recorded as a reprint."}
              action={<Button size="small" onClick={refresh}>New request</Button>} />
          ) : null}
          {!physicallyValidated ? (
            <Alert type="warning" showIcon style={{ marginBottom: 12 }}
              message="Visual preview only: not physically validated output"
              description="The drawing uses the saved measurements and the bundled label font. It has not been proven on the TVS LP 46 NEO and the actual tag stock (P6 acceptance is pending), so the printed result may differ." />
          ) : null}

          {pilot ? (
            <Alert type="warning" showIcon style={{ marginBottom: 12 }} message={PILOT_NOTICE}
              description={`${LIMITED_NOTICE}. ${pilot.requested} of the ${pilot.limit} pilot labels are used, ${pilot.remaining} left. The owner must record the inspection of all ${pilot.limit} before more can be printed.`} />
          ) : p.kind === "labels" && p.readiness.acceptance_scope === "limited" ? (
            <Alert type="info" showIcon style={{ marginBottom: 12 }} message={LIMITED_NOTICE} />
          ) : null}

          <Descriptions size="small" column={2} bordered style={{ marginBottom: 12 }}>
            <Descriptions.Item label="Saved configuration">version {p.config_version} (saved {new Date(p.saved_at).toLocaleString()})</Descriptions.Item>
            <Descriptions.Item label="Physical readiness"><Tag color={p.readiness.state === "BLOCKED" ? "red" : p.readiness.state === "TEST_ONLY_ALLOWED" ? "orange" : "green"}>{p.readiness.state}</Tag></Descriptions.Item>
            <Descriptions.Item label="Preview">{previewCaption(p)}</Descriptions.Item>
            <Descriptions.Item label="Representative">{rep ? `${rep.tag_number}${rep.product_id ? ` (item ${rep.product_id}, position ${rep.position})` : ""}` : "none"}</Descriptions.Item>
            {p.kind === "labels" ? (
              <Descriptions.Item label="Classification" span={2}>
                {counts.print} first print{counts.print === 1 ? "" : "s"}, {counts.reprint} reprint{counts.reprint === 1 ? "" : "s"}
                {counts.refused ? `, ${counts.refused} cannot be printed` : ""} (advisory: the server classifies again on Print)
              </Descriptions.Item>
            ) : null}
          </Descriptions>

          {p.kind === "labels" && p.selected_count > 1 ? (
            <Alert type="info" showIcon style={{ marginBottom: 12 }}
              message={`This shows only the first printable tag. On Print, the server builds and checks each of the ${p.selected_count} tags from its own data; a tag that does not fit or cannot be printed refuses the whole batch, and nothing is printed.`} />
          ) : null}

          {frame ? (
            <div style={{ marginBottom: 8 }}>
              <Space wrap>
                <Typography.Text type="secondary">Screen zoom (printing is always 100%):</Typography.Text>
                <Radio.Group size="small" value={zoom} onChange={(e) => setZoom(e.target.value)}
                  options={[1, 2, 3, 4].map((z) => ({ label: `${z * 100}%`, value: z }))} optionType="button" />
                {p.positions?.slots ? (
                  <Space size={6}>
                    <Switch size="small" checked={showPositions} onChange={setShowPositions} aria-label="Show numbered positions" />
                    <Typography.Text type="secondary">Show numbered positions (guides, not printed)</Typography.Text>
                  </Space>
                ) : null}
                {Object.values(p.physical.layout).some((v) => v !== null && (v.approval ?? "candidate") === "candidate") ? (
                  <Tag color="gold">Candidate layout (M27): awaiting owner approval</Tag>
                ) : null}
              </Space>
            </div>
          ) : null}

          <div style={{ overflowX: "auto", background: "#f8fafc", border: "1px solid #e2e8f0", borderRadius: 6, padding: 16, marginBottom: 8 }}>
            {frame && rep ? (
              <PhysicalLabel frame={frame} template={p.template} values={rep.values} fonts={p.renderer.fonts}
                fontsReady={Boolean(fonts?.ready)} marking={p.marking} mode="screen" zoom={zoom} failures={p.representative_fit} positions={p.positions}
                overlay={showPositions ? <PositionsOverlay positions={p.positions ?? null} template={p.template} /> : undefined} />
            ) : (
              <Alert type="warning" showIcon message={frame ? "No tag to preview." : "The tag shape cannot be drawn: the saved configuration has incomplete measurements."}
                description={p.readiness.missing_fields.length ? `Missing: ${p.readiness.missing_fields.join(", ")}` : undefined} />
            )}
          </div>
          {frame ? (
            <Typography.Paragraph type="secondary" style={{ fontSize: 12 }}>
              Page {fmtMm(frame.page.pageW)} x {fmtMm(frame.page.pageH)} ({frame.page.basis === "tag" ? "the die-cut tag" : "the full liner width"}
              {frame.page.basisDefaulted ? ", renderer default: the printer's page basis is not set" : ""}).
              Body {fmtMm(frame.shape.bodyW)} x {fmtMm(frame.shape.bodyH)}
              {frame.shape.tail ? `, tail ${fmtMm(frame.shape.tail.x1 - frame.shape.tail.x0)} x ${fmtMm(frame.shape.tail.y1 - frame.shape.tail.y0)}` : ""}
              {frame.shape.linerW !== null ? `; liner ${fmtMm(frame.shape.linerW)} (not printed)` : ""}.
              Red dashed line: the unidentified line at {fmtMm(frame.shape.splitX)} from the body's left edge
              {frame.derived?.band ? `, protected by a ${fmtMm(frame.derived.band.x1 - frame.derived.band.x0)} no-print band` : ""}.
              Green: safe printable regions. Guides are not printed.
            </Typography.Paragraph>
          ) : null}
          {frame && !frame.derived ? (
            <Alert type="warning" showIcon style={{ marginBottom: 12 }}
              message="Field positions cannot be placed: the safe margins and the keep-out width around the line are not chosen in the saved configuration." />
          ) : null}

          {fonts && !fonts.ready ? <Alert type="error" showIcon style={{ marginBottom: 12 }} message="Label font problem" description={fonts.problems.join(" ")} /> : null}
          {p.representative_fit && p.representative_fit.length ? (
            <Alert type="error" showIcon style={{ marginBottom: 12 }} message="The representative tag does not fit as stored"
              description={p.representative_fit.map((f) => `${f.field}: ${f.code}${f.needed_mm ? ` (needs ${f.needed_mm} mm, box ${f.available_mm} mm)` : ""}`).join("; ")} />
          ) : null}
          {rep && Object.keys(rep.suppressed).length ? (
            <Typography.Paragraph type="secondary" style={{ fontSize: 12 }}>
              Not printed on this tag: {Object.entries(rep.suppressed).map(([k, r]) => `${k} (${reasonText(r)})`).join(", ")}.
            </Typography.Paragraph>
          ) : null}

          {p.kind === "labels" && counts.reprint > 0 ? (
            <div style={{ marginBottom: 12, maxWidth: 520 }}>
              <Typography.Text>Reason for the reprint (optional, recorded with the request)</Typography.Text>
              <Input maxLength={200} value={reason} onChange={(e) => setReason(e.target.value)} disabled={busy || finished} />
            </div>
          ) : null}

          {p.kind === "labels" ? (
            <Table size="small" rowKey="product_id" pagination={p.items.length > 20 ? { pageSize: 20 } : false}
              dataSource={p.items} columns={[
                { title: "#", render: (_: unknown, __: unknown, i: number) => i + 1, width: 50 },
                { title: "Tag Number", dataIndex: "tag_number", render: (v: string | null) => v ?? "-" },
                { title: "Item", dataIndex: "product_id", width: 90 },
                { title: "Would be", dataIndex: "would_be", render: (v: string, r) => (r.printable ? <Tag>{v}</Tag> : "-") },
                { title: "Status", render: (_: unknown, r) => (r.printable ? <Tag color="green">printable</Tag> : <Tag color="red">{r.reason}</Tag>) },
              ]} />
          ) : null}
        </div>
      </div>

      {/* Print root: ONLY the accepted labels, one page each, drawn from each label's own values. */}
      <div className="tp-print-root" aria-hidden="true" ref={printRoot}>
        {result && printFrame ? result.labels.map((l) => (
          <div key={`${l.position}-${l.tag_number}`} className="tp-print-page"
            style={{ width: `${printFrame.page.pageW}mm`, height: `${printFrame.page.pageH}mm` }}>
            <PhysicalLabel frame={printFrame} template={result.layout.template} values={l.values} fonts={p.renderer.fonts}
              fontsReady={Boolean(fonts?.ready)} marking={result.marking} mode="print"
              positions={result.config_version === p.config_version ? p.positions : null} />
          </div>
        )) : null}
      </div>
    </div>
  );
}
