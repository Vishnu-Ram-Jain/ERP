import { useEffect, useMemo, useState } from "react";
import {
  Alert, App, Button, Card, Col, Collapse, Input, Result, Row, Segmented, Select, Space, Switch, Table, Tag, Tooltip, Typography,
} from "antd";
import { PrinterOutlined, ReloadOutlined, SaveOutlined, SearchOutlined, UndoOutlined } from "@ant-design/icons";
import dayjs from "dayjs";
import { useAuth } from "@/core/auth";
import { errorMessage } from "@/core/api";
import { apiError, fetchItemPreview, useSaveTagPrintConfig, useTagPrintConfig, useTagPrintReadiness } from "./api";
import {
  clone, discard, isDirty, labelsOf, mapFieldErrors, setField, setShopCode, validate, warnings,
  withServerWarnings, SHOP_CODE_MAX, type MappedErrors,
} from "./configEditor";
import { FieldEditor } from "./FieldEditor";
import { LayoutEditor, LayoutLegend, type EditorView } from "./LayoutEditor";
import { assignToPosition, defaultsInPositions, fillPosition, labelIssues, occupants, positionErrors } from "./layoutPositions";
import { approvalOf, PhysicalLocked, ReadinessPanel } from "./PhysicalPanels";
import { MarginsCard, PrinterCard } from "./SettingsCards";
import { labelFrame, qrModules } from "./PhysicalLabel";
import { ensureLabelFonts, type FontStatus } from "./labelFonts";
import { previewUrl } from "./printFlow";
import type { RendererManifest } from "./printTypes";
import { itemLabel, reasonText, sampleLabel, SAMPLE_BADGE } from "./previewValues";
import { TagLabel } from "./TagLabel";
import { FIELD_KEYS, LAYOUT_KEYS, type FieldKey, type PreviewOut, type QrField, type TagPrintConfig, type TagPrintConfigOut } from "./types";

const EMPTY_ERRORS: MappedErrors = { byField: {}, general: [] };
const PLACEMENT_BLOCKERS = new Set(["text_box_too_small", "qr_module_too_small", "qr_not_square", "fields_overlap", "box_in_keepout", "position_invalid"]);

/** /settings/tag-print: the Tag Print Configuration (tag_print_settings:manage), with the numbered
 *  field-position editor, the margins (owner approval) and the printer settings. The tag's
 *  physical dimensions are locked (shown, never edited). */
export function TagPrintConfigPage() {
  const { can } = useAuth();
  const allowed = can("tag_print_settings:manage");
  const { message, modal } = App.useApp();
  const { data, isLoading, isError, error, refetch } = useTagPrintConfig(allowed);
  const save = useSaveTagPrintConfig();
  const readiness = useTagPrintReadiness(allowed);
  const [editor, setEditor] = useState<TagPrintConfig | null>(null);
  const [serverErrors, setServerErrors] = useState<MappedErrors>(EMPTY_ERRORS);
  const [selected, setSelected] = useState<FieldKey | null>(null);
  const [view, setView] = useState<EditorView>("edit");
  const [source, setSource] = useState<"sample" | "item">("sample");
  const [tagInput, setTagInput] = useState("");
  const [item, setItem] = useState<PreviewOut | null>(null);
  const [itemError, setItemError] = useState<string | null>(null);
  const [itemLoading, setItemLoading] = useState(false);

  useEffect(() => { if (data && editor === null) setEditor(clone(data.config)); }, [data, editor]);
  const manifest = readiness.data?.renderer as unknown as RendererManifest | undefined;
  const [fonts, setFonts] = useState<FontStatus | null>(null);
  useEffect(() => {
    if (!manifest) return undefined;
    let live = true;
    ensureLabelFonts(manifest.fonts ?? []).then((f) => { if (live) setFonts(f); });
    return () => { live = false; };
  }, [manifest]);
  // The shared physical renderer draws the EDITOR's template on the saved (locked) physical
  // settings; printing always renders a saved version.
  const frame = useMemo(() => (editor ? labelFrame(editor.physical, manifest?.page?.default_basis ?? "tag") : null), [editor, manifest]);

  const dirty = Boolean(data && editor && isDirty(editor, data.config));
  // A schema-1 latest version is shown as a schema-2 draft: saving it unchanged is allowed (and
  // is how the configuration moves to schema 2; the server refuses schema 1).
  const upgrade = data?.upgraded_from_schema === 1;
  const canSave = dirty || upgrade;
  useEffect(() => {
    if (!dirty) return undefined;
    const warn = (e: BeforeUnloadEvent) => { e.preventDefault(); e.returnValue = ""; };
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [dirty]);

  const labels = useMemo(() => labelsOf(data?.catalog ?? []), [data]);
  const positions = data?.positions ?? null;
  const clientErrors = useMemo(
    () => (editor ? { ...validate(editor, labels), ...positionErrors(editor.template, positions, labels) } : {}),
    [editor, labels, positions]);
  const shown = useMemo(() => {
    const c = mapFieldErrors(clientErrors);
    const byField: MappedErrors["byField"] = { ...serverErrors.byField };
    for (const k of FIELD_KEYS) if (c.byField[k]) byField[k] = { ...(byField[k] ?? {}), ...c.byField[k] };
    return { byField, shop: c.shop ?? serverErrors.shop, general: [...new Set([...serverErrors.general, ...c.general])] };
  }, [clientErrors, serverErrors]);

  const preview = useMemo(() => {
    if (!editor) return null;
    return source === "item" && item ? itemLabel(editor.template, editor.shop.shop_code, item) : sampleLabel(editor.template, editor.shop.shop_code);
  }, [editor, source, item]);
  const issues = useMemo(() => {
    if (!editor || !preview) return [];
    const qr = preview.values.qr_code;
    const modules = qr ? qrModules(qr, (editor.template.fields.qr_code as QrField).error_level).length : null;
    return labelIssues(editor.template, frame?.derived ?? null, preview.values, manifest, modules, positions, labels);
  }, [editor, preview, frame, manifest, positions, labels]);

  if (!allowed) {
    return <Result status="403" title="Tag Print Configuration" subTitle="You do not have permission to change the Tag Print Configuration." />;
  }
  if (isError) {
    return <Result status="error" title="Could not load the Tag Print Configuration" subTitle={errorMessage(error)}
      extra={<Button onClick={() => refetch()}>Try again</Button>} />;
  }
  if (isLoading || !data || !editor || !preview) return <Card loading />;

  const edit = (next: TagPrintConfig) => { setEditor(next); setServerErrors(EMPTY_ERRORS); };
  const canPreviewItems = can("inventory:read");
  const catalogOf = Object.fromEntries(data.catalog.map((c) => [c.key, c]));
  const editorWarnings = withServerWarnings(warnings(editor, labels), data.warnings);
  const occ = occupants(editor.template);
  const candidates = LAYOUT_KEYS.filter((k) => editor.physical.layout[k] !== null && approvalOf(editor.physical.layout[k]) === "candidate");
  const editorReady = Boolean(frame?.derived && manifest && positions?.slots);

  // The margins and printer forms save the latest saved version with their own change only.
  const formsLocked = canSave ? "Save or discard the layout changes first." : null;
  const savedElsewhere = (out: TagPrintConfigOut) => { setEditor(clone(out.config)); setServerErrors(EMPTY_ERRORS); };

  function assign(k: FieldKey, n: number) {
    const r = assignToPosition(editor!, k, n, positions, labels);
    if (r.error !== null) { message.error(r.error); return; }
    // Choosing a switched-off field for a position switches it on (it is meant to appear there).
    const out = r.cfg.template.fields[k].enabled ? r.cfg : setField(r.cfg, k, { enabled: true } as never);
    edit(out);
    setSelected(k);
    if (r.swapped) message.info(`${labels[k]} moved to position ${n}; ${labels[r.swapped]} moved to position ${editor!.template.fields[k].slot}.`);
  }

  async function lookUp() {
    const tag = tagInput.trim();
    if (!tag) { setItemError("Enter a Tag Number."); return; }
    setItemLoading(true);
    setItemError(null);
    try {
      setItem(await fetchItemPreview(tag));
    } catch (e) {
      setItem(null);
      setItemError(errorMessage(e));
    } finally {
      setItemLoading(false);
    }
  }

  async function submit() {
    if (Object.keys(clientErrors).length) {
      message.error("Correct the highlighted settings before saving.");
      return;
    }
    // A placement that can never print (text taller than its box, QR problems, collisions, keep-out)
    // is not saved from the editor. Overflow of particular values is item data: shown, not blocking.
    const unprintable = issues.filter((i) => PLACEMENT_BLOCKERS.has(i.code));
    if (unprintable.length) {
      message.error(`This arrangement cannot print: ${unprintable[0].message} Correct the fields shown in red before saving.`);
      return;
    }
    try {
      const out = await save.mutateAsync({ base_version: data!.version, config: editor! });
      setEditor(clone(out.config));
      setServerErrors(EMPTY_ERRORS);
      message.success(`Tag Print Configuration saved as version ${out.version}.`);
    } catch (e) {
      const { status, body } = apiError(e);
      if (status === 409 && body.code === "config_version_conflict") {
        modal.confirm({
          title: "The configuration was changed by someone else",
          content: "Someone saved the Tag Print Configuration after you opened it. Reload to see their version (your unsaved changes will be lost), or keep editing.",
          okText: "Reload", cancelText: "Keep editing",
          onOk: async () => {
            const fresh = await refetch();
            if (fresh.data) { setEditor(clone(fresh.data.config)); setServerErrors(EMPTY_ERRORS); }
          },
        });
      } else if (status === 422 && body.details?.field_errors) {
        setServerErrors(mapFieldErrors(body.details.field_errors));
        message.error(body.message ?? "Cannot save the Tag Print Configuration.");
      } else {
        message.error(errorMessage(e));
      }
    }
  }

  function confirmRestore() {
    modal.confirm({
      title: "Restore the approved default arrangement?",
      width: 540,
      content: (
        <div>
          <p>This resets, in the editor: which fields are shown, which numbered position each field is in and its placement, captions, fonts, styling, alignment and rotation (the Design v5 defaults).</p>
          <p>This keeps: the Shop Code text and every physical setting (the tag stock, the margins and the printer).</p>
          <p>Nothing is saved until you click Save Settings. Discard Changes undoes this.</p>
        </div>
      ),
      okText: "Restore defaults", cancelText: "Cancel",
      onOk: () => edit(defaultsInPositions(editor!, data!.defaults.template, positions)),
    });
  }

  const savedText = data.version === 0
    ? "Not saved yet: the approved defaults are shown"
    : `Version ${data.version} · saved ${data.saved_at ? dayjs(data.saved_at).format("DD-MM-YYYY HH:mm") : ""}${data.saved_by_name ? ` by ${data.saved_by_name}` : ""}`;
  const issueMessages = [...new Set(issues.map((i) => i.message))];

  return (
    <div>
      <div style={{ marginBottom: 12, display: "flex", justifyContent: "space-between", flexWrap: "wrap", gap: 8 }}>
        <div>
          <Typography.Text type="secondary">Settings / Tag Print Configuration</Typography.Text>
          <Typography.Title level={4} style={{ margin: "4px 0 0" }}>Tag Print Configuration</Typography.Title>
        </div>
        <Space wrap>
          {dirty && <Tag color="orange">Unsaved changes</Tag>}
          <Typography.Text type="secondary">{savedText}</Typography.Text>
        </Space>
      </div>

      <Card size="small" style={{ marginBottom: 12 }} title={
        <Space wrap>
          <span>Tag layout</span>
          {candidates.length ? (
            <Tooltip title={`Candidate layout choices (M27), not yet approved by the owner: ${candidates.join(", ")}`}>
              <Tag color="gold" data-testid="candidate-badge">Candidate layout: awaiting owner approval</Tag>
            </Tooltip>
          ) : null}
          <Tag color="red">Visual preview: not physically validated</Tag>
        </Space>
      } extra={
        <Space wrap>
          <Segmented<EditorView> value={view} onChange={setView}
            options={[{ value: "edit", label: "Editing view (numbers and guides)" }, { value: "final", label: "Final render" }]} />
          <Segmented value={source} onChange={(v) => setSource(v as "sample" | "item")}
            options={[
              { value: "sample", label: "Sample values" },
              { value: "item", label: canPreviewItems ? "Real item" : <Tooltip title="Needs permission to view inventory">Real item</Tooltip>, disabled: !canPreviewItems },
            ]} />
        </Space>
      }>
        <Space direction="vertical" style={{ width: "100%" }} size={8}>
          {source === "item" && (
            <Space wrap>
              <Space.Compact style={{ width: 360 }}>
                <Input placeholder="Tag Number" value={tagInput} onChange={(e) => setTagInput(e.target.value)} onPressEnter={lookUp} />
                <Button icon={<SearchOutlined />} loading={itemLoading} onClick={lookUp}>Show</Button>
              </Space.Compact>
              {itemError && <Typography.Text type="danger">{itemError}</Typography.Text>}
              {item && <Tag>{item.tag_number ?? `Item ${item.product_id}`}</Tag>}
              {item && <Tag color={item.printable ? "green" : "red"}>{item.status ?? "unknown"}</Tag>}
              {item && !item.printable && item.reason && <Typography.Text type="danger">{item.reason}</Typography.Text>}
            </Space>
          )}
          {source === "sample" && <Tag color="gold">{SAMPLE_BADGE}</Tag>}
          <div style={{ background: "#e5e7eb", padding: 16, borderRadius: 6 }}>
            {editorReady && frame ? (
              <div style={{ maxWidth: 1100, margin: "0 auto" }}>
                <LayoutEditor frame={frame} template={editor.template} values={preview.values} fonts={manifest?.fonts ?? []}
                  fontsReady={Boolean(fonts?.ready)} positions={positions} labels={labels} issues={issues} view={view}
                  selected={selected} onSelect={setSelected} onAssign={assign} />
              </div>
            ) : (
              <TagLabel template={editor.template} values={preview.values} flagWidthPx={240} selected={selected} onSelect={(k) => setSelected(k)} />
            )}
          </div>
          {editorReady ? <LayoutLegend view={view} /> : (
            <Alert type="warning" showIcon style={{ fontSize: 12 }}
              message="Schematic, not to scale: the numbered positions need the saved tag measurements and the safe margins and keep-out. It is never evidence of how a printed tag will look or fit." />
          )}
          {issueMessages.length > 0 && (
            <Alert type="error" showIcon data-testid="layout-issues"
              message={`${issueMessages.length} problem${issueMessages.length === 1 ? "" : "s"} on this tag`}
              description={<ul style={{ margin: 0, paddingLeft: 18 }}>{issueMessages.map((m) => <li key={m}>{m}</li>)}</ul>} />
          )}
          {Object.keys(preview.suppressed).length > 0 && (
            <Typography.Text type="secondary" style={{ fontSize: 12 }}>
              Not printed{source === "item" && item ? " for this item" : ""}:{" "}
              {Object.entries(preview.suppressed).map(([k, r]) => `${labels[k as FieldKey] ?? k} (${reasonText(r)})`).join(", ")}
            </Typography.Text>
          )}
          <Alert type="info" showIcon style={{ fontSize: 12 }}
            message="Drawn to scale from the saved tag measurements (estimated from photographs where so recorded) and the layout choices, with the bundled label font and a real QR code of the Tag Number. A visual preview only: it is not physically validated; only the physical printing acceptance (P6) is." />
          {fonts && !fonts.ready ? <Alert type="error" showIcon style={{ fontSize: 12 }} message={fonts.problems.join(" ")} /> : null}
          <Space wrap>
            {can("tag_print:print") && data.version > 0 ? (
              <Button icon={<PrinterOutlined />} onClick={() => window.open(previewUrl("test", [], "/settings/tag-print"), "_blank")}>
                Print TEST ONLY label (saved version {data.version})
              </Button>
            ) : null}
            {dirty && (
              <Typography.Text type="warning" style={{ fontSize: 12 }}>
                {data.version === 0 ? "Printing uses the saved configuration only. Nothing has been saved yet."
                  : `Printing and test labels use the saved version ${data.version}, not these unsaved changes.`}
              </Typography.Text>
            )}
          </Space>
        </Space>
      </Card>

      <Row gutter={12}>
        <Col xs={24} xl={13}>
          {positions?.slots ? (
            <Card size="small" title="Numbered positions" style={{ marginBottom: 12 }}>
              <Table size="small" pagination={false} rowKey="number" dataSource={positions.slots}
                columns={[
                  { title: "#", dataIndex: "number", width: 44,
                    render: (n: number) => <Tag color={occ.has(n) ? "blue" : "green"} style={{ fontWeight: 700 }}>{n}</Tag> },
                  { title: "Where", width: 150, render: (_, s) => `${s.flag === "left" ? "Left" : "Right"} flag${s.kind === "qr" ? ", QR only" : ""}` },
                  { title: "Field", render: (_, s) => (
                    <Select<FieldKey> size="small" style={{ width: 220 }} placeholder="Free" value={occ.get(s.number)}
                      aria-label={`Field in position ${s.number}`}
                      options={data.catalog.filter((c) => (s.kind === "qr") === (c.kind === "qr")).map((c) => ({
                        value: c.key, label: `${c.label}${editor.template.fields[c.key].enabled ? "" : " (off)"}`,
                      }))}
                      onChange={(v) => assign(v, s.number)} />
                  ) },
                  { title: "Size", width: 120, render: (_, s) => `${(s.rect.x1 - s.rect.x0).toFixed(1)} x ${(s.rect.y1 - s.rect.y0).toFixed(1)} mm` },
                ]} />
              <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                Drag a field on the tag onto another number, or choose a field here. The field already in that position swaps into the
                vacated one. Positions follow the safe printable regions; they cannot be resized here.
              </Typography.Text>
            </Card>
          ) : null}

          <Card size="small" title="Shop" style={{ marginBottom: 12 }}>
            <div style={{ fontSize: 12, color: "#64748b", marginBottom: 4 }}>Shop Code (printed when the Shop Code field is on; not printed when blank)</div>
            <Input value={editor.shop.shop_code} maxLength={SHOP_CODE_MAX} status={shown.shop ? "error" : undefined}
              style={{ maxWidth: 240 }} onChange={(e) => edit(setShopCode(editor, e.target.value))} aria-label="Shop Code" />
            {shown.shop && <div><Typography.Text type="danger" style={{ fontSize: 12 }}>{shown.shop}</Typography.Text></div>}
          </Card>

          <Card size="small" title="Fields" style={{ marginBottom: 12 }}>
            {shown.general.map((m) => <Alert key={m} type="error" showIcon message={m} style={{ marginBottom: 8 }} />)}
            <Collapse
              size="small"
              activeKey={selected ? [selected] : []}
              onChange={(keys) => { const k = (Array.isArray(keys) ? keys : [keys]).filter((x) => x !== selected)[0]; setSelected((k as FieldKey) ?? null); }}
              items={FIELD_KEYS.map((k) => {
                const f = editor.template.fields[k];
                const cat = catalogOf[k];
                const errs = shown.byField[k];
                const bad = Boolean(errs) || issues.some((i) => i.field === k);
                return {
                  key: k,
                  label: (
                    <Space size={8} wrap>
                      <span onClick={(e) => e.stopPropagation()}>
                        <Switch size="small" checked={f.enabled} aria-label={`${cat.label} on or off`}
                          onChange={(v) => edit(setField(editor, k, { enabled: v }))} />
                      </span>
                      <strong>{cat.label}</strong>
                      {typeof f.slot === "number"
                        ? <Tag color={f.enabled ? "blue" : "default"}>Position {f.slot}</Tag>
                        : <Tag>{f.flag === "left" ? "Left flag" : "Right flag"}, placed freely</Tag>}
                      {"caption" in f && f.caption ? <Typography.Text type="secondary">"{f.caption}"</Typography.Text> : null}
                      {bad && <Tag color="red">Check</Tag>}
                    </Space>
                  ),
                  children: (
                    <FieldEditor field={f} catalog={cat} errors={errs} faces={manifest?.fonts ?? []}
                      onChange={(patch) => edit(setField(editor, k, patch as never))}
                      onFill={() => edit(fillPosition(editor, k, positions))} />
                  ),
                };
              })}
            />
          </Card>
        </Col>

        <Col xs={24} xl={11}>
          <ReadinessPanel readiness={readiness.data} loading={readiness.isLoading}
            error={readiness.isError ? errorMessage(readiness.error) : null} />
          <MarginsCard data={data} readiness={readiness.data} locked={formsLocked} onSaved={savedElsewhere} />
          <PrinterCard data={data} readiness={readiness.data} locked={formsLocked} onSaved={savedElsewhere} />
          <PhysicalLocked physical={editor.physical} legacy={data.legacy_physical_v1} />
        </Col>
      </Row>

      {editorWarnings.length > 0 && (
        <Space direction="vertical" style={{ width: "100%", marginBottom: 8 }} size={4}>
          {editorWarnings.map((w, i) => <Alert key={`${w.code}-${i}`} type="warning" showIcon message={w.message} />)}
        </Space>
      )}
      {upgrade && (
        <Alert type="info" showIcon style={{ marginBottom: 8 }}
          message="Save Settings stores this configuration in the current format (schema 2). Printing stays blocked until the tag is measured and confirmed." />
      )}

      <div style={{ position: "sticky", bottom: 0, zIndex: 5, background: "#fff", borderTop: "1px solid #e5e7eb", padding: "10px 0" }}>
        <Space wrap>
          <Button type="primary" icon={<SaveOutlined />} disabled={!canSave} loading={save.isPending} onClick={submit}>Save Settings</Button>
          <Button icon={<UndoOutlined />} disabled={!dirty} onClick={() => edit(discard(data.config))}>Discard Changes</Button>
          <Button icon={<ReloadOutlined />} onClick={confirmRestore}>Restore Defaults</Button>
        </Space>
      </div>
    </div>
  );
}
