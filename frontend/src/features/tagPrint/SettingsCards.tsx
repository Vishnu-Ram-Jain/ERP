/**
 * B2: the margins and no-print band, with the owner's approval. B3: the printer's identity and settings.
 * Each saves a new configuration version made from the latest saved one (`physicalForms.ts`).
 */
import { useState, type ReactNode } from "react";
import { Alert, App, Button, Card, Col, Descriptions, Input, InputNumber, Modal, Row, Select, Space, Table, Tag, Typography } from "antd";
import { errorMessage } from "@/core/api";
import { draftPositions, useSaveTagPrintConfig } from "./api";
import { clone } from "./configEditor";
import { OwnerPassphrase, ownerReady } from "./OwnerPassphrase";
import { approvalOf, LAYOUT_LABELS } from "./PhysicalPanels";
import {
  layoutChanged, layoutDraft, layoutProblems, MEDIA_DETECTION, PAGE_BASIS, PRINT_METHOD, PRINTER_MODEL, printerMissing,
  printerProblems, refit, withLayout, withPrinter, RATIONALE_MAX, type LayoutDraft,
} from "./physicalForms";
import { LAYOUT_KEYS, type LayoutKey, type PrinterSettings, type ReadinessOut, type TagPrintConfig, type TagPrintConfigOut } from "./types";

interface CardProps {
  data: TagPrintConfigOut;
  readiness?: ReadinessOut;
  /** Why the form cannot be opened now (unsaved layout changes), or null. */
  locked: string | null;
  onSaved: (out: TagPrintConfigOut) => void;
}

const NotSet = ({ children = "Not set" }: { children?: ReactNode }) => <Typography.Text type="danger">{children}</Typography.Text>;

/** Saving either form can end a recorded approval: said before it happens. */
function consequence(r?: ReadinessOut): string {
  if (r && !r.p6_required) return "Labels are printed with the new version from then on.";
  if (r?.acceptance) return "Printing is accepted (P6) for the current settings. Changing a value ends that acceptance: real tags stop until a new P6.";
  return "TEST ONLY labels must be printed again with the new version before they count for a P6 test run.";
}

export function MarginsCard({ data, readiness, locked, onSaved }: CardProps) {
  const { message } = App.useApp();
  const save = useSaveTagPrintConfig();
  const physical = data.config.physical;
  const [draft, setDraft] = useState<LayoutDraft | null>(null);
  const [passphrase, setPassphrase] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const waiting = LAYOUT_KEYS.filter((k) => approvalOf(physical.layout[k]) !== "owner_approved");
  const changed = draft ? layoutChanged(physical, draft) : [];
  const problems = draft ? layoutProblems(draft) : {};
  const valid = Object.keys(problems).length === 0;

  const close = () => { setDraft(null); setPassphrase(""); setError(null); };
  const set = (k: LayoutKey, patch: Partial<LayoutDraft[LayoutKey]>) => setDraft((d) => d && { ...d, [k]: { ...d[k], ...patch } });

  async function submit(approve: boolean) {
    if (!draft || busy) return;
    setBusy(true);
    setError(null);
    try {
      let config: TagPrintConfig = withLayout(clone(data.config), draft, approve);
      if (changed.length) config = refit(config, data.positions, await draftPositions(config));
      const out = await save.mutateAsync({ base_version: data.version, config, ownerPassphrase: approve ? passphrase : undefined });
      message.success(approve ? `Margins approved by the owner, saved as version ${out.version}.` : `Margins saved as candidates, version ${out.version}.`);
      close();
      onSaved(out);
    } catch (e) {
      setPassphrase("");
      setError(errorMessage(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Card size="small" style={{ marginBottom: 12 }}
      title={<Space>Margins and no-print band {waiting.length
        ? <Tag color="gold">{waiting.length} of 5 await the owner's approval</Tag> : <Tag color="green">Approved by the owner</Tag>}</Space>}
      extra={<Button size="small" disabled={locked !== null} title={locked ?? undefined} onClick={() => setDraft(layoutDraft(physical))}>Change or approve</Button>}>
      <Descriptions size="small" column={1} bordered items={LAYOUT_KEYS.map((k) => {
        const v = physical.layout[k];
        return { key: k, label: LAYOUT_LABELS[k], children: v === null ? <NotSet>Not chosen</NotSet> : (
          <div>
            <Space size={6} wrap>
              <span>{v.value_mm} mm</span>
              {approvalOf(v) === "owner_approved" ? <Tag color="green">Owner approved</Tag> : <Tag color="gold" data-candidate={k}>Candidate</Tag>}
            </Space>
            <div><Typography.Text type="secondary" style={{ fontSize: 12 }}>{v.rationale}</Typography.Text></div>
          </div>) };
      })} />
      {locked && <Typography.Text type="secondary" style={{ fontSize: 12 }}>{locked}</Typography.Text>}

      <Modal open={draft !== null} onCancel={close} width={860} title="Margins and no-print band" maskClosable={false} destroyOnClose
        footer={[
          <Button key="c" onClick={close} disabled={busy}>Cancel</Button>,
          <Button key="s" disabled={!valid || !changed.length || busy} onClick={() => submit(false)}>Save as candidates</Button>,
          <Button key="a" type="primary" loading={busy} disabled={!valid || !ownerReady(readiness?.owner_authority, passphrase) || (!changed.length && !waiting.length)}
            onClick={() => submit(true)}>Approve as the owner</Button>,
        ]}>
        {draft && (
          <Space direction="vertical" style={{ width: "100%" }} size={12}>
            <Typography.Text>The blank edge kept free on each side of the tag, and the band kept free around the line. The tag's own dimensions are locked and are not changed here.</Typography.Text>
            <Table<{ k: LayoutKey }> size="small" pagination={false} rowKey="k" dataSource={LAYOUT_KEYS.map((k) => ({ k }))} columns={[
              { title: "", width: 170, render: (_, { k }) => LAYOUT_LABELS[k] },
              { title: "mm", width: 110, render: (_, { k }) => (
                <InputNumber<number> value={draft[k].value} min={0} step={0.1} disabled={busy} aria-label={`${LAYOUT_LABELS[k]} in mm`}
                  status={problems[k] ? "error" : undefined} onChange={(v) => set(k, { value: v })} />) },
              { title: "Reason", render: (_, { k }) => (
                <div>
                  <Input value={draft[k].rationale} maxLength={RATIONALE_MAX} disabled={busy} aria-label={`Reason for ${LAYOUT_LABELS[k]}`}
                    onChange={(e) => set(k, { rationale: e.target.value })} />
                  {problems[k] && <Typography.Text type="danger" style={{ fontSize: 12 }}>{problems[k]}</Typography.Text>}
                </div>) },
            ]} />
            {changed.length > 0 && <Alert type="warning" showIcon message={consequence(readiness)}
              description="The fields on the tag move with their numbered positions. Check the preview after saving." />}
            <OwnerPassphrase authority={readiness?.owner_authority} value={passphrase} onChange={setPassphrase} disabled={busy} />
            {error && <Alert type="error" showIcon message="Nothing was saved" description={error} />}
          </Space>
        )}
      </Modal>
    </Card>
  );
}

const options = (o: Record<string, string>) => Object.entries(o).map(([value, label]) => ({ value, label }));

export function PrinterCard({ data, readiness, locked, onSaved }: CardProps) {
  const { message } = App.useApp();
  const save = useSaveTagPrintConfig();
  const saved = data.config.physical.printer;
  const [draft, setDraft] = useState<PrinterSettings | null>(null);
  const [error, setError] = useState<string | null>(null);
  const missing = printerMissing(saved);
  const problems = draft ? printerProblems(draft) : {};
  const unchanged = draft !== null && JSON.stringify(withPrinter(data.config, draft).physical.printer) === JSON.stringify(saved);
  const set = (patch: Partial<PrinterSettings>) => setDraft((d) => d && { ...d, ...patch });
  const close = () => { setDraft(null); setError(null); };

  async function submit() {
    if (!draft) return;
    setError(null);
    try {
      const out = await save.mutateAsync({ base_version: data.version, config: withPrinter(clone(data.config), draft) });
      message.success(`Printer settings saved as version ${out.version}.`);
      close();
      onSaved(out);
    } catch (e) {
      setError(errorMessage(e));
    }
  }

  const show = (v: string | number | null, names?: Record<string, string>, unit = "") =>
    v === null ? <NotSet /> : `${names?.[String(v)] ?? v}${unit}`;
  const field = (label: string, k: keyof PrinterSettings, input: ReactNode, help?: string) => (
    <Col xs={24} sm={12}>
      <div style={{ fontSize: 12, color: "#64748b" }}>{label}</div>
      {input}
      {problems[k] ? <div><Typography.Text type="danger" style={{ fontSize: 12 }}>{problems[k]}</Typography.Text></div>
        : help ? <div><Typography.Text type="secondary" style={{ fontSize: 12 }}>{help}</Typography.Text></div> : null}
    </Col>
  );
  const pick = (k: "media_detection" | "print_method" | "page_basis", label: string, o: Record<string, string>) => (
    <Select allowClear style={{ width: "100%" }} placeholder="Not set" aria-label={label} value={draft?.[k] ?? undefined} options={options(o)}
      onChange={(v?: string) => set({ [k]: v ?? null })} />);
  const num = (k: "offset_x_mm" | "offset_y_mm" | "min_legible_pt" | "min_qr_module_dots", label: string, step: number) => (
    <InputNumber<number> style={{ width: "100%" }} aria-label={label} value={draft?.[k] ?? null} step={step} status={problems[k] ? "error" : undefined}
      onChange={(v) => set({ [k]: v } as Partial<PrinterSettings>)} />);

  return (
    <Card size="small" style={{ marginBottom: 12 }}
      title={<Space>Printer {missing.length ? <Tag color="gold">Incomplete for P6</Tag> : <Tag color="green">Complete</Tag>}</Space>}
      extra={<Button size="small" disabled={locked !== null} title={locked ?? undefined} onClick={() => setDraft(clone(saved))}>Change</Button>}>
      <Descriptions size="small" column={1} bordered items={[
        { key: "model", label: "Model", children: show(saved.printer_model) },
        { key: "serial", label: "Serial number", children: show(saved.printer_serial) },
        { key: "firmware", label: "Firmware version", children: show(saved.printer_firmware) },
        { key: "media", label: "Tag detection", children: show(saved.media_detection, MEDIA_DETECTION) },
        { key: "method", label: "Print method", children: show(saved.print_method, PRINT_METHOD) },
        { key: "offset", label: "Offset", children: `X ${saved.offset_x_mm} mm, Y ${saved.offset_y_mm} mm` },
        { key: "page", label: "Page", children: `${PAGE_BASIS[(saved.page_basis ?? "tag") as "tag" | "liner"]}${saved.page_basis === null ? " (default)" : ""}, rotation ${saved.print_rotation_deg ?? 0}°` },
        { key: "pt", label: "Smallest readable text (PT7)", children: show(saved.min_legible_pt, undefined, " pt") },
        { key: "qr", label: "Smallest readable QR (PT8)", children: show(saved.min_qr_module_dots, undefined, " dots per module") },
      ]} />
      {missing.length > 0 && <Typography.Text type="secondary" style={{ fontSize: 12 }}>P6 still needs: {missing.join(", ")}.</Typography.Text>}

      <Modal open={draft !== null} onCancel={close} width={720} title="Printer identity and settings" maskClosable={false} destroyOnClose
        okText="Save printer settings" onOk={submit} confirmLoading={save.isPending}
        okButtonProps={{ disabled: unchanged || Object.keys(problems).length > 0 }}>
        {draft && (
          <Space direction="vertical" style={{ width: "100%" }} size={12}>
            <Typography.Text>Enter what is on the printer itself. A P6 acceptance is for this one printer.</Typography.Text>
            <Row gutter={[12, 10]}>
              {field("Model", "printer_model", <Select allowClear style={{ width: "100%" }} placeholder="Not set" aria-label="Model" value={draft.printer_model ?? undefined}
                options={[{ value: PRINTER_MODEL, label: PRINTER_MODEL }]} onChange={(v?: string) => set({ printer_model: v ?? null })} />, "The shop's fixed model.")}
              {field("Serial number", "printer_serial", <Input value={draft.printer_serial ?? ""} maxLength={64} aria-label="Serial number"
                onChange={(e) => set({ printer_serial: e.target.value })} />, "From the sticker on the printer, exactly.")}
              {field("Firmware version", "printer_firmware", <Input value={draft.printer_firmware ?? ""} maxLength={64} aria-label="Firmware version"
                onChange={(e) => set({ printer_firmware: e.target.value })} />, "From the printer's self-test print.")}
              {field("Tag detection", "media_detection", pick("media_detection", "Tag detection", MEDIA_DETECTION), "As set in the printer driver.")}
              {field("Print method", "print_method", pick("print_method", "Print method", PRINT_METHOD))}
              {field("Page", "page_basis", pick("page_basis", "Page", PAGE_BASIS), "Not set means the tag.")}
              {field("Rotation", "print_rotation_deg", <Select allowClear style={{ width: "100%" }} placeholder="Not set (0°)" aria-label="Rotation" value={draft.print_rotation_deg ?? undefined}
                options={[{ value: 0, label: "0°" }, { value: 180, label: "180°" }]} onChange={(v?: number) => set({ print_rotation_deg: v ?? null })} />)}
              <Col xs={0} sm={12} />
              {field("Offset X (mm)", "offset_x_mm", num("offset_x_mm", "Offset X (mm)", 0.1), "Plus moves the print right.")}
              {field("Offset Y (mm)", "offset_y_mm", num("offset_y_mm", "Offset Y (mm)", 0.1), "Plus moves the print down.")}
              {field("Smallest readable text (pt)", "min_legible_pt", num("min_legible_pt", "Smallest readable text (pt)", 0.5), "The result of test PT7. Leave empty until it is tested.")}
              {field("Smallest readable QR (dots per module)", "min_qr_module_dots", num("min_qr_module_dots", "Smallest readable QR (dots per module)", 1), "The result of test PT8. Leave empty until it is tested.")}
            </Row>
            {!unchanged && <Alert type="warning" showIcon message={consequence(readiness)} />}
            {error && <Alert type="error" showIcon message="Nothing was saved" description={error} />}
          </Space>
        )}
      </Modal>
    </Card>
  );
}
