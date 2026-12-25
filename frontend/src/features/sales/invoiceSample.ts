import dayjs from "dayjs";
import type { Invoice } from "./invoiceTypes.ts";

/** Sample data for the settings preview (no real bill). */
export const SAMPLE_INVOICE: Invoice = {
  bill_no: "S2627-00001", bill_date: dayjs().format("YYYY-MM-DD"), bill_time: "1:27 PM", status: "active", cancelled_at: null, party_type: "customer",
  b2b: false, supply: "intra", seller: { name: "", address: "", gstin: "" },
  buyer: { name: "Sample Customer", code: "MCUST000001", mobile: "9876543210", address: "Manikonda, Hyderabad", state: "Telangana", gstin: "" },
  silver_rate: "185.00", cgst_rate: "1.500", sgst_rate: "1.500", igst_rate: "0.000",
  lines: [
    { serial: 1, tag: "TRG0001", category: "Rings", description: "Silver ring", hsn: "711311", purity: "92.5", pcs: 1, gross_wt: "6.000", net_wt: "6.000", rate: "171.13", wastage: "5", wastage_type: "%", wastage_wt: "0.300", sale_mc: "15", mc_type: "/gm", mc_value: "90.00", pricing: "calculated", sale_value: "1168.12", discount: "0.00", amount: "1168.12", delivered: true },
    { serial: 2, tag: "TPC0001", category: "Gifts", description: "Silver coin", hsn: "711311", purity: null, pcs: 1, gross_wt: "0.000", net_wt: "0.000", rate: null, wastage: "0", wastage_type: "", wastage_wt: "0.000", sale_mc: "0", mc_type: "", mc_value: "0.00", pricing: "fixed", sale_value: "500.00", discount: "0.00", amount: "500.00", delivered: true },
  ],
  exchange: [{ serial: 1, description: "Old anklets", gross_wt: "10.000", less_wt: "0.500", net_wt: "9.500", purity_pct: "80.000", rate_per_g: "148.00", value: "1406.00" }],
  payments: [{ date: dayjs().format("YYYY-MM-DD"), kind: "payment", mode: "UPI", amount: "200.00", reference: "UPI 12345" }],
  subtotal: "1668.12", line_discount: "0.00", bill_discount: "33.36", taxable_value: "1634.76", cgst: "24.52", sgst: "24.52", igst: "0.00",
  bill_total: "1683.80", exchange_value: "1406.00", net_payable: "277.80", exchange_excess: "0.00", amount_paid: "200.00", credit_used: "0.00",
  employee_name: "Sales person",
  amount_due: "77.80", due_date: dayjs().add(30, "day").format("YYYY-MM-DD"), excess_settlement: "", excess_payout_mode: "",
  payment_status: "partly_paid", delivery_status: "delivered",
};
