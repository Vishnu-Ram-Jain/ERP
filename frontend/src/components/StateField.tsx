import { Form, Input, Select, type FormInstance } from "antd";
import { gstinState } from "@/core/gstin";
import { codeOfState, isIndia } from "@/core/states";
import { useGstStates } from "@/features/gst/api";

/** The States by name, for a drop-down that saves or filters by the name. */
export function useStateNames() {
  const { data } = useGstStates();
  return Object.values(data ?? {}).sort((a, b) => a.localeCompare(b)).map((name) => ({ value: name, label: name }));
}

/** Puts a State in the form. *State for GST* follows it, unless a GSTIN already says it. */
export function useSetState(form: FormInstance, gstinField?: "gstin" | "gstin_number") {
  const { data } = useGstStates();
  return (name: string | undefined) => {
    form.setFieldValue("state", name);
    if (gstinField && !gstinState(form.getFieldValue(gstinField))) form.setFieldValue("state_code", codeOfState(data ?? {}, name));
  };
}

/** The State of a customer, dealer or employee. A State saved in another spelling stays until one is chosen. */
export function StateField({ countryField, gstinField, required }: {
  countryField: "country" | "home_country"; gstinField?: "gstin" | "gstin_number"; required?: boolean;
}) {
  const form = Form.useFormInstance();
  const listed = isIndia(Form.useWatch(countryField, form));
  const names = useStateNames();
  const setState = useSetState(form, gstinField);
  return (
    <Form.Item name="state" label="State" rules={required ? [{ required: true }] : undefined}
      getValueProps={(v) => ({ value: listed ? v || undefined : v })} normalize={(v) => v ?? ""}>
      {listed ? <Select showSearch allowClear optionFilterProp="label" placeholder="Choose the State" options={names} onChange={setState} />
        : <Input onChange={(e) => setState(e.target.value)} />}
    </Form.Item>
  );
}
