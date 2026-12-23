/** Choose a customer (type-ahead) or add one on the spot. Shared by Add Sale and Product Orders. */
import { useMemo, useState } from "react";
import { App, Form, Input, Modal, Select } from "antd";
import { useQuery } from "@tanstack/react-query";
import { errorMessage } from "@/core/api";
import { isValidGstin, normaliseGstin } from "@/features/sales/saleRules";
import { notSavedMessage, useWhatsAppCapture } from "@/features/whatsapp/WhatsAppCapture";
import { fetchCustomersPage, useCreateCustomer, type Customer } from "./api";

export type Party = { id: number; name: string; mobile: string; gstin: string };

const toParty = (c: Customer): Party => ({ id: c.id, name: c.name, mobile: c.mobile, gstin: c.gstin ?? "" });

export function CustomerPicker({ value, onChange }: { value: Party | null; onChange: (c: Party | null) => void }) {
  const [term, setTerm] = useState("");
  const { data, isFetching } = useQuery({
    queryKey: ["customer-picker", term],
    queryFn: () => fetchCustomersPage({ search: term || undefined, page: 1, pageSize: 20 }),
    enabled: term.trim().length >= 2,
    staleTime: 30_000,
  });
  const options = useMemo(() => {
    const items = (data?.items ?? []).map(toParty);
    if (value && !items.some((x) => x.id === value.id)) items.unshift(value);
    return items;
  }, [data, value]);
  return (
    <Select showSearch allowClear style={{ width: "100%" }} placeholder="Type 2+ letters of name, mobile or code" filterOption={false}
      loading={isFetching} value={value?.id} onSearch={setTerm} onClear={() => onChange(null)}
      notFoundContent={term.trim().length < 2 ? "Type to search" : "No customer found"}
      onChange={(id) => onChange(options.find((x) => x.id === id) ?? null)}
      options={options.map((c) => ({ value: c.id, label: `${c.name} · ${c.mobile}` }))} />
  );
}

export function NewCustomerModal({ open, onClose, onCreated }: { open: boolean; onClose: () => void; onCreated: (c: Party) => void }) {
  const [form] = Form.useForm();
  const create = useCreateCustomer();
  const { message } = App.useApp();
  const wa = useWhatsAppCapture(Form.useWatch("mobile", form));
  async function submit() {
    const v = await form.validateFields();
    if (wa.result.kind === "error") { message.error(wa.result.message); return; }
    try {
      const c = await create.mutateAsync({ ...v, gstin: normaliseGstin(v.gstin ?? "") });
      message.success(`Customer ${c.name} added`);
      const notSaved = await wa.afterCreate(c.id);
      if (notSaved) message.warning(notSavedMessage(notSaved), 8);
      form.resetFields();
      wa.reset();
      onCreated(toParty(c));
    } catch (e) { message.error(errorMessage(e)); }
  }
  return (
    <Modal open={open} title="New Customer" onCancel={onClose} onOk={submit} okText="Add Customer" confirmLoading={create.isPending} destroyOnClose>
      <Form form={form} layout="vertical">
        <Form.Item name="name" label="Name" rules={[{ required: true, whitespace: true }]}><Input /></Form.Item>
        <Form.Item name="mobile" label="Mobile" rules={[{ required: true, pattern: /^\+?[0-9 ]{10,15}$/, message: "Enter a 10-digit mobile number" }]}><Input /></Form.Item>
        {wa.field}
        <Form.Item name="pincode" label="Pincode" rules={[{ pattern: /^\d{6}$/, message: "Enter a 6-digit pincode" }]}><Input placeholder="Optional" /></Form.Item>
        <Form.Item name="address" label="Address"><Input.TextArea rows={2} /></Form.Item>
        <Form.Item name="gstin" label="GSTIN" rules={[{ validator: (_r, v: string) => (!v || isValidGstin(v) ? Promise.resolve() : Promise.reject(new Error("Enter a valid 15-character GSTIN"))) }]}>
          <Input maxLength={15} placeholder="Optional" />
        </Form.Item>
      </Form>
    </Modal>
  );
}
