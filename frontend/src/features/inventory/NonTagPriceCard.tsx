/**
 * Non-Tag Entry — Product Price & Weight of a NEW entry (owner 2026-12-22, item 9): the same
 * purchase and sale fields as the tagging screens. One MC Type serves the purchase MC and the
 * sale MC; the Purchase Value is calculated (the server calculates and stores it: this only
 * shows the figures, to holders of sale:view_cost); the Sale Wastage defaults to
 * 100 - (Purity + Purchase Wastage) and stays editable. No Less Wt, Pcs Rate, Total Amount or
 * Total P.MC is entered.
 *
 * Pricing (owner 2026-12-24): Weight (default, the above) or Piece Rate, where the Purchase Value and the Sale Value
 * are typed, each the total of the whole entry (all its Pcs); weight, purity, silver rate, wastage and MC are hidden
 * and not sent, as on a Piece item tagged from a purchase. The per-piece figures are shown, never stored.
 */
import { useEffect } from "react";
import { Card, Col, Form, Input, InputNumber, Row, Select, Typography, type FormInstance } from "antd";
import { formatCell } from "@/core/printDocument";
import { SALE_RATE_HELP } from "./purchaseValue";
import { grossWtError } from "./nonTagValidation";
import { saleMcProblem } from "./tagRows";
import { salePriceLabel, salePriceProblem } from "./assetEdit";
import { NON_TAG_MC_TYPES, NON_TAG_PRICING, nonTagCost, nonTagPieceProblems, nonTagSaleWastage, perPiece } from "./nonTagCost";

const reject = (e: string | null) => (e ? Promise.reject(new Error(e)) : Promise.resolve());

export function NewEntryPriceCard({ form, purityValue, showCost }: {
  form: FormInstance; purityValue: string | undefined; showCost: boolean;
}) {
  const gross = Form.useWatch("gross_wt", form);
  const pcs = Form.useWatch("pcs", form);
  const rate = Form.useWatch("purchase_rate", form);
  const wastage = Form.useWatch("wastage", form);
  const mc = Form.useWatch("mc", form);
  const mcType = Form.useWatch("mc_type", form) ?? "/gm";
  const byPiece = Form.useWatch("transaction_type", form) === "piece";
  const pieceValue = Form.useWatch("purchase_value", form);
  const saleValue = Form.useWatch("sale_price", form);
  const purity = Number(purityValue ?? 0);
  const c = nonTagCost({ gross, purity, wastage, rate, mc, mcType, pcs });
  const pureWt = Math.round(((c.netWt * purity) / 100) * 1000) / 1000;
  // The Sale Wastage follows Purity and Purchase Wastage until the user changes it. Above 100 % there is no
  // default (no negative value, no silent 0): the field is left for the user and is then required.
  const defaultWst = nonTagSaleWastage(purity, wastage);
  useEffect(() => {
    if (!form.isFieldTouched("sale_wastage")) form.setFieldValue("sale_wastage", defaultWst ?? undefined);
  }, [purity, wastage]); // eslint-disable-line react-hooks/exhaustive-deps
  const shown = (v: number, dp = 2) => <InputNumber value={Number(v.toFixed(dp))} disabled style={{ width: "100%" }} />;
  const sub = (t: string) => <Typography.Text strong style={{ display: "block", margin: "4px 0 8px", color: "#64748b" }}>{t}</Typography.Text>;

  const pricing = (
    <Col xs={12} md={4}><Form.Item name="transaction_type" label="Pricing" tooltip="Weight: priced from weight, purity and charges. Piece Rate: enter the Purchase Value and the Sale Value of the whole entry.">
      <Select options={NON_TAG_PRICING.map((o) => ({ ...o }))} /></Form.Item></Col>);
  const pcsField = (
    <Col xs={12} md={4}><Form.Item name="pcs" label="Pcs" rules={[{ validator: (_r, v) => reject(Number(v) >= 1 ? null : "Pcs must be at least 1.") }]}>
      <InputNumber min={1} precision={0} style={{ width: "100%" }} /></Form.Item></Col>);

  if (byPiece) {
    const problem = (f: "purchase_value" | "sale_price") => (_r: unknown, v: unknown) => reject(nonTagPieceProblems({
      purchaseValue: f === "purchase_value" ? v : 1, saleValue: f === "sale_price" ? v : 1, pcs: 1 })[f] ?? null);
    const each = (total: unknown) => (Number(pcs) > 1 && Number(total) > 0 ? `₹${formatCell("money", perPiece(total, pcs))} per piece` : undefined);
    return (
      <Card title="Product Price" style={{ marginBottom: 16 }}>
        <Row gutter={16}>{pricing}{pcsField}</Row>
        <Row gutter={16}>
          <Col xs={12} md={6}><Form.Item name="purchase_value" label={`Purchase Value (total${Number(pcs) > 1 ? ` of ${pcs} pcs` : ""})`} required
            tooltip="What the whole entry cost, no GST. Stored exactly as entered." extra={each(pieceValue)} rules={[{ validator: problem("purchase_value") }]}>
            <InputNumber min={0} prefix="₹" style={{ width: "100%" }} /></Form.Item></Col>
          <Col xs={12} md={6}><Form.Item name="sale_price" label={`Sale Value (total${Number(pcs) > 1 ? ` of ${pcs} pcs` : ""})`} required
            tooltip="The selling price of the whole entry; the bill takes it as a fixed Sale Value. The pieces share one Tag Number and are sold together."
            extra={each(saleValue)} rules={[{ validator: problem("sale_price") }]}>
            <InputNumber min={0} prefix="₹" style={{ width: "100%" }} /></Form.Item></Col>
        </Row>
      </Card>
    );
  }

  return (
    <Card title="Product Price & Weight" style={{ marginBottom: 16 }}>
      <Form.Item name="wastage_type" hidden><Input /></Form.Item>
      <Form.Item name="sale_wastage_type" hidden><Input /></Form.Item>
      <Row gutter={16}>
        {pricing}
        {pcsField}
        <Col xs={12} md={4}><Form.Item name="gross_wt" label="Gross Wt (g)" required rules={[{ validator: (_r, v) => reject(grossWtError(v)) }]}>
          <InputNumber step={0.001} min={0} style={{ width: "100%" }} /></Form.Item></Col>
        <Col xs={12} md={4}><Form.Item label="Net Wt (g)" tooltip="= Gross Wt">{shown(c.netWt, 3)}</Form.Item></Col>
        <Col xs={12} md={4}><Form.Item label="Pure Wt (g)">{shown(pureWt, 3)}</Form.Item></Col>
      </Row>
      {sub("Purchase")}
      <Row gutter={16}>
        <Col xs={12} md={4}><Form.Item name="purchase_rate" label="Purchase Silver Rate" required tooltip="Per gram"
          rules={[{ validator: (_r, v) => reject(Number(v) > 0 ? null : "Purchase Silver Rate is required and must be greater than 0.") }]}>
          <InputNumber min={0} prefix="₹" style={{ width: "100%" }} /></Form.Item></Col>
        <Col xs={12} md={4}><Form.Item name="wastage" label="Purchase Wastage (%)"><InputNumber min={0} step={0.001} style={{ width: "100%" }} /></Form.Item></Col>
        <Col xs={12} md={4}><Form.Item name="mc" label="MC"><InputNumber min={0} style={{ width: "100%" }} /></Form.Item></Col>
        <Col xs={12} md={4}><Form.Item name="mc_type" label="MC Type" tooltip="One MC Type for the purchase MC and the sale MC">
          <Select options={NON_TAG_MC_TYPES.map((v) => ({ value: v, label: v }))} /></Form.Item></Col>
        <Col xs={12} md={4}><Form.Item label="Chargeable Wt (g)" tooltip="Net Wt x (Purity + Purchase Wastage) / 100">{shown(c.chargeableWt, 3)}</Form.Item></Col>
      </Row>
      {showCost && (
        <Row gutter={16}>
          <Col xs={12} md={4}><Form.Item label="Metal Value" tooltip="Chargeable Wt x Purchase Silver Rate">{shown(c.metalValue)}</Form.Item></Col>
          <Col xs={12} md={4}><Form.Item label="Purchase MC" tooltip="/gm: MC x Net Wt; /pcs: MC x Pcs; %: % of the Metal Value">{shown(c.mcAmount)}</Form.Item></Col>
          <Col xs={12} md={8}><Form.Item label={`Purchase Value (total${Number(pcs) > 1 ? ` of ${pcs} pcs` : ""})`} tooltip="Metal Value + Purchase MC, no GST. Calculated by the server when saved.">
            <Typography.Text strong>{`₹${formatCell("money", c.purchaseValue)}`}</Typography.Text>
            {Number(pcs) > 1 && <Typography.Text type="secondary"> · {`₹${formatCell("money", c.perPiece)}`} per piece</Typography.Text>}
          </Form.Item></Col>
        </Row>
      )}
      {sub("Sale")}
      <Row gutter={16}>
        <Col xs={12} md={4}><Form.Item name="sale_price" label={salePriceLabel("direct")} required tooltip={SALE_RATE_HELP}
          rules={[{ validator: (_r, v) => reject(salePriceProblem("direct", v)) }]}>
          <InputNumber min={0} prefix="₹" style={{ width: "100%" }} /></Form.Item></Col>
        <Col xs={12} md={4}><Form.Item name="sale_mc" label={`Sale MC (${mcType})`} required dependencies={["sale_price"]}
          rules={[{ validator: (_r, v) => reject(saleMcProblem(typeof v === "number" ? v : null, form.getFieldValue("sale_price"))) }]}>
          <InputNumber min={0} style={{ width: "100%" }} /></Form.Item></Col>
        <Col xs={12} md={4}><Form.Item name="sale_wastage" label="Sale Wastage (%)" tooltip="Defaults to 100 − (Purity + Purchase Wastage); you may change it"
          required={defaultWst === null}
          extra={defaultWst === null ? "Purity + Purchase Wastage is above 100%: no default. Enter the Sale Wastage." : undefined}
          rules={[{ validator: (_r, v) => reject(defaultWst === null && (v === null || v === undefined || v === "")
            ? "Purity + Purchase Wastage is above 100%, so there is no default Sale Wastage: enter it (0 or more)." : null) }]}>
          <InputNumber min={0} step={0.001} style={{ width: "100%" }} /></Form.Item></Col>
      </Row>
    </Card>
  );
}
