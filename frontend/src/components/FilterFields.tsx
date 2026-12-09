import type { ReactNode } from "react";
import { Col, DatePicker, Input, Row } from "antd";
import dayjs from "dayjs";

/** The responsive grid of a list screen's filter panel (ERP-DEV-012). */
export function FilterGrid({ children }: { children: ReactNode }) {
  return <Row gutter={[12, 10]} style={{ marginBottom: 10 }}>{children}</Row>;
}

export function FilterField({ label, children }: { label: string; children: ReactNode }) {
  return (
    <Col xs={24} sm={12} md={8} lg={6} xl={4}>
      <div style={{ fontSize: 12, color: "#5B6B63", marginBottom: 4 }}>{label}</div>
      {children}
    </Col>
  );
}

/** A text filter: trimmed when applied; Enter submits the panel's form. */
export function TextFilter({ value, onChange, placeholder }: {
  value: string; onChange: (v: string) => void; placeholder?: string;
}) {
  return <Input allowClear value={value} placeholder={placeholder} onChange={(e) => onChange(e.target.value)} />;
}

/** A date filter: shown as DD-MM-YYYY, held as an ISO date ("" when empty). */
export function DateFilter({ value, onChange, status }: {
  value: string; onChange: (v: string) => void; status?: "error";
}) {
  return (
    <DatePicker
      style={{ width: "100%" }}
      format="DD-MM-YYYY"
      status={status}
      value={value ? dayjs(value) : null}
      onChange={(d) => onChange(d ? d.format("YYYY-MM-DD") : "")}
    />
  );
}
