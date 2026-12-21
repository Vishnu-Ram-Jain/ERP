/**
 * P5: read-only views of the schema-2 physical block (locked in the Tag Print Configuration) and of
 * the server's physical readiness. Nothing here is editable or computed in the browser: the server
 * derives readiness from the saved version on every request.
 */
import { Alert, Card, Descriptions, Space, Tag, Typography } from "antd";
import { LIMITED_NOTICE, PILOT_NOTICE } from "./printFlow";
import {
  GEOMETRY_MEASUREMENT_KEYS, type GeometryMeasurementKey, type LayoutInput, type LayoutKey, type Measurement,
  type Physical, type PhysicalV1, type ReadinessOut, type ReadinessState,
} from "./types";

export const GEOMETRY_LABELS: Record<GeometryMeasurementKey, string> = {
  liner_width_mm: "Liner (roll) width",
  body_offset_x_mm: "Body offset from liner edge",
  tag_width_mm: "Tag width (across the head)",
  tag_height_mm: "Tag height (feed direction)",
  body_width_mm: "Body width",
  body_height_mm: "Body height",
  tail_length_mm: "Tail length",
  tail_width_mm: "Tail width",
  tail_offset_mm: "Tail offset",
  corner_radius_mm: "Corner radius",
  flag_split_mm: "Flag split",
  gap_mm: "Gap between tags",
  pitch_mm: "Pitch",
};

export const LAYOUT_LABELS: Record<LayoutKey, string> = {
  margin_left_mm: "Margin left",
  margin_right_mm: "Margin right",
  margin_top_mm: "Margin top",
  margin_bottom_mm: "Margin bottom",
  keepout_width_mm: "Keep-out band width",
};

const STATUS_COLOR: Record<Measurement["status"], string> = { measured: "green", estimated: "gold", unconfirmed: "red" };

export function measurementText(m: Measurement | null) {
  if (m === null) return <Typography.Text type="secondary">Not measured</Typography.Text>;
  const value = m.value_range_mm ? `${m.value_range_mm[0]}–${m.value_range_mm[1]} mm` : `${m.value_mm} mm`;
  return (
    <Space size={6} wrap>
      <span>{value}</span>
      <Tag color={STATUS_COLOR[m.status]}>{m.status}</Tag>
      {m.method?.instrument && <Typography.Text type="secondary" style={{ fontSize: 12 }}>{m.method.instrument === "photo_estimate" ? "estimated from the supplied photographs, not instrument-measured" : m.method.instrument.replace(/_/g, " ")}</Typography.Text>}
    </Space>
  );
}

const V1_ROWS: { key: keyof PhysicalV1; label: string }[] = [
  { key: "label_width_mm", label: "Label width" },
  { key: "label_height_mm", label: "Label height" },
  { key: "flag_split_mm", label: "Flag split" },
  { key: "gap_mm", label: "Gap between labels" },
  { key: "offset_x_mm", label: "Printer offset X" },
  { key: "offset_y_mm", label: "Printer offset Y" },
];

export function approvalOf(v: LayoutInput | null): "candidate" | "owner_approved" | null {
  return v === null ? null : v.approval ?? "candidate";
}

/**
 * The tag stock and its provenance, LOCKED: shown, never edited; the server refuses any change to a
 * recorded owner baseline. The margins and the printer have their own forms (`SettingsCards.tsx`).
 */
export function PhysicalLocked({ physical, legacy }: { physical: Physical; legacy: PhysicalV1 | null }) {
  const g = physical.geometry;
  return (
    <Card size="small" title={<Space>Tag stock <Tag color="default">Locked</Tag></Space>} style={{ marginBottom: 12 }}>
      <Alert type="info" showIcon style={{ marginBottom: 8 }}
        message="The tag's physical dimensions cannot be changed." />
      {legacy && (
        <Alert type="warning" showIcon style={{ marginBottom: 8 }}
          message="The latest saved version uses the old settings format (schema 1)."
          description={
            <div>
              <p style={{ margin: "0 0 6px" }}>
                It is shown here converted to the current format. Its gap value is carried over as <b>unconfirmed</b> and
                its other sizes are not used, because the old format did not record how they were measured.
              </p>
              <Descriptions size="small" column={{ xs: 1, sm: 2 }} bordered
                items={V1_ROWS.map((r) => ({ key: r.key, label: `${r.label} (old)`,
                  children: legacy[r.key] === null ? <Typography.Text type="secondary">Not set</Typography.Text> : `${legacy[r.key]} mm` }))} />
            </div>
          } />
      )}
      <Descriptions size="small" column={1} bordered title={<span style={{ fontSize: 13 }}>Tag stock (provenance as recorded)</span>}
        items={[
          ...GEOMETRY_MEASUREMENT_KEYS.filter((k) => g[k] !== null || k !== "tail_offset_mm").map((k) => ({ key: k, label: GEOMETRY_LABELS[k], children: measurementText(g[k]) })),
          { key: "tail", label: "Tail", children: g.tail_direction ? `${g.tail_direction}${g.tail_alignment ? `, ${g.tail_alignment}` : ""}` : <Typography.Text type="secondary">Not set</Typography.Text> },
          { key: "split_kind", label: "Line on the body", children: g.split_kind === "unknown_line"
            ? "Unidentified line: its physical nature is not assumed; protected by the keep-out band"
            : g.split_kind ?? <Typography.Text type="secondary">Not set</Typography.Text> },
        ]} />
    </Card>
  );
}

const STATE_VIEW: Record<ReadinessState, { color: string; text: string }> = {
  BLOCKED: { color: "red", text: "Blocked: no printing" },
  TEST_ONLY_ALLOWED: { color: "orange", text: "TEST ONLY labels allowed" },
  REAL_PRINT_ALLOWED: { color: "green", text: "Real labels allowed" },
};

export function ReadinessPanel({ readiness, loading, error }: { readiness?: ReadinessOut; loading: boolean; error: string | null }) {
  return (
    <Card size="small" title="Printing readiness (saved version)" loading={loading} style={{ marginBottom: 12 }}>
      {error && <Alert type="error" showIcon message={`Could not load the printing readiness: ${error}`} />}
      {readiness && (
        <Space direction="vertical" size={6} style={{ width: "100%" }}>
          <Space wrap>
            {readiness.state === "REAL_PRINT_ALLOWED" && !readiness.real_print_allowed
              ? <Tag color="orange">Real labels paused</Tag>
              : <Tag color={STATE_VIEW[readiness.state].color}>{STATE_VIEW[readiness.state].text}</Tag>}
            <Typography.Text type="secondary">Version {readiness.config_version}</Typography.Text>
            {readiness.confirmation
              ? <Tag color="green">Measurements confirmed (P0)</Tag>
              : <Tag>Measurements not confirmed (P0)</Tag>}
            {readiness.acceptance
              ? <Tag color={readiness.acceptance.scope === "limited" ? "gold" : "green"}>
                  {readiness.acceptance.scope === "limited" ? LIMITED_NOTICE : "Printing accepted (P6)"}</Tag>
              : <Tag>{readiness.p6_required ? "Printing not accepted (P6)" : "P6 not recorded (not required)"}</Tag>}
          </Space>
          {readiness.pilot?.status === "open" && (
            <Alert type="warning" showIcon style={{ fontSize: 12 }}
              message={`Pilot: ${readiness.pilot.requested} of ${readiness.pilot.limit} real labels used. ${PILOT_NOTICE}.`} />
          )}
          {readiness.blockers.map((b, i) => (
            <Alert key={`${b.code}-${i}`} type={b.real_print_only ? "warning" : "error"} showIcon style={{ fontSize: 12 }}
              message={b.message} />
          ))}
          {!readiness.renderer.text_fit_validated && (
            <Alert type="warning" showIcon style={{ fontSize: 12 }}
              message="Text fit cannot be checked yet: the label font has not been installed. Printing stays refused until it is." />
          )}
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>
            The server checks this again for every print, test label and repeated request; this panel is information only.
          </Typography.Text>
        </Space>
      )}
    </Card>
  );
}
