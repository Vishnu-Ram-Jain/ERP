import { Col, Form, Input, Select } from "antd";
import { gstinProblem, gstinState, normaliseGstin, REG_TYPE_OPTIONS } from "@/core/gstin";
import { useStateOptions } from "@/features/gst/api";

/** GSTIN, GST registration type and State of a customer or dealer (GST Phase 1A). A new or changed GSTIN is checked in
 *  full and fills the State; a value that is not changed never blocks the save. */
export function GstFields({ gstinField, stored, md, note }: { gstinField: "gstin" | "gstin_number"; stored?: string; md: number; note?: string }) {
  const form = Form.useFormInstance();
  const states = useStateOptions();
  return (<>
    <Col xs={24} md={md}>
      <Form.Item name={gstinField} label="GSTIN" extra={note} normalize={(v: string) => normaliseGstin(v ?? "")}
        rules={[{ validator: (_r, v: string) => { const why = gstinProblem(v, stored); return why ? Promise.reject(new Error(why)) : Promise.resolve(); } }]}>
        <Input placeholder="Optional" maxLength={20}
          onChange={(e) => { const code = gstinState(e.target.value); if (code) form.setFieldValue("state_code", code); }} />
      </Form.Item>
    </Col>
    <Col xs={24} md={md}>
      <Form.Item name="gst_reg_type" label="GST Registration Type"><Select allowClear placeholder="Not known yet" options={REG_TYPE_OPTIONS} /></Form.Item>
    </Col>
    <Col xs={24} md={md}>
      <Form.Item name="state_code" label="State for GST"><Select allowClear showSearch optionFilterProp="label" placeholder="From the GSTIN or the State" options={states} /></Form.Item>
    </Col>
  </>);
}
/** An empty choice is sent as "" so it is cleared; ``undefined`` would be left out and keep the stored value. */
export const gstPayload = (v: Record<string, unknown>) => ({ state_code: v.state_code ?? "", gst_reg_type: v.gst_reg_type ?? "" });
