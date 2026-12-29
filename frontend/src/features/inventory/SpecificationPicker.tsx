import { Form, Select, Space, Tag } from "antd";
import { useSpecificationChoices } from "@/features/products/api";
import { addSpecification, specificationText, type Specification } from "./assetEdit";

/** The specifications of a piece, chosen from Products → Master Data → Specifications (owner 2026-12-29). The piece keeps
 *  its own copy: what it already has stays, also when the entry was changed or is no longer active. */
export function SpecificationPicker({ value, onChange }: { value?: Specification[]; onChange?: (v: Specification[]) => void }) {
  const form = Form.useFormInstance();
  const { data, isFetching, isError } = useSpecificationChoices({
    product_type_id: Form.useWatch("product_type_id", form), category_id: Form.useWatch("category_id", form),
    subcategory_id: Form.useWatch("subcategory_id", form) });
  const { status, errors } = Form.Item.useStatus();
  const chosen = value ?? [];
  const taken = new Set(chosen.map(specificationText));
  const choices = (data ?? []).filter((s) => !taken.has(specificationText(s)));
  return (
    <Space direction="vertical" style={{ width: "100%" }}>
      {chosen.length > 0 && <div>{chosen.map((s, i) => (
        <Tag key={`${i}-${specificationText(s)}`} closable style={{ marginBottom: 4 }}
          onClose={(e) => { e.preventDefault(); onChange?.(chosen.filter((_x, n) => n !== i)); }}>{specificationText(s)}</Tag>
      ))}</div>}
      <Select<number> showSearch optionFilterProp="label" style={{ width: "100%", maxWidth: 420 }} placeholder="Choose a specification"
        value={null as unknown as number} loading={isFetching} status={status === "error" ? "error" : undefined} aria-label="Choose a specification"
        options={choices.map((s) => ({ value: s.id, label: specificationText(s) }))}
        notFoundContent={isError ? "The list could not be loaded." : (data ?? []).length ? "All of them are chosen."
          : "None for this subcategory. Add one under Products → Master Data → Specifications."}
        onChange={(id) => { const s = choices.find((x) => x.id === id); if (s) onChange?.(addSpecification(chosen, s)); }} />
      {errors.map((e, i) => <div key={i} style={{ color: "#dc2626" }}>{e}</div>)}
    </Space>
  );
}
