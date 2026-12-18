/**
 * The property controls of one Tag Print field (P5). Only properties that exist in the P3 schema are
 * offered; limits mirror the server's, which validates every save again.
 *
 * Placement: a field in a numbered position takes its flag from the position; it can be moved and
 * resized WITHIN the position (the server refuses a box outside it). Fonts and styles are limited
 * to the faces actually bundled (the renderer manifest): a face that is not bundled cannot print.
 */
import { Button, Checkbox, Col, Input, InputNumber, Row, Segmented, Select, Space, Tooltip, Typography } from "antd";
import { ArrowDownOutlined, ArrowLeftOutlined, ArrowRightOutlined, ArrowUpOutlined, BorderOuterOutlined } from "@ant-design/icons";
import { CAPTION_MAX, SIZE_PT_MAX, SIZE_PT_MIN } from "./configEditor";
import type { ManifestFont } from "./printTypes";
import type { Align, BoxField, CatalogField, ErrorLevel, Flag, FontKey, QrField, Rotation, TextField } from "./types";

const L = ({ children }: { children: React.ReactNode }) => (
  <div style={{ fontSize: 12, color: "#64748b", margin: "6px 0 2px" }}>{children}</div>
);

export interface FieldEditorProps {
  field: BoxField;
  catalog: CatalogField;
  errors?: Record<string, string>;
  /** The bundled faces (renderer manifest). Empty while unknown: nothing is restricted. */
  faces?: ManifestFont[];
  onChange: (patch: Partial<QrField & TextField>) => void;
  /** Make the field fill its numbered position again. */
  onFill?: () => void;
}

function Err({ msg }: { msg?: string }) {
  return msg ? <div><Typography.Text type="danger" style={{ fontSize: 12 }}>{msg}</Typography.Text></div> : null;
}

function Pct({ label, value, error, min, onChange }: {
  label: string; value: number; error?: string; min: number; onChange: (v: number) => void;
}) {
  return (
    <Col xs={12} sm={6}>
      <L>{label}</L>
      <InputNumber
        size="small" min={min} max={100} step={0.1} precision={1} value={value} status={error ? "error" : undefined}
        addonAfter="%" style={{ width: "100%" }} aria-label={label}
        onChange={(v) => { if (typeof v === "number") onChange(v); }}
      />
      <Err msg={error} />
    </Col>
  );
}

const FONT_LABEL: Record<FontKey, string> = { sans: "Sans (Fira Sans Condensed)", serif: "Serif", mono: "Mono" };
const r1 = (v: number) => Math.round(v * 10) / 10;

export function FieldEditor({ field, catalog, errors = {}, faces = [], onChange, onFill }: FieldEditorProps) {
  const isQr = catalog.kind === "qr";
  const t = field as TextField;
  const slotted = typeof field.slot === "number";
  const has = (font: FontKey, bold: boolean, italic: boolean) =>
    !faces.length || faces.some((f) => f.family_key === font && f.bold === bold && f.italic === italic);
  const step = (patch: Partial<BoxField>) => onChange(Object.fromEntries(Object.entries(patch).map(([k, v]) => [k, r1(v as number)])));
  return (
    <div>
      <Typography.Paragraph type="secondary" style={{ fontSize: 12, marginBottom: 4 }}>
        Prints: {catalog.source}
      </Typography.Paragraph>
      <Err msg={errors._} />
      <Err msg={errors.slot} />
      <Row gutter={8}>
        <Col xs={24} sm={12}>
          <L>{slotted ? "Position" : "Flag"}</L>
          {slotted ? (
            <Typography.Text>Position {field.slot} ({field.flag} flag). Drag it on the tag, or choose another position in the list.</Typography.Text>
          ) : (
            <Segmented<Flag> size="small" value={field.flag} options={[{ value: "left", label: "Left" }, { value: "right", label: "Right" }]}
              onChange={(v) => onChange({ flag: v })} />
          )}
        </Col>
        <Col xs={24} sm={12}>
          <L>Rotation</L>
          <Select<Rotation> size="small" style={{ width: "100%" }} value={field.rotation}
            options={[0, 90, 180, 270].map((r) => ({ value: r as Rotation, label: `${r}°` }))}
            onChange={(v) => onChange({ rotation: v })} />
        </Col>
      </Row>
      <L>{slotted ? "Placement within the position (% of the flag)" : "Placement (% of the flag)"}</L>
      <Space wrap size={4} style={{ marginBottom: 2 }}>
        <Tooltip title="Move left"><Button size="small" icon={<ArrowLeftOutlined />} aria-label="Move left" onClick={() => step({ x: field.x - 1 })} /></Tooltip>
        <Tooltip title="Move right"><Button size="small" icon={<ArrowRightOutlined />} aria-label="Move right" onClick={() => step({ x: field.x + 1 })} /></Tooltip>
        <Tooltip title="Move up"><Button size="small" icon={<ArrowUpOutlined />} aria-label="Move up" onClick={() => step({ y: field.y - 1 })} /></Tooltip>
        <Tooltip title="Move down"><Button size="small" icon={<ArrowDownOutlined />} aria-label="Move down" onClick={() => step({ y: field.y + 1 })} /></Tooltip>
        <Button size="small" onClick={() => step({ w: field.w - 1 })}>Narrower</Button>
        <Button size="small" onClick={() => step({ w: field.w + 1 })}>Wider</Button>
        <Button size="small" onClick={() => step({ h: field.h - 1 })}>Shorter</Button>
        <Button size="small" onClick={() => step({ h: field.h + 1 })}>Taller</Button>
        {slotted && onFill ? <Button size="small" icon={<BorderOuterOutlined />} onClick={onFill}>Fill position</Button> : null}
      </Space>
      <Row gutter={8}>
        <Pct label="X (% of flag)" value={field.x} min={0} error={errors.x} onChange={(v) => onChange({ x: v })} />
        <Pct label="Y (% of flag)" value={field.y} min={0} error={errors.y} onChange={(v) => onChange({ y: v })} />
        <Pct label="Width (% of flag)" value={field.w} min={0.1} error={errors.w} onChange={(v) => onChange({ w: v })} />
        <Pct label="Height (% of flag)" value={field.h} min={0.1} error={errors.h} onChange={(v) => onChange({ h: v })} />
      </Row>
      {isQr ? (
        <>
          <L>Error correction level</L>
          <Select<ErrorLevel> size="small" style={{ width: 160 }} value={(field as QrField).error_level}
            options={(["L", "M", "Q", "H"] as ErrorLevel[]).map((v) => ({ value: v, label: v }))}
            onChange={(v) => onChange({ error_level: v })} />
          <Err msg={errors.error_level} />
        </>
      ) : (
        <>
          <Row gutter={8}>
            <Col xs={24} sm={12}>
              <L>Caption (default "{catalog.default_caption}")</L>
              <Input size="small" value={t.caption} maxLength={CAPTION_MAX} status={errors.caption ? "error" : undefined}
                onChange={(e) => onChange({ caption: e.target.value })} aria-label={`${catalog.label} caption`} />
              <Err msg={errors.caption} />
            </Col>
            <Col xs={12} sm={6}>
              <L>Font</L>
              <Select<FontKey> size="small" style={{ width: "100%" }} value={t.font}
                options={(["sans", "serif", "mono"] as FontKey[]).map((v) => ({
                  value: v, label: has(v, t.bold, t.italic) ? FONT_LABEL[v] : `${FONT_LABEL[v]} (not bundled)`,
                  disabled: !has(v, t.bold, t.italic) && v !== t.font,
                }))}
                onChange={(v) => onChange({ font: v })} />
            </Col>
            <Col xs={12} sm={6}>
              <L>Size (pt)</L>
              <InputNumber size="small" min={SIZE_PT_MIN} max={SIZE_PT_MAX} step={0.5} precision={1} value={t.size_pt}
                status={errors.size_pt ? "error" : undefined} style={{ width: "100%" }} aria-label={`${catalog.label} size`}
                onChange={(v) => { if (typeof v === "number") onChange({ size_pt: v }); }} />
              <Err msg={errors.size_pt} />
            </Col>
          </Row>
          <Row gutter={8} align="bottom">
            <Col xs={24} sm={12}>
              <L>Style</L>
              <Checkbox checked={t.bold} disabled={!t.bold && !has(t.font, true, t.italic)} onChange={(e) => onChange({ bold: e.target.checked })}>Bold</Checkbox>
              <Tooltip title={!t.italic && !has(t.font, t.bold, true) ? "No italic face is bundled, so italic text cannot print." : undefined}>
                <Checkbox checked={t.italic} disabled={!t.italic && !has(t.font, t.bold, true)} onChange={(e) => onChange({ italic: e.target.checked })}>Italic</Checkbox>
              </Tooltip>
            </Col>
            <Col xs={24} sm={12}>
              <L>Alignment</L>
              <Segmented<Align> size="small" value={t.align}
                options={[{ value: "left", label: "Left" }, { value: "center", label: "Centre" }, { value: "right", label: "Right" }]}
                onChange={(v) => onChange({ align: v })} />
            </Col>
          </Row>
        </>
      )}
    </div>
  );
}
