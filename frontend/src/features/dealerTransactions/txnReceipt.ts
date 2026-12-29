/**
 * The printed voucher of a Dealer Transaction (owner 2026-12-22): a Payment Voucher when the shop pays the dealer,
 * a Receipt when the dealer pays the shop, a Set-off Note when two open amounts are set off (nothing changes hands). Money and metal are shown apart: the money handed over by mode and the
 * value it settles; the metal handed over (gross, purity, pure) and the metal it settles; and any conversion (value
 * settled with metal, metal settled with money) with its rate. It prints the transaction's current version and says
 * when it was amended or cancelled. Pure (unit-tested); drawn by DealerVoucherPage.
 */

// The fields of a Dealer Transaction (DealerTxnDetail in ./api) this module reads; structural, no API client.
interface VoucherTxn {
  txn_no: string; txn_date: string; dealer_name: string; short_code: string; direction: "pay" | "receive" | "adjust";
  status: string; remark: string; cancel_reason: string; cancelled_at: string | null; version: number;
  current: {
    conversion_rate: string | null;
    allocations: { ref: string; value_by_money: string; value_by_metal: string; value_by_gst?: string; metal_by_metal: string; metal_by_money: string; conversion_rate: string | null; side?: string | null }[];
    payments: { mode: string; amount: string; reference: string }[];
    metals: { gross_wt: string; purity_pct: string; pure_wt: string }[];
  };
}

export interface DealerVoucher {
  title: "Payment Voucher" | "Receipt" | "Set-off Note";
  pay: boolean;
  setOff: boolean;                     // Adjust: no money and no metal change hands
  txnNo: string; date: string; version: number;
  dealer: string; code: string;
  money: { mode: string; amount: string; reference: string }[];
  moneyTotal: string;
  metals: { gross: string; purity: string; pure: string }[];
  metalPure: string;
  rows: { ref: string; valueByMoney: string; valueByMetal: string; valueByGst: string; metalByMetal: string; metalByMoney: string; rate: string | null; owedBy: string }[];
  totals: { valueByMoney: string; valueByMetal: string; valueByGst: string; metalByMetal: string; metalByMoney: string; value: string; metal: string };
  conversion: boolean;                 // any value settled with metal or metal settled with money
  rate: string | null;
  remark: string;
  cancelled: { reason: string; at: string | null } | null;
}

const n = (v: string | null | undefined) => Number(v ?? 0) || 0;
const m2 = (v: number) => (Math.round(v * 100) / 100).toFixed(2);
const w3 = (v: number) => (Math.round(v * 1000) / 1000).toFixed(3);
const sum = <T>(xs: T[], f: (x: T) => number) => xs.reduce((t, x) => t + f(x), 0);

export function dealerVoucher(t: VoucherTxn): DealerVoucher {
  const v = t.current;
  const a = v.allocations;
  const setOff = t.direction === "adjust";
  const one = setOff ? a.filter((x) => x.side === "credit") : a;       // both sides are equal: what was set off counts once
  const totals = {
    valueByMoney: m2(sum(a, (x) => n(x.value_by_money))), valueByMetal: m2(sum(a, (x) => n(x.value_by_metal))),
    valueByGst: m2(sum(a, (x) => n(x.value_by_gst))),               // GST of the silver (GST Phase 1B)
    metalByMetal: w3(sum(a, (x) => n(x.metal_by_metal))), metalByMoney: w3(sum(a, (x) => n(x.metal_by_money))),
    value: m2(sum(one, (x) => n(x.value_by_money) + n(x.value_by_metal) + n(x.value_by_gst))), metal: w3(sum(one, (x) => n(x.metal_by_metal) + n(x.metal_by_money))),
  };
  return {
    title: setOff ? "Set-off Note" : t.direction === "pay" ? "Payment Voucher" : "Receipt", pay: t.direction === "pay", setOff,
    txnNo: t.txn_no, date: t.txn_date, version: t.version, dealer: t.dealer_name, code: t.short_code,
    money: v.payments.map((p) => ({ mode: p.mode, amount: m2(n(p.amount)), reference: p.reference })),
    moneyTotal: m2(sum(v.payments, (p) => n(p.amount))),
    metals: v.metals.map((x) => ({ gross: w3(n(x.gross_wt)), purity: n(x.purity_pct).toFixed(2), pure: w3(n(x.pure_wt)) })),
    metalPure: w3(sum(v.metals, (x) => n(x.pure_wt))),
    rows: a.map((x) => ({
      ref: x.ref, valueByMoney: m2(n(x.value_by_money)), valueByMetal: m2(n(x.value_by_metal)), valueByGst: m2(n(x.value_by_gst)),
      metalByMetal: w3(n(x.metal_by_metal)), metalByMoney: w3(n(x.metal_by_money)), rate: x.conversion_rate ?? null,
      owedBy: !setOff ? "" : x.side === "credit" ? "The shop" : "The dealer",
    })),
    totals,
    conversion: n(totals.valueByMetal) > 0 || n(totals.metalByMoney) > 0,
    rate: v.conversion_rate,
    remark: t.remark,
    cancelled: t.status === "cancelled" ? { reason: t.cancel_reason, at: t.cancelled_at } : null,
  };
}
