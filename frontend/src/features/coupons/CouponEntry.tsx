import { useState } from "react";
import { Alert, Button, Input, Space, Tag, Typography } from "antd";
import { errorMessage } from "@/core/api";
import { fmtDate, fmtMoney } from "@/features/sales/SalesListPage";
import { useCheckCoupon, type CouponCheckBody } from "./api";
import type { CouponOffer } from "./couponRules";

/** The coupon of a new bill, in the Payments card but not a payment. Apply asks the server; saving the bill checks again. */
export function CouponEntry({ coupon, onChange, problem, bill }: {
  coupon: CouponOffer | null;
  onChange: (c: CouponOffer | null) => void;
  /** Why the applied coupon no longer fits the bill; Save waits. */
  problem: string | null;
  bill: Omit<CouponCheckBody, "code">;
}) {
  const [code, setCode] = useState("");
  const check = useCheckCoupon();
  const ready = code.trim() !== "" && Number(bill.subtotal) > 0;

  function apply() {
    if (!ready || check.isPending) return;
    check.mutate({ ...bill, code: code.trim() }, { onSuccess: (offer) => { setCode(""); onChange(offer); } });
  }

  return (
    <div style={{ marginBottom: 12, paddingBottom: 12, borderBottom: "1px solid #f1f5f9" }}>
      {coupon ? (
        <Space wrap>
          <Tag color="purple" style={{ fontFamily: "Consolas, monospace", fontSize: 13 }}>{coupon.code}</Tag>
          <span><b>₹{fmtMoney(coupon.amount)}</b> off{coupon.description && ` · ${coupon.description}`} · valid until {fmtDate(coupon.valid_until)}</span>
          <Button size="small" onClick={() => onChange(null)}>Remove</Button>
        </Space>
      ) : (
        <Space wrap>
          <Space.Compact>
            <Input style={{ width: 220 }} placeholder="Coupon Code" aria-label="Coupon Code" maxLength={40} value={code}
              status={check.isError ? "error" : undefined}
              onChange={(e) => { setCode(e.target.value); check.reset(); }} onPressEnter={apply} />
            <Button disabled={!ready} loading={check.isPending} onClick={apply}>Apply</Button>
          </Space.Compact>
          {code.trim() !== "" && !(Number(bill.subtotal) > 0) && <Typography.Text type="secondary">Add the items first.</Typography.Text>}
        </Space>
      )}
      {!coupon && check.isError && <Alert type="error" showIcon message={errorMessage(check.error)} style={{ marginTop: 6 }} />}
      {coupon && problem && <Alert type="warning" showIcon message={problem} style={{ marginTop: 6 }} />}
    </div>
  );
}
