import { Descriptions, Modal } from "antd";
import type { Customer } from "./api";

interface Props {
  customer: Customer | null;
  open: boolean;
  onClose: () => void;
}

export function ReferralDetailsModal({ customer, open, onClose }: Props) {
  return (
    <Modal
      title={customer ? `Referral Details — ${customer.name}` : "Referral Details"}
      open={open}
      onCancel={onClose}
      footer={null}
      width={520}
    >
      {customer && (
        <Descriptions bordered column={1} size="middle">
          <Descriptions.Item label="Referred By">
            {customer.referred_by?.label ?? "—"}
          </Descriptions.Item>
          <Descriptions.Item label="Referrer Name">
            {customer.referrer_name || "—"}
          </Descriptions.Item>
          <Descriptions.Item label="Referrer Mobile">
            {customer.referrer_mobile || "—"}
          </Descriptions.Item>
          <Descriptions.Item label="Referral Count">
            {customer.referral_count}
          </Descriptions.Item>
          <Descriptions.Item label="Referral Points">
            {customer.referral_points}
          </Descriptions.Item>
          <Descriptions.Item label="Referral Value">
            ₹{Number(customer.referral_value).toLocaleString("en-IN")}
          </Descriptions.Item>
        </Descriptions>
      )}
    </Modal>
  );
}
