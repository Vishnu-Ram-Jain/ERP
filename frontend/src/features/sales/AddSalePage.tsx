import { useEffect, useRef, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import {
  Alert, App, Button, Card, Checkbox, Col, DatePicker, Input, InputNumber, Modal, Row, Segmented, Select, Space,
  Table, Tag, Tooltip, Typography,
} from "antd";
import { DeleteOutlined, PlusOutlined, PrinterOutlined, SaveOutlined, ScanOutlined, UserAddOutlined } from "@ant-design/icons";
import dayjs from "dayjs";
import { useAuth } from "@/core/auth";
import { errorMessage } from "@/core/api";
import { gstinProblem } from "@/core/gstin";
import { CustomerPicker, NewCustomerModal, type Party } from "@/features/customers/CustomerPicker";
import { useDealerPicker } from "@/features/dealerTransactions/api";
import { useCreateCouponBill } from "@/features/coupons/api";
import { CouponEntry } from "@/features/coupons/CouponEntry";
import { couponLabel, couponProblem, couponShares, type CouponOffer } from "@/features/coupons/couponRules";
import { useBuyerState, useRegisterState, useStateOptions } from "@/features/gst/api";
import { DELIVERY_MODES, suggestSupply, SUPPLY_LABEL, type DeliveryMode } from "@/features/gst/supplyRules";
import { newIdempotencyKey } from "@/features/inventory/api";
import { useOpenDisbursements, useSchemeQuote } from "@/features/schemes/api";
import { ChitEntry, type ChitChoice } from "@/features/schemes/ChitEntry";
import { chitAmountProblem, chitLineOff, chitProblem, quotePaise } from "@/features/schemes/schemeRules";
import { useDebouncedValue } from "@/core/useDebouncedValue";
import { useOrderDelivery, type DeliveryLine } from "@/features/orders/api";
import { cleanRows, MoneyRows } from "@/features/orders/OrderParts";
import { moneyRowProblems, orderTotals, repairTotals, splitAdvance, startingPrices } from "@/features/orders/orderRules";
import { useCategoryOptions, useSubcategoryOptions } from "@/features/products/api";
import { fetchOwnProduct, fetchSellable, useCreateSale, useCustomerBalance, useSaleContext, useSalesConfig, type OwnProduct, type SellablePiece } from "./api";
import { InventoryFormPage } from "@/features/inventory/InventoryFormPage";
import {
  allocate, ownExchangeRow, CUSTOMER_BALANCE, MONEY_MODES, defaultExchangeRate, exchangeRow, formatMg, formatPaise, lineDiscount,
  belowCost, markup, nonTagState, normaliseGstin, paise, priceEditBody, repriceLine, type PriceEdit, paymentProblems, PAYOUT_MODES, defaultDueDate, dueDateProblem, paymentStatus, priceLine, totals, type DiscountMode, type PaymentRow,
  type Supply,
} from "./saleRules";
import { customerBalanceText } from "./CustomerSalesTabs";
import { fmtMoney } from "./SalesListPage";
import { GstInCost } from "./GstInCost";

const L = ({ children }: { children: React.ReactNode }) => <div style={{ fontSize: 12, color: "#64748b", marginBottom: 4 }}>{children}</div>;
const rs = (p: number) => `₹${fmtMoney(formatPaise(p))}`;

interface Line { piece: SellablePiece; delivered: boolean; discount_type: "pct" | "amount"; discount_value: string;
  /** Owner 2026-12-24: this sale's Sale MC or Sale Value, edited (the asset keeps its own). */
  edit?: PriceEdit }
interface ExRow {
  category_id: number | null; subcategory_id: number | null; gross_wt: string; less_wt: string;
  purity_pct: string; rate_per_g: string; rateTouched: boolean;
  /** ERP-DEV-075: "Our Product" row: the shop's own piece, found by Tag Number. */
  own?: OwnProduct;
}
const EMPTY_EX: ExRow = { category_id: null, subcategory_id: null, gross_wt: "", less_wt: "", purity_pct: "", rate_per_g: "", rateTouched: false };

/** A reserved piece of a Product Order as a bill line; its price is entered at delivery. */
const orderPiece = (l: DeliveryLine): SellablePiece => ({
  product_id: l.product_id, tag_number: l.tag_number, item_name: l.item_name, category_name: l.category_name, subcategory_name: l.subcategory_name,
  hsn_code: l.hsn_code, transaction_type: l.transaction_type, purity: null, purity_label: l.purity_label, gross_wt: l.gross_wt, net_wt: l.net_wt,
  purchase_value: l.purchase_value, gst_cost: l.gst_cost, cost_visible: false,
} as unknown as SellablePiece);

/** /sales/add: a new bill; with ?order=<id>, the delivery of a Product Order (its pieces only, a final price for
 *  each including GST, the advance deducted by the server). A Repair order's bill has no pieces: only the Amount
 *  Charged, with 18 % GST added. The server prices it again; its figures are the ones saved. */
export function AddSalePage() {
  const navigate = useNavigate();
  const { can } = useAuth();
  const { message, modal } = App.useApp();
  const [billDate, setBillDate] = useState(dayjs().format("YYYY-MM-DD"));
  const [partyType, setPartyType] = useState<"customer" | "dealer">("customer");
  const [customer, setCustomer] = useState<Party | null>(null);
  const [dealerId, setDealerId] = useState<number | null>(null);
  const [b2b, setB2b] = useState(false);
  const [buyerGstin, setBuyerGstin] = useState("");
  // GST Phase 1B: from the start of the GST register the tax type follows the place of supply; another needs a reason.
  const [chosenSupply, setSupply] = useState<Supply | null>(null);
  const [supplyReason, setSupplyReason] = useState("");
  const [deliveryMode, setDeliveryMode] = useState<DeliveryMode>("collected");
  const [deliveryAddress, setDeliveryAddress] = useState("");
  const [deliveryState, setDeliveryState] = useState<string | null>(null);
  const register = useRegisterState(billDate).data;
  const taxDocuments = Boolean(register?.active);
  const states = useStateOptions();
  const [silverRate, setSilverRate] = useState("");
  const [rateTouched, setRateTouched] = useState(false);
  const [lines, setLines] = useState<Line[]>([]);
  const [scan, setScan] = useState("");
  const [scanning, setScanning] = useState(false);
  // Non-Tag Entry from Add Sale (owner 2026-12-24): on only when Settings → Sales Configuration allows it and the user
  // may create stock; the server checks both again.
  const [nonTagOpen, setNonTagOpen] = useState(false);
  const salesConfig = useSalesConfig();
  const nonTag = nonTagState(Boolean(salesConfig.data?.settings.allow_non_tag_entry), can("inventory:create"));
  const [exchange, setExchange] = useState<ExRow[]>([]);
  const [mode, setMode] = useState<DiscountMode>("none");
  const [discountPct, setDiscountPct] = useState("");
  const [finalAmount, setFinalAmount] = useState("");
  const [payments, setPayments] = useState<PaymentRow[]>([]);
  const [remark, setRemark] = useState("");
  // ERP-DEV-067: the employee who made the sale (required; Billed By is the signed-in user).
  const [seller, setEmployeeId] = useState<number | null>(null);
  const [ownTag, setOwnTag] = useState("");
  const [ownLoading, setOwnLoading] = useState(false);
  // Owner 2026-12-12: a Due Date for an amount left due (default bill date + 30), and the
  // choice of how an exchange excess is settled (credited to the account, or paid out).
  const [dueDate, setDueDate] = useState<string | null>(null);
  const [excessSettlement, setExcessSettlement] = useState<"credit" | "cash">("credit");
  const [payoutMode, setPayoutMode] = useState<string>("Cash");
  const [newCustomerOpen, setNewCustomerOpen] = useState(false);
  // ERP-DEV-094: a coupon comes off the goods before GST, shared over the lines; it is never a payment.
  const [coupon, setCoupon] = useState<CouponOffer | null>(null);
  // Savings Scheme (Batch C): a disbursement pays after GST; the NO_ types also waive wastage and MC before GST.
  const [chit, setChit] = useState<ChitChoice | null>(null);
  const keyRef = useRef(newIdempotencyKey());
  const create = useCreateSale();
  const createWithCoupon = useCreateCouponBill();
  const saving = create.isPending || createWithCoupon.isPending;
  const ctx = useSaleContext(billDate);
  // Who took the order may work in another branch by now: then the seller is chosen again.
  const employeeId = ctx.data?.employees?.some((e) => e.id === seller) ? seller : null;
  const dealers = useDealerPicker();
  const categories = useCategoryOptions();
  const subcategories = useSubcategoryOptions();
  const [params] = useSearchParams();
  // GST Phase 1B: ?missed=1 enters a sale of an earlier month that was forgotten. It is dated today; the invoice prints its real date.
  const missed = params.get("missed") === "1" && can("gst:close");
  const [supplyDate, setSupplyDate] = useState<string | null>(null);
  const [missedReason, setMissedReason] = useState("");
  const orderId = Number(params.get("order")) || null;
  const delivery = useOrderDelivery(orderId);
  const order = orderId ? delivery.data ?? null : null;
  /** Final price of each piece of the order, including GST, by product id. */
  const [prices, setPrices] = useState<Record<number, string>>({});
  const [advanceExcess, setAdvanceExcess] = useState<"refund" | "credit" | null>(null);
  const [refunds, setRefunds] = useState<PaymentRow[]>([]);
  const isRepair = order?.order_type === "repair";
  /** A Repair bill: the Amount Charged for the repair, before GST. */
  const [repairCharge, setRepairCharge] = useState("");
  useEffect(() => {
    if (!order) return;
    setCustomer((c) => c ?? { id: order.customer_id, name: order.customer_name, mobile: order.customer_mobile, code: "", gstin: "" } as Party);
    setEmployeeId((e) => e ?? order.employee_id);
    setLines(order.lines.map((l) => ({ piece: orderPiece(l), delivered: true, discount_type: "pct", discount_value: "" })));
    setPrices((p) => startingPrices(order.lines, p));
    setRefunds((r) => (r.length ? r : order.advance_by_mode.slice(0, 1).map((m) => ({ mode: m.mode, amount: "", reference: "" }))));
  }, [order]);
  const partyId = partyType === "customer" ? customer?.id ?? null : dealerId;
  const balance = useCustomerBalance(partyType === "customer" ? customer?.id ?? null : null);
  const availableCredit = paise(balance.data?.available_credit ?? "0");

  // Silver Rate default: the bill date's 99.9 rate (editable; never an older day's).
  useEffect(() => {
    if (!rateTouched) setSilverRate(ctx.data?.silver_rate ?? "");
  }, [ctx.data?.silver_rate, rateTouched]);
  // Exchange Rate/g follows the Silver Rate until it is typed over.
  useEffect(() => {
    setExchange((rows) => rows.map((r) => (r.rateTouched ? r : { ...r, rate_per_g: rateFor(silverRate, r.purity_pct) })));
  }, [silverRate]);

  const buyer = useBuyerState(partyType, partyType === "customer" ? customer?.id : dealerId, taxDocuments);
  const suggested = taxDocuments && register?.shop_state ? suggestSupply(register.shop_state, {
    gstin: b2b && buyerGstin.length === 15 ? buyerGstin : "", buyerState: buyer.data?.state_code, repair: isRepair, deliveryMode, deliveryState }) : null;
  const supply: Supply = chosenSupply ?? suggested?.supply ?? "intra";
  const otherSupply = suggested != null && suggested.supply !== supply;
  const taxes = isRepair ? (supply === "inter" ? ctx.data?.repair_inter : ctx.data?.repair_intra) ?? undefined
    : supply === "inter" ? ctx.data?.inter : ctx.data?.intra;
  const rates = { cgst: taxes?.cgst ?? "0", sgst: taxes?.sgst ?? "0", igst: taxes?.igst ?? "0" };
  const priced = orderId ? [] : lines.map((l) => repriceLine(priceLine(l.piece, silverRate), l.piece, l.edit));
  const basePriced = orderId ? [] : lines.map((l) => priceLine(l.piece, silverRate));
  const values = priced.map((p) => (p.ok ? p.price.saleValue : 0));
  const discounts = (orderId ? [] : lines).map((l, i) => (mode === "line" ? lineDiscount(values[i], l.discount_type, l.discount_value) : { ok: true as const, amount: 0 }));
  const exRows = exchange.map((r) => (r.own ? ownExchangeRow(r.own.source_value, r.own.net_wt, r.purity_pct) : exchangeRow(r)));
  const exchangeTotal = exRows.reduce((s, r) => s + (r.ok ? r.value : 0), 0);
  // ERP-DEV-094: never on a Product Order bill, which takes no discounts (owner 2026-12-22).
  const couponOff = orderId ? null : couponShares(coupon, mode, values);
  const chitOptions = useOpenDisbursements(partyType === "customer" ? customer?.id ?? null : null,
    !orderId && (can("sale:create")));
  const chitDisb = chit ? chitOptions.data?.find((o) => o.id === chit.id) : undefined;
  const chitAmountIssue = chit && chitDisb && !chitDisb.waives ? chitAmountProblem(chit.amount, "999999999") : null;
  const chitBody = chit && !orderId && partyType === "customer" && customer && lines.length && paise(silverRate) > 0 && !chitAmountIssue ? {
    ...quoteBase(), scheme: { disbursement_id: chit.id, cover_lines: chit.cover, ...(chit.amount.trim() && !chitDisb?.waives ? { amount: chit.amount.trim() } : {}) },
  } : null;
  const chitQuote = useSchemeQuote(useDebouncedValue(chitBody, 350));
  const quote = chit && chitQuote.data?.disbursement_id === chit.id && !chitQuote.isError ? chitQuote.data : null;
  const chitOff = chitLineOff(quote, lines.length);
  const chitCovered = new Set(quote?.lines.map((l) => l.index) ?? []);
  const lineAmounts = chitOff ? values.map((_v, i) => (chitCovered.has(i) ? chitOff[i] : mode === "line" && discounts[i].ok ? discounts[i].amount : 0)) : null;
  const ot = isRepair ? null : orderId ? orderTotals(lines.map((l) => prices[l.piece.product_id] ?? ""), rates, exchangeTotal) : null;
  const t = isRepair ? repairTotals(repairCharge, rates) : ot ?? totals(values, couponOff ?? lineAmounts ?? discounts.map((d) => (d.ok ? d.amount : 0)), { mode: couponOff || lineAmounts ? "line" : mode, rates, discountPct, finalAmount, exchange: exchangeTotal });
  const tot = t.ok ? t.totals : null;
  const couponIssue = coupon && lines.length ? couponProblem(coupon, {
    billDate, partyType, b2b, discountMode: mode, subtotal: values.reduce((a, v) => a + v, 0), oldSilverExcess: tot?.exchangeExcess ?? 0,
    orderBill: Boolean(orderId),
  }) : null;
  // ERP-DEV-074: a Bill % / Final Amount discount is shared over the lines by Sale Value.
  const shares = tot && (mode === "percent" || mode === "final") ? allocate(tot.billDiscount, values) : couponOff ?? values.map(() => 0);
  const lineOff = (i: number) => (lineAmounts ? lineAmounts[i] : mode === "line" ? (discounts[i].ok ? discounts[i].amount : 0) : shares[i]);
  const chitPaid = quote ? quotePaise(quote.amount) : 0;
  const chitIssue = chit ? chitProblem({
    orderBill: Boolean(orderId), repair: isRepair, partyType, discountMode: mode, waives: Boolean(chitDisb?.waives), coupon: Boolean(coupon),
    ownLineDiscount: mode === "line" && lines.some((l, i) => chitCovered.has(i) && paise(l.discount_value || "0") > 0),
  }) : null;
  // The screen and the server must agree before the bill can be saved.
  const chitStale = Boolean(chit && (!quote || chitQuote.isFetching || (tot && quotePaise(quote.bill_total) !== tot.billTotal)));
  // An order's advance settles the bill first; the payments below are for the rest.
  const advance = order && tot ? splitAdvance(paise(order.advance_held), tot.netPayable) : { applied: 0, excess: 0 };
  const toPay = tot ? tot.netPayable - advance.applied - chitPaid : 0;
  const payTotal = payments.reduce((s, p) => s + (paise(p.amount) || 0), 0);
  const dueNow = tot ? Math.max(toPay - payTotal, 0) : 0;
  const effectiveDueDate = dueDate ?? defaultDueDate(billDate);   // follows the bill date until chosen
  const payProblems = tot ? paymentProblems(payments, toPay, { partyType, availableCredit }) : [];
  const costVisible = lines.some((l) => l.piece.cost_visible);
  const modes = [...MONEY_MODES, ...(partyType === "customer" && availableCredit > 0 ? [CUSTOMER_BALANCE] : [])];

  function rateFor(rate: string, purity: string) {
    const r = defaultExchangeRate(rate, purity);
    return r == null ? "" : formatPaise(r);
  }

  async function addOwnProduct(raw: string) {
    const tag = raw.trim();
    if (!tag) return;
    if (exchange.some((r) => r.own?.tag_number.toUpperCase() === tag.toUpperCase())) {
      message.warning(`${tag} is already taken in on this bill.`);
      return;
    }
    setOwnLoading(true);
    try {
      const own = await fetchOwnProduct(tag);
      setExchange((rows) => [...rows, { ...EMPTY_EX, own, category_id: own.category_id, subcategory_id: own.subcategory_id }]);
      setOwnTag("");
    } catch (e) {
      message.error(errorMessage(e));
    } finally {
      setOwnLoading(false);
    }
  }

  /** Owner 2026-12-24: edit one line's Sale MC or Sale Value (undefined: back to the piece's own price). */
  function setEdit(i: number, edit: PriceEdit | undefined) {
    setLines((ls) => ls.map((x, j) => (j === i ? { ...x, edit } : x)));
  }

  /** A Non-Tag item saved from the popup: on the bill once, however often the answer arrives. */
  function addCreated(piece: SellablePiece) {
    setNonTagOpen(false);
    setLines((ls) => (ls.some((l) => l.piece.product_id === piece.product_id) ? ls
      : [...ls, { piece, delivered: true, discount_type: "pct", discount_value: "" }]));
  }

  async function addTag(raw: string) {
    const tag = raw.trim();
    if (!tag) return;
    if (lines.some((l) => l.piece.tag_number.toUpperCase() === tag.toUpperCase())) {
      message.warning(`${tag} is already on this bill.`);
      setScan("");
      return;
    }
    setScanning(true);
    try {
      const piece = await fetchSellable(tag);
      setLines((ls) => [...ls, { piece, delivered: true, discount_type: "pct", discount_value: "" }]);
      setScan("");
    } catch (e) {
      message.error(errorMessage(e));
    } finally {
      setScanning(false);
    }
  }

  function check(): string | null {
    if (order?.blocked) return order.blocked;
    if (orderId && !order) return "The order is not loaded yet.";
    if (!partyId) return partyType === "customer" ? "Select the customer." : "Select the dealer.";
    if (!lines.length && !isRepair) return "Scan at least one piece.";
    if (!employeeId) return "Select the employee who made the sale.";
    if (taxes?.error) return taxes.error;
    const bad = priced.find((p) => !p.ok);
    if (bad && !bad.ok) return bad.error;
    const badDisc = discounts.find((d) => !d.ok);
    if (badDisc && !badDisc.ok) return badDisc.error;
    const badEx = exRows.findIndex((r) => !r.ok);
    if (badEx >= 0) { const r = exRows[badEx]; return `Exchange row ${badEx + 1}: ${!r.ok ? r.error : ""}`; }
    if (!t.ok) return t.error;
    if (couponIssue) return couponIssue;
    if (chitIssue) return chitIssue;
    if (chitAmountIssue) return chitAmountIssue;
    if (chit && chitQuote.isError) return errorMessage(chitQuote.error);
    if (chitStale) return "The savings scheme figures are being updated. Try again in a moment.";
    if (b2b && !buyerGstin) return "A B2B bill needs the buyer's GSTIN.";
    if (b2b && gstinProblem(buyerGstin, customer?.gstin)) return `Buyer GSTIN: ${gstinProblem(buyerGstin, customer?.gstin)}.`;
    if (taxDocuments && billDate.slice(0, 7) !== register!.today.slice(0, 7)) return "Choose a date in the current month: an earlier month is closed for new bills.";
    if (missed && !supplyDate) return "Choose the day this sale really happened.";
    if (missed && missedReason.trim().length < 5) return "Enter why the sale was not entered in its month (min 5 characters).";
    if (taxDocuments && deliveryMode !== "collected" && (!deliveryAddress.trim() || !deliveryState)) return "Enter the delivery address and State.";
    if (otherSupply && supplyReason.trim().length < 5) return `This sale should have ${SUPPLY_LABEL[suggested!.supply]}. Enter the reason for ${SUPPLY_LABEL[supply]} (min 5 characters).`;
    if (payProblems.length) return payProblems[0];
    if (advance.excess > 0) {
      if (!advanceExcess) return "Choose what happens to the advance left over.";
      const refundProblem = advanceExcess === "refund" ? moneyRowProblems(refunds, "The refund", advance.excess)[0] : null;
      if (refundProblem) return refundProblem;
    }
    const dueProblem = dueDateProblem(effectiveDueDate, billDate, dueNow);
    if (dueProblem) return dueProblem;
    if (tot && tot.exchangeExcess > 0 && excessSettlement === "cash" && !payoutMode) return "Choose how the exchange excess is paid out.";
    return null;
  }

  /** The bill's goods, party and discounts: what the scheme quote needs (it reads no totals, which follow the quote). */
  function quoteBase() {
    return {
      bill_date: billDate, party_type: partyType,
      ...(partyType === "customer" ? { customer_id: customer?.id } : { dealer_id: dealerId }),
      b2b, buyer_gstin: b2b ? normaliseGstin(buyerGstin) : "", supply,
      silver_rate: !orderId && paise(silverRate) > 0 ? silverRate : null,
      ...(orderId ? {
        ...(isRepair ? { repair_charge: repairCharge } : {}),
        order_id: orderId, advance_excess: advance.excess > 0 ? advanceExcess : null,
        advance_refunds: advance.excess > 0 && advanceExcess === "refund" ? cleanRows(refunds) : [],
      } : {}),
      employee_id: employeeId,
      discount_mode: mode,
      discount_pct: mode === "percent" ? discountPct : null,
      final_amount: mode === "final" ? finalAmount : null,
      lines: lines.map((l) => ({
        product_id: l.piece.product_id, delivered: l.delivered,
        ...(orderId ? { order_price: prices[l.piece.product_id] } : {}),
        ...(mode === "line" ? { discount_type: l.discount_type, discount_value: l.discount_value || "0" } : {}),
        ...(orderId ? {} : priceEditBody(l.edit)),
      })),
      exchange: exchange.map((r) => (r.own ? { own_product: true, tag_number: r.own.tag_number, purity_pct: r.purity_pct } : {
        category_id: r.category_id, subcategory_id: r.subcategory_id, gross_wt: r.gross_wt,
        less_wt: r.less_wt || "0", purity_pct: r.purity_pct, rate_per_g: r.rate_per_g || null,
      })),
      excess_settlement: excessSettlement,
    };
  }

  function payload() {
    return {
      ...quoteBase(),
      ...(missed ? { supply_date: supplyDate, reason: missedReason.trim() } : {}),
      ...(taxDocuments ? { delivery_mode: deliveryMode, supply_reason: otherSupply ? supplyReason.trim() : "",
        ...(deliveryMode !== "collected" ? { delivery_address: deliveryAddress.trim(), delivery_state_code: deliveryState } : {}) } : {}),
      payments: payments.map((p) => ({ mode: p.mode, amount: p.amount, reference: p.reference })),
      due_date: dueNow > 0 ? effectiveDueDate : null,
      excess_payout_mode: tot && tot.exchangeExcess > 0 && excessSettlement === "cash" ? payoutMode : "",
      remark,
      ...(chit && quote ? { scheme: { disbursement_id: chit.id, cover_lines: chit.cover,
        ...(chit.amount.trim() && !chitDisb?.waives ? { amount: chit.amount.trim() } : {}),
        expected_amount: quote.amount, expected_waiver: quote.waiver } } : {}),
    };
  }

  async function save(print: boolean) {
    const problem = check();
    if (problem) { message.error(problem); return; }
    const due = dueNow;
    const confirmText = due > 0
      ? `${rs(due)} stays due (Due Date ${dayjs(effectiveDueDate).format("DD-MM-YYYY")}) and is posted to the ${partyType}'s balance.`
      : "The bill is fully settled.";
    const excessText = tot && tot.exchangeExcess > 0
      ? (excessSettlement === "cash"
        ? `The exchange excess ${rs(tot.exchangeExcess)} is paid to the ${partyType} by ${payoutMode}.`
        : `The exchange excess ${rs(tot.exchangeExcess)} is credited to the ${partyType}'s account.`)
      : null;
    modal.confirm({
      title: "Save this bill?",
      content: <div><p>Bill Total {rs(tot!.billTotal)}, Net Payable {rs(tot!.netPayable)}{order && <>, advance used {rs(advance.applied)}</>}, paid {rs(payTotal)}.</p>{coupon && <p>Coupon {coupon.code} is used on this bill.</p>}{quote && <p>Savings scheme {quote.disb_no} pays {rs(chitPaid)}{quotePaise(quote.waiver) > 0 && <> and waives {rs(quotePaise(quote.waiver))}</>}.</p>}{advance.excess > 0 && <p>The advance left over, {rs(advance.excess)}, is {advanceExcess === "refund" ? "refunded" : "kept as the customer's credit"}.</p>}<p>{confirmText}</p>{excessText && <p>{excessText}</p>}<p>{isRepair ? `Repair order ${order?.order_no} is Delivered; no stock moves.` : <>The pieces are marked sold{order ? ` and order ${order.order_no} is Delivered` : ""}.</>} A saved bill can be edited or cancelled from the Sales list.</p></div>,
      okText: print ? "Save & Print" : "Save Bill",
      onOk: async () => {
        try {
          const r = coupon ? await createWithCoupon.mutateAsync({ code: coupon.code, payload: payload(), key: keyRef.current })
            : await create.mutateAsync({ payload: payload(), key: keyRef.current, missed });
          message.success(`Bill ${r.bill_no} saved${r.replayed ? " (already saved earlier)" : ""}`);
          if (print) window.open(`/sales/${r.id}/print`, "_blank");
          navigate(`/sales/${r.id}?whatsapp=1`);
        } catch (e) {
          message.error(errorMessage(e));
        }
      },
    });
  }

  const lineColumns = [
    { title: "#", width: 40, render: (_v: unknown, _l: Line, i: number) => i + 1 },
    { title: "Tag", render: (_v: unknown, l: Line) => <div><b>{l.piece.tag_number}</b><div style={{ fontSize: 12, color: "#64748b" }}>{l.piece.item_name}</div></div> },
    { title: "Category", render: (_v: unknown, l: Line) => `${l.piece.category_name} / ${l.piece.subcategory_name}` },
    { title: "HSN", render: (_v: unknown, l: Line) => l.piece.hsn_code || <Tag color="red">None</Tag> },
    { title: "Purity", render: (_v: unknown, l: Line) => l.piece.purity_label || l.piece.purity || "—" },
    { title: "Net Wt", align: "right" as const, render: (_v: unknown, l: Line) => l.piece.transaction_type === "piece" ? `${l.piece.pcs} pcs` : Number(l.piece.net_wt).toFixed(3) },
    { title: <Tooltip title="Sale Wastage: the wastage charged on this sale (not the purchase wastage)">Sale Wst</Tooltip>, render: (_v: unknown, l: Line, i: number) => { const b = basePriced[i]; return b?.ok && b.price.pricing === "calculated" ? `${l.piece.wastage} ${l.piece.wastage_type} (${formatMg(b.price.wastageMg)} g)` : "—"; } },
    { title: <Tooltip title="Silver Rate x purity points / 100, per gram. Purity points = purity + purchase wastage % + Sale Wastage % (a /gm or /pcs Sale Wastage is extra weight instead)">Rate/g (purity pts)</Tooltip>, align: "right" as const, render: (_v: unknown, _l: Line, i: number) => { const b = basePriced[i]; return b?.ok && b.price.lineRate != null ? fmtMoney(formatPaise(b.price.lineRate)) : "—"; } },
    {
      title: <Tooltip title="Editable for this sale only (the asset keeps its own). Changing it recalculates the Sale Value; the metal value stays.">Sale MC</Tooltip>, align: "right" as const,
      render: (_v: unknown, l: Line, i: number) => {
        const base = basePriced[i];
        if (!base?.ok || base.price.pricing !== "calculated") return "—";
        const p = priced[i];
        const shown = l.edit?.field === "mc" ? l.edit.value
          : p.ok && p.price.saleMc != null ? formatPaise(p.price.saleMc) : l.piece.sale_mc;
        return <div>
          <Input size="small" style={{ width: 96 }} inputMode="decimal" suffix={l.piece.mc_type} aria-label={`Sale MC of ${l.piece.tag_number}`}
            value={shown} status={l.edit?.field === "mc" && !p.ok ? "error" : undefined}
            onChange={(e) => setEdit(i, { field: "mc", value: e.target.value })} />
          <div style={{ fontSize: 11, color: "#94a3b8" }}>{p.ok ? fmtMoney(formatPaise(p.price.mc)) : ""}</div>
        </div>;
      },
    },
    {
      title: <Tooltip title="Editable for this sale only. A calculated piece cannot go below its metal value (the making charge is worked back from it).">Sale Value</Tooltip>, align: "right" as const,
      render: (_v: unknown, l: Line, i: number) => {
        const p = priced[i];
        const base = basePriced[i];
        if (!base?.ok) return <Tooltip title={base?.ok === false ? base.error : ""}><Tag color="red">Cannot price</Tag></Tooltip>;
        const shown = l.edit?.field === "value" ? l.edit.value : p.ok ? formatPaise(p.price.saleValue) : formatPaise(base.price.saleValue);
        return <div>
          <Input size="small" style={{ width: 110 }} inputMode="decimal" prefix="₹" aria-label={`Sale Value of ${l.piece.tag_number}`}
            value={shown} status={p.ok ? undefined : "error"}
            onChange={(e) => setEdit(i, { field: "value", value: e.target.value })} />
          <div style={{ fontSize: 11, color: "#94a3b8" }}>
            {!p.ok ? <Tooltip title={p.error}><span style={{ color: "#dc2626" }}>Not allowed</span></Tooltip>
              : l.edit ? <>Edited · <a onClick={() => setEdit(i, undefined)}>reset</a></>
              : base.price.pricing === "fixed" ? "Fixed price" : "Calculated"}
          </div>
          {p.ok && l.piece.cost_visible && belowCost(p.price.saleValue, l.piece.purchase_value) && (
            <Tag color="warning" style={{ marginTop: 2 }}>Below Purchase Value</Tag>)}
        </div>;
      },
    },
    ...(mode === "line" ? [{
      title: "Discount",
      render: (_v: unknown, l: Line, i: number) => (
        <Space.Compact>
          <Select size="small" style={{ width: 58 }} value={l.discount_type} options={[{ value: "pct", label: "%" }, { value: "amount", label: "₹" }]}
            onChange={(v) => setLines((ls) => ls.map((x, j) => (j === i ? { ...x, discount_type: v } : x)))} />
          <Input size="small" style={{ width: 90 }} value={l.discount_value} status={discounts[i].ok ? undefined : "error"} placeholder="0"
            onChange={(e) => setLines((ls) => ls.map((x, j) => (j === i ? { ...x, discount_value: e.target.value } : x)))} />
        </Space.Compact>
      ),
    }] : []),
    ...(mode === "percent" || mode === "final" ? [{
      title: <Tooltip title="This line's share of the bill discount (by Sale Value)">Discount share</Tooltip>, align: "right" as const,
      render: (_v: unknown, _l: Line, i: number) => fmtMoney(formatPaise(shares[i])),
    }] : []),
    ...(costVisible ? [{
      title: <Tooltip title="The piece's Purchase Value (acquisition cost)">Purchase Value</Tooltip>, align: "right" as const,
      render: (_v: unknown, l: Line) => (l.piece.purchase_value != null ? <>{fmtMoney(l.piece.purchase_value)}<GstInCost value={l.piece.gst_cost} /></> : <span style={{ color: "#94a3b8" }}>Not Available</span>),
    }, {
      title: "Markup", align: "right" as const,
      render: (_v: unknown, l: Line, i: number) => {
        const m = markup(values[i] - lineOff(i), l.piece.purchase_value, l.piece.gst_cost);
        return m ? <span style={{ color: m.amount < 0 ? "#dc2626" : undefined }}>{fmtMoney(formatPaise(m.amount))} ({(m.pct / 100).toFixed(2)}%)</span> : <span style={{ color: "#94a3b8" }}>Not Available</span>;
      },
    }] : []),
    {
      title: "Delivered", width: 80,
      render: (_v: unknown, l: Line, i: number) => <Checkbox checked={l.delivered} onChange={(e) => setLines((ls) => ls.map((x, j) => (j === i ? { ...x, delivered: e.target.checked } : x)))} />,
    },
    { title: "", width: 40, render: (_v: unknown, _l: Line, i: number) => <Button size="small" danger type="text" icon={<DeleteOutlined />} onClick={() => setLines((ls) => ls.filter((_x, j) => j !== i))} /> },
  ];

  const estimates = new Map((order?.lines ?? []).map((l) => [l.product_id, l]));
  const orderColumns = [
    ...lineColumns.slice(0, 6),
    { title: "Order item", render: (_v: unknown, l: Line) => estimates.get(l.piece.product_id)?.item_label },
    { title: <Tooltip title="The estimate given with the order, for one piece">Estimate</Tooltip>, align: "right" as const, render: (_v: unknown, l: Line) => fmtMoney(estimates.get(l.piece.product_id)?.estimate ?? 0) },
    { title: "Final price * (incl. GST)", align: "right" as const, render: (_v: unknown, l: Line) => (
      <Input style={{ width: 130 }} prefix="₹" inputMode="decimal" aria-label={`Final price of ${l.piece.tag_number}`} value={prices[l.piece.product_id] ?? ""}
        onChange={(e) => setPrices((x) => ({ ...x, [l.piece.product_id]: e.target.value }))} />) },
    { title: "Taxable value", align: "right" as const, render: (_v: unknown, _l: Line, i: number) => (ot?.ok ? fmtMoney(formatPaise(ot.lines[i])) : "—") },
    ...(order?.cost_visible ? [{ title: "Purchase Value", align: "right" as const, render: (_v: unknown, l: Line) => (l.piece.purchase_value != null ? <>{fmtMoney(l.piece.purchase_value)}<GstInCost value={l.piece.gst_cost} /></> : "Not Available") }, {
      title: "Markup", align: "right" as const, render: (_v: unknown, l: Line, i: number) => {
        const m = ot?.ok ? markup(ot.lines[i], l.piece.purchase_value, l.piece.gst_cost) : null;
        return m ? <span style={{ color: m.amount < 0 ? "#dc2626" : undefined }}>{fmtMoney(formatPaise(m.amount))} ({(m.pct / 100).toFixed(2)}%)</span> : "—";
      } }] : []),
  ];

  const setEx = (i: number, patch: Partial<ExRow>) => setExchange((rows) => rows.map((r, j) => {
    if (j !== i) return r;
    const next = { ...r, ...patch };
    if ("purity_pct" in patch && !next.rateTouched) next.rate_per_g = rateFor(silverRate, next.purity_pct);
    return next;
  }));

  return (
    <div>
      <div style={{ marginBottom: 12 }}>
        <Typography.Text type="secondary">Sales / Sales / Add Sale</Typography.Text>
        <Typography.Title level={4} style={{ margin: "4px 0 0" }}>{isRepair ? `Bill Repair ${order?.order_no ?? ""}` : orderId ? `Deliver Order ${order?.order_no ?? ""}` : missed ? "Record a Missed Sale" : "Add Sale"}{orderId && missed ? " (missed sale)" : ""}</Typography.Title>
      </div>
      {orderId && delivery.isError && <Alert style={{ marginBottom: 12 }} type="error" showIcon message={errorMessage(delivery.error, "Order not found")} />}
      {order?.blocked && <Alert style={{ marginBottom: 12 }} type="error" showIcon message={order.blocked} />}
      {order && !order.blocked && <Alert style={{ marginBottom: 12 }} type="info" showIcon
        message={`Estimate ${rs(paise(order.estimate_total))} · Advance held ${rs(paise(order.advance_held))} · Expected ${dayjs(order.delivery_date).format("DD-MM-YYYY")}`}
        description={isRepair ? "Enter the Amount Charged for the repair; GST is added on top. The order becomes Delivered only when this bill is saved."
          : "Enter the final price of each piece, including GST. The order becomes Delivered only when this bill is saved."}
        action={!missed && can("gst:close") && register?.starts_on && register.starts_on.slice(0, 7) < register.today.slice(0, 7)
          ? <Link to={`/sales/add?order=${orderId}&missed=1`}>Handed over in an earlier month?</Link> : undefined} />}

      {missed && (
        <Card size="small" style={{ marginBottom: 12 }}>
          <Alert type="warning" showIcon style={{ marginBottom: 12 }} message="For a sale of an earlier month that was never entered"
            description="The bill, its invoice, stock and payments are dated today, and the real date is printed on the invoice. It is reported in this month and shown in GST → Reconciliation."
            action={orderId ? undefined : <Link to="/products/orders">It was an order: open it and choose Deliver</Link>} />
          <Row gutter={[16, 12]}>
            <Col xs={24} lg={6}>
              <L>Real date of the sale</L>
              <DatePicker style={{ width: "100%" }} format="DD-MM-YYYY" value={supplyDate ? dayjs(supplyDate) : null} aria-label="Real date of the sale"
                disabledDate={(d) => !register?.starts_on || d.isBefore(dayjs(register.starts_on), "day") || d.format("YYYY-MM") >= register.today.slice(0, 7)}
                onChange={(d) => setSupplyDate(d ? d.format("YYYY-MM-DD") : null)} />
            </Col>
            <Col xs={24} lg={12}>
              <L>Why it was not entered in its month</L>
              <Input maxLength={255} value={missedReason} onChange={(e) => setMissedReason(e.target.value)} aria-label="Reason" />
            </Col>
          </Row>
        </Card>
      )}
      <Card size="small" style={{ marginBottom: 12 }}>
        <Row gutter={[16, 12]}>
          <Col xs={12} lg={4}>
            <L>Bill Date</L>
            <DatePicker disabled={missed} style={{ width: "100%" }} format="DD-MM-YYYY" allowClear={false} value={dayjs(billDate)}
              disabledDate={(d) => d.isAfter(dayjs(), "day") || Boolean(register?.starts_on && register.starts_on <= register.today && d.format("YYYY-MM") < register.today.slice(0, 7))}
              onChange={(d) => d && setBillDate(d.format("YYYY-MM-DD"))} />
          </Col>
          <Col xs={12} lg={5}>
            <L>Party Type</L>
            <Segmented block disabled={Boolean(orderId)} value={partyType} options={[{ value: "customer", label: "Customer" }, { value: "dealer", label: "Dealer" }]}
              onChange={(v) => { setPartyType(v as "customer" | "dealer"); setPayments([]); }} />
          </Col>
          <Col xs={24} lg={6}>
            <L>{partyType === "customer" ? "Customer (name, mobile or code)" : "Dealer"}</L>
            {order ? <b>{order.customer_name} · {order.customer_mobile}</b> : partyType === "customer" ? (
              <Space.Compact style={{ width: "100%" }}>
                <CustomerPicker value={customer} onChange={(c) => { setCustomer(c); setBuyerGstin(c?.gstin ?? ""); setPayments([]); }} />
                {can("customer:create") && <Tooltip title="New Customer"><Button icon={<UserAddOutlined />} onClick={() => setNewCustomerOpen(true)} /></Tooltip>}
              </Space.Compact>
            ) : (
              <Select showSearch style={{ width: "100%" }} placeholder="Select dealer" value={dealerId ?? undefined} loading={dealers.isLoading}
                optionFilterProp="label" onChange={(v) => setDealerId(v)}
                options={(dealers.data ?? []).map((x) => ({ value: x.id, label: `${x.name} (${x.short_code}) ${x.contact_number}` }))} />
            )}
            {partyType === "customer" && customer && balance.data && (
              <div style={{ fontSize: 12, marginTop: 4, color: Number(balance.data.balance) < 0 ? "#dc2626" : "#15803d" }}>
                Balance: {customerBalanceText(balance.data.balance)}
              </div>
            )}
          </Col>
          <Col xs={12} lg={5}>
            <L>Supply</L>
            <Segmented block value={supply} options={[{ value: "intra", label: "Intra" }, { value: "inter", label: "Inter" }]} onChange={(v) => setSupply(v as Supply)} />
            <div style={{ fontSize: 11, color: "#94a3b8", marginTop: 2 }}>{taxes?.labels.join(" + ")}{suggested && !otherSupply ? " · set from the place of supply" : ""}</div>
            {otherSupply && <Input style={{ marginTop: 4 }} status={supplyReason.trim().length < 5 ? "warning" : undefined} maxLength={500} value={supplyReason}
              placeholder={`Reason: this should be ${SUPPLY_LABEL[suggested!.supply]}`} onChange={(e) => setSupplyReason(e.target.value)} />}
          </Col>
          {!isRepair && <Col xs={12} lg={4}>
            <L>{orderId ? "Silver Rate (for old silver only)" : "Silver Rate (99.9, ₹/g)"}</L>
            <Input value={silverRate} placeholder={ctx.data && !ctx.data.silver_rate ? "No rate for this date" : ""}
              onChange={(e) => { setRateTouched(true); setSilverRate(e.target.value); }} />
          </Col>}
          <Col xs={12} lg={6}>
            <L>Employee *</L>
            <Select showSearch style={{ width: "100%" }} placeholder="Who made the sale" value={employeeId ?? undefined}
              optionFilterProp="label" status={!employeeId && lines.length ? "warning" : undefined} onChange={(v) => setEmployeeId(v)}
              options={(ctx.data?.employees ?? []).map((e) => ({ value: e.id, label: `${e.name} (${e.code})` }))} />
          </Col>
          <Col xs={24} lg={8}>
            <Space>
              <Checkbox checked={b2b} onChange={(e) => setB2b(e.target.checked)}>B2B (buyer's GSTIN on the bill)</Checkbox>
              {b2b && <Input style={{ width: 200 }} placeholder="Buyer GSTIN" value={buyerGstin} maxLength={15}
                status={gstinProblem(buyerGstin, customer?.gstin) ? "error" : undefined} onChange={(e) => setBuyerGstin(normaliseGstin(e.target.value))} />}
            </Space>
          </Col>
          {taxDocuments && !isRepair && <Col xs={24} lg={deliveryMode === "collected" ? 6 : 24}>
            <Space wrap align="end">
              <div><L>How goods leave</L><Segmented value={deliveryMode} options={DELIVERY_MODES} onChange={(v) => setDeliveryMode(v as DeliveryMode)} /></div>
              {deliveryMode !== "collected" && <>
                <div><L>Delivery address *</L><Input style={{ width: 360 }} maxLength={500} value={deliveryAddress} onChange={(e) => setDeliveryAddress(e.target.value)} /></div>
                <div><L>Delivery State *</L><Select showSearch optionFilterProp="label" style={{ width: 220 }} options={states} value={deliveryState ?? undefined} onChange={setDeliveryState} /></div></>}
            </Space>
          </Col>}
          {taxDocuments && buyer.data?.address_missing && <Col span={24}><Typography.Text type="secondary" style={{ fontSize: 12 }}>
            The {partyType}'s address is not recorded. A bill of ₹50,000 or more to a buyer without a GSTIN needs it.</Typography.Text></Col>}
        </Row>
        {taxes?.error && <Alert style={{ marginTop: 12 }} type="error" showIcon message={taxes.error} />}
      </Card>

      {isRepair ? (
        <Card size="small" title="Repair" style={{ marginBottom: 12 }}>
          <Row gutter={16} align="bottom">
            <Col xs={24} lg={14}><L>Repaired</L><b>{order?.summary || "—"}</b>
              <div style={{ fontSize: 12, color: "#64748b" }}>The customer's own item: nothing is taken from or added to stock.</div></Col>
            <Col xs={24} lg={10}><L>Amount Charged * (before GST)</L>
              <Input style={{ width: 200 }} prefix="₹" inputMode="decimal" aria-label="Amount Charged" value={repairCharge}
                status={repairCharge && !t.ok ? "error" : undefined} onChange={(e) => setRepairCharge(e.target.value)} /></Col>
          </Row>
        </Card>
      ) : <>
      <Card size="small" title="Items" style={{ marginBottom: 12 }}
        extra={!orderId && <Space wrap>
          <Input.Search style={{ width: 320 }} prefix={<ScanOutlined />} placeholder="Scan or type the Tag Number" enterButton="Add" loading={scanning}
            value={scan} onChange={(e) => setScan(e.target.value)} onSearch={addTag} />
          <Tooltip title={nonTag.reason}>
            <Button icon={<PlusOutlined />} disabled={!nonTag.enabled} onClick={() => setNonTagOpen(true)}>Non-Tag Entry</Button>
          </Tooltip>
        </Space>}>
        {!orderId && lines.some((l, i) => priced[i]?.ok && l.piece.cost_visible && belowCost(values[i], l.piece.purchase_value)) && (
          <Alert type="warning" showIcon style={{ marginBottom: 12 }}
            message="A Sale Value is below the item's Purchase Value. The bill can be saved; it is sold at a loss." />)}
        <Table<Line> rowKey={(l) => l.piece.product_id} size="small" pagination={false} dataSource={lines} columns={orderId ? orderColumns : lineColumns} scroll={{ x: true }} />
      </Card>

      <Card size="small" title="Old Silver Exchange" style={{ marginBottom: 12 }}
        extra={
          <Space wrap>
            <Input.Search size="small" style={{ width: 260 }} placeholder="Our Product: Tag Number" enterButton="Our Product" loading={ownLoading}
              value={ownTag} onChange={(e) => setOwnTag(e.target.value)} onSearch={addOwnProduct} />
            <Button size="small" icon={<PlusOutlined />} onClick={() => setExchange((r) => [...r, { ...EMPTY_EX }])}>Add Row</Button>
          </Space>
        }>
        {exchange.length === 0 ? <Typography.Text type="secondary">No old silver taken in.</Typography.Text> : (
          <Table<ExRow> rowKey={(_r) => exchange.indexOf(_r)} size="small" pagination={false} dataSource={exchange} scroll={{ x: true }}
            columns={[
              { title: "Category", render: (_v, r, i) => r.own ? <div><Tag color="blue">Our Product</Tag><b>{r.own.tag_number}</b><div style={{ fontSize: 11, color: "#64748b" }}>{r.own.item_name} · sold on {r.own.source_bill_no} for {rs(paise(r.own.source_value))}</div></div> : <Select size="small" style={{ width: 140 }} allowClear value={r.category_id ?? undefined} options={(categories.data ?? []).map((c) => ({ value: c.id, label: c.name }))} onChange={(v) => setEx(i, { category_id: v ?? null, subcategory_id: null })} /> },
              { title: "Subcategory", render: (_v, r, i) => r.own ? `${r.own.category_name} / ${r.own.subcategory_name}` : <Select size="small" style={{ width: 140 }} allowClear value={r.subcategory_id ?? undefined} options={(subcategories.data ?? []).filter((s) => !r.category_id || s.category?.id === r.category_id).map((s) => ({ value: s.id, label: s.name }))} onChange={(v) => setEx(i, { subcategory_id: v ?? null })} /> },
              { title: "Gross Wt", render: (_v, r, i) => r.own ? Number(r.own.gross_wt).toFixed(3) : <Input size="small" style={{ width: 80 }} value={r.gross_wt} onChange={(e) => setEx(i, { gross_wt: e.target.value })} /> },
              { title: "Less Wt", render: (_v, r, i) => r.own ? "—" : <Input size="small" style={{ width: 80 }} value={r.less_wt} placeholder="0" onChange={(e) => setEx(i, { less_wt: e.target.value })} /> },
              { title: "Purity %", render: (_v, r, i) => <Input size="small" style={{ width: 70 }} value={r.purity_pct} onChange={(e) => setEx(i, { purity_pct: e.target.value })} /> },
              { title: "Rate/g", render: (_v, r, i) => r.own ? <Tooltip title="Original Net Sale Value / Net Wt (information only)">{fmtMoney(r.own.rate_per_g)}</Tooltip> : <Input size="small" style={{ width: 90 }} value={r.rate_per_g} onChange={(e) => setEx(i, { rate_per_g: e.target.value, rateTouched: true })} /> },
              { title: "Net / Pure (g)", align: "right", render: (_v, _r, i) => { const x = exRows[i]; return x.ok ? `${formatMg(x.netMg)} / ${formatMg(x.pureMg)}` : "—"; } },
              { title: "Value", align: "right", render: (_v, _r, i) => { const x = exRows[i]; return x.ok ? fmtMoney(formatPaise(x.value)) : <Tooltip title={x.error}><Tag color="red">Check</Tag></Tooltip>; } },
              { title: "", width: 40, render: (_v, _r, i) => <Button size="small" danger type="text" icon={<DeleteOutlined />} onClick={() => setExchange((rows) => rows.filter((_x, j) => j !== i))} /> },
            ]} />
        )}
      </Card>
      </>}

      <Row gutter={12}>
        <Col xs={24} lg={14}>
          {!orderId && <Card size="small" title="Discount" style={{ marginBottom: 12 }}>
            <Space wrap>
              <Segmented value={mode} onChange={(v) => setMode(v as DiscountMode)}
                options={[{ value: "none", label: "None" }, { value: "line", label: "Per line" }, { value: "percent", label: "Bill %" }, { value: "final", label: "Final Amount" }]} />
              {mode === "percent" && <InputNumber style={{ width: 120 }} min={0} max={100} addonAfter="%" value={discountPct === "" ? null : Number(discountPct)} onChange={(v) => setDiscountPct(v == null ? "" : String(v))} />}
              {mode === "final" && <Input style={{ width: 170 }} prefix="₹" placeholder="GST-inclusive total" value={finalAmount} onChange={(e) => setFinalAmount(e.target.value)} />}
            </Space>
            {mode === "final" && <div style={{ fontSize: 12, color: "#64748b", marginTop: 6 }}>The bill ends exactly at this amount; GST is worked back from it. It can only give a discount.</div>}
          </Card>}

          <Card size="small" title="Payments" style={{ marginBottom: 12 }}
            extra={<Button size="small" icon={<PlusOutlined />} disabled={!tot || toPay <= 0}
              onClick={() => setPayments((p) => [...p, { mode: modes.find((m) => !p.some((x) => x.mode === m)) ?? "", amount: tot ? formatPaise(Math.max(toPay - payTotal, 0)) : "", reference: "" }])}>Add Payment</Button>}>
            {!orderId && !isRepair && partyType === "customer" && (
              <ChitEntry options={chitOptions.data ?? []} loading={chitOptions.isLoading} choice={chit} onChange={setChit}
                quote={quote} quoting={chitQuote.isFetching} quoteError={chit && chitQuote.isError ? chitQuote.error : null}
                problem={chitIssue} amountProblem={chitAmountIssue} tags={lines.map((l) => l.piece.tag_number)} />
            )}
            {!orderId && !missed && can("coupon:redeem") && (partyType === "customer" || coupon) && !(chitDisb?.waives) && (
              <CouponEntry coupon={coupon} onChange={setCoupon} problem={couponIssue}
                bill={{ bill_date: billDate, party_type: partyType, b2b, discount_mode: mode, subtotal: formatPaise(values.reduce((a, v) => a + v, 0)) }} />
            )}
            {payments.length === 0 && <Typography.Text type="secondary">{tot && toPay <= 0 && chitPaid > 0 ? "The savings scheme covers this bill." : order && tot && toPay <= 0 ? "The advance covers this bill." : `Nothing received yet: ${order ? "what the advance does not cover" : "the Net Payable"} stays due on the ${partyType}'s balance.`}</Typography.Text>}
            {payments.map((p, i) => (
              <Space key={i} style={{ display: "flex", marginBottom: 6 }} wrap>
                <Select style={{ width: 170 }} value={p.mode || undefined} placeholder="Mode" options={modes.map((m) => ({ value: m, label: m === CUSTOMER_BALANCE ? `${m} (${rs(availableCredit)})` : m }))}
                  onChange={(v) => setPayments((ps) => ps.map((x, j) => (j === i ? { ...x, mode: v } : x)))} />
                <Input style={{ width: 140 }} prefix="₹" value={p.amount} onChange={(e) => setPayments((ps) => ps.map((x, j) => (j === i ? { ...x, amount: e.target.value } : x)))} />
                <Input style={{ width: 180 }} placeholder="Reference (optional)" maxLength={60} value={p.reference} onChange={(e) => setPayments((ps) => ps.map((x, j) => (j === i ? { ...x, reference: e.target.value } : x)))} />
                <Button danger type="text" icon={<DeleteOutlined />} onClick={() => setPayments((ps) => ps.filter((_x, j) => j !== i))} />
              </Space>
            ))}
            {payProblems.map((m) => <Alert key={m} type="warning" showIcon message={m} style={{ marginTop: 6 }} />)}
          </Card>

          <Card size="small" title="Remark"><Input.TextArea rows={2} maxLength={500} value={remark} onChange={(e) => setRemark(e.target.value)} /></Card>
        </Col>
        <Col xs={24} lg={10}>
          <Card size="small" title="Totals">
            {!t.ok && (lines.length > 0 || (isRepair && repairCharge !== "")) && <Alert type="error" showIcon message={t.error} style={{ marginBottom: 8 }} />}
            {tot && (
              <table style={{ width: "100%", fontSize: 14 }}>
                <tbody>
                  <TotalRow label="Subtotal" value={tot.subtotal} />
                  {tot.lineDiscount > 0 && <TotalRow label={couponOff && coupon ? couponLabel(coupon.code) : lineAmounts ? (chitOff && lineAmounts.every((a, i) => a === chitOff[i]) ? "Scheme waiver" : "Scheme waiver + line discounts") : "Line discounts"} value={-tot.lineDiscount} />}
                  {tot.billDiscount !== 0 && <TotalRow label={mode === "final" ? "Discount (to Final Amount)" : "Bill discount"} value={-tot.billDiscount} />}
                  <TotalRow label="Taxable value" value={tot.taxable} />
                  {supply === "intra" ? (<>
                    <TotalRow label={`CGST ${Number(rates.cgst)}%`} value={tot.cgst} />
                    <TotalRow label={`SGST ${Number(rates.sgst)}%`} value={tot.sgst} />
                  </>) : <TotalRow label={`IGST ${Number(rates.igst)}%`} value={tot.igst} />}
                  <TotalRow label="Bill Total" value={tot.billTotal} strong />
                  {tot.exchange > 0 && <TotalRow label="Less: Old silver" value={-tot.exchange} />}
                  <TotalRow label="Net Payable" value={tot.netPayable} strong />
                  {tot.exchangeExcess > 0 && <TotalRow label={excessSettlement === "cash" ? `Exchange excess → paid out (${payoutMode})` : "Exchange excess → credit"} value={tot.exchangeExcess} />}
                  {order && <TotalRow label={`Less: Advance (${order.order_no})`} value={-advance.applied} />}
                  {advance.excess > 0 && <TotalRow label="Advance left over" value={advance.excess} />}
                  {chitPaid > 0 && <TotalRow label={`Less: Savings scheme (${quote?.disb_no})`} value={-chitPaid} />}
                  <TotalRow label="Paid now" value={payTotal} />
                  <TotalRow label="Due" value={dueNow} strong />
                </tbody>
              </table>
            )}
            {tot && tot.exchangeExcess > 0 && (
              <div style={{ marginTop: 10 }}>
                <L>The old silver is worth more than the bill: the excess {rs(tot.exchangeExcess)} is</L>
                <Space wrap>
                  <Segmented value={excessSettlement} onChange={(v) => setExcessSettlement(v as "credit" | "cash")}
                    options={[{ value: "credit", label: `Credited to the ${partyType}'s account` }, { value: "cash", label: "Paid out now" }]} />
                  {excessSettlement === "cash" && <Select style={{ width: 150 }} value={payoutMode} onChange={setPayoutMode}
                    options={PAYOUT_MODES.map((m) => ({ value: m, label: m }))} />}
                </Space>
                {register?.cash_limit && excessSettlement === "cash" && payoutMode === "Cash" && tot.exchangeExcess > paise(register.cash_limit) &&
                  <Alert style={{ marginTop: 6 }} type="warning" showIcon message={`Cash for old silver is limited to ₹${fmtMoney(register.cash_limit)} per person in a day. Choose UPI or bank, or keep it as credit.`} />}
              </div>
            )}
            {advance.excess > 0 && (
              <div style={{ marginTop: 10 }}>
                <L>The advance is more than the bill: the {rs(advance.excess)} left over is *</L>
                <Segmented value={advanceExcess ?? undefined} onChange={(v) => { setAdvanceExcess(v as "refund" | "credit"); setRefunds((r) => (r.length === 1 ? [{ ...r[0], amount: formatPaise(advance.excess) }] : r)); }}
                  options={[{ value: "refund", label: "Refunded now" }, { value: "credit", label: "Kept as customer credit" }]} />
                {advanceExcess === "refund" && <div style={{ marginTop: 8 }}><MoneyRows rows={refunds} onChange={setRefunds} fill={advance.excess} /></div>}
              </div>
            )}
            {tot && dueNow > 0 && (
              <div style={{ marginTop: 10 }}>
                <L>Due Date * (for the {rs(dueNow)} left due)</L>
                <DatePicker format="DD-MM-YYYY" allowClear={false} value={effectiveDueDate ? dayjs(effectiveDueDate) : null}
                  disabledDate={(d) => d.format("YYYY-MM-DD") < billDate}
                  onChange={(d) => setDueDate(d ? d.format("YYYY-MM-DD") : null)} />
              </div>
            )}
            {tot && <div style={{ marginTop: 8 }}>Payment: <Tag>{({ paid: "Paid", partly_paid: "Partly Paid", unpaid: "Unpaid" })[paymentStatus(tot.netPayable, advance.applied + chitPaid + payTotal)]}</Tag></div>}
            <Space style={{ marginTop: 16 }} wrap>
              <Button onClick={() => navigate(orderId ? `/products/orders/${orderId}` : "/sales")}>Cancel</Button>
              <Button type="primary" icon={<SaveOutlined />} loading={saving} disabled={Boolean(order?.blocked)} onClick={() => save(false)}>Save Bill</Button>
              <Button icon={<PrinterOutlined />} loading={saving} disabled={Boolean(order?.blocked)} onClick={() => save(true)}>Save & Print</Button>
            </Space>
          </Card>
        </Col>
      </Row>

      <NewCustomerModal open={newCustomerOpen} onClose={() => setNewCustomerOpen(false)}
        onCreated={(c) => { setCustomer(c); setBuyerGstin(c.gstin); setNewCustomerOpen(false); }} />
      {/* Nothing is created by opening or closing the popup; a new popup gets a new request key. */}
      <Modal open={nonTagOpen} onCancel={() => setNonTagOpen(false)} footer={null} width={1100} destroyOnClose maskClosable={false}>
        {nonTagOpen && <InventoryFormPage forSale={{ onAdded: addCreated, onCancel: () => setNonTagOpen(false) }} />}
      </Modal>
    </div>
  );
}

function TotalRow({ label, value, strong }: { label: string; value: number; strong?: boolean }) {
  return (
    <tr style={{ fontWeight: strong ? 700 : 400 }}>
      <td style={{ padding: "3px 0" }}>{label}</td>
      <td style={{ textAlign: "right" }}>{value < 0 ? "− " : ""}{rs(Math.abs(value))}</td>
    </tr>
  );
}
