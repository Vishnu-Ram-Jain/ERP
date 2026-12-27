import { useEffect, useMemo, useState } from "react";
import { BackButton } from "@/components/BackButton";
import { useLocation, useNavigate, useParams, useSearchParams } from "react-router-dom";
import {
  Alert, App, Button, Card, Checkbox, Col, ConfigProvider, DatePicker, Divider, Input, InputNumber,
  Radio, Row, Select, Space, Spin, Switch, Table, Tag, Tooltip, Typography,
} from "antd";
import {
  CloseCircleOutlined, DeleteOutlined, HistoryOutlined, LockOutlined, PlusOutlined, SaveOutlined,
  SendOutlined,
} from "@ant-design/icons";
import dayjs from "dayjs";
import { errorMessage } from "@/core/api";
import { useAuth } from "@/core/auth";
import {
  useCategoryOptions, useHsnCodes, useProductTypeOptions, useSections,
  useSubcategoryOptions, useTaxes,
} from "@/features/products/api";
import {
  useAmendPurchase, useCancelPurchase, useCreatePurchase, useDealerBalance, useDealerOptions,
  usePostPurchase, usePurchase, useSilverPreview, useUpdatePurchase, type TransactionType,
} from "./api";
import { confirmCancelPurchase } from "./cancelPurchase";
import { moneyInput as m, roundMoney as R } from "@/core/money";
import { PurchaseDocuments, PurchaseGst } from "./PurchaseGst";
import { useRegisterState } from "@/features/gst/api";
import { CreditCard } from "@/features/gst/CreditCard";
import { PurchaseDealerNotes } from "@/features/purchaseReturns/DealerCreditNotes";
import { PurchaseHistoryDrawer } from "./PurchaseHistoryDrawer";
import { failedDialogMessage, showFailed } from "@/components/failedDialogState";
// Txn Adjust Type options (withdrawn types: a purchase that holds one keeps it), the Cash
// and Carry credit rule and the settlement rules — mirrors of the backend (pricing.py,
// service._compute_settlement), which is authoritative.
import {
  ADJUST_BY_TXN, PURE_WT_CHARGES_AS_WT, TAX_BASES, TAX_COMPONENTS, TAX_TYPES, adjustTypeOptions, crDr,
  SUBCATEGORY_MASTER, creditDateFor, creditDaysFor, creditFields, isAdjustTypeAllowed, keepSubcategory, lineClassificationProblems, matchingSgst,
  basisIsWhole, gstBasisProblems, keptTaxRates, lineHsnCodes, mismatchedSubcategory, missingLineFields, purchaseTaxOptions,
  roundWeight, roundWeightHalfEven, commonRatePerGram, ratePerGramProblems, roundOffProblems, settle, settlementProblems, subcategoriesFor, taxComplete, taxRowProblems,
  CASH_AND_CARRY, CREDIT_PAYMENT_MODE_NOTE, PAYMENT_MODES, PAYMENT_REFERENCE_MAX, availableModes, defaultPaymentAmount,
  initialPayments, invoiceTotal, netAfterSilver, paymentBalance, paymentEntryProblems, paymentProblems, paymentSummary, paymentsApply, paymentsPayload,
  calculationPurity, isPurityCorrection,
  type LineRequiredField, type NonMetalTotals, type PaymentRow, type SettlementLine, type TaxSelection,
} from "./purchaseRules";
import { SilverGiven } from "./SilverGiven";
import { metalPayload, type MetalRow } from "@/features/dealerTransactions/settlementRules";
import { pieceRateNotices, pieceRateNoticeText } from "./amendNotices";

const n = (v: unknown) => Number(v ?? 0) || 0;
// Weights are shown exactly as the backend stores them: callers round with the purchase's
// rule first (rw below); this only formats (and absorbs float noise in sums of 3-dp values).
const wt = (v: number) => roundWeight(v).toFixed(3);
const money = (v: number) => v.toFixed(2);

const CHOOSE_TAX = "Choose the tax again, as on the supplier's invoice: its rate was not kept when this purchase was posted.";

/** Tax select options; a held row that is not among them stays listed, flagged. */
function withHeld(rows: { id: number; label: string }[], held: { id: number; label: string } | null, why: string) {
  const options = rows.map((t) => ({ value: t.id, label: t.label }));
  return held && !rows.some((t) => t.id === held.id) ? [...options, { value: held.id, label: `${held.label} (${why})` }] : options;
}

const RECEIVED_TYPES = ["Direct Purchase", "Wornout", "Approval", "Job Work"];
const TRANSACTION_TYPES: { value: TransactionType; label: string }[] = [
  { value: "piece", label: "Piece" },
  { value: "gm", label: "gm" },
];
// Cells of the pricing method a row does not use: greyed so they read as inactive.
const INACTIVE_CELL = { style: { background: "#f1f5f9" } };
const BILL_VALUE_BY = ["Pure Weight", "Net Weight", "MC & Other Charge", "Net Weight & Value", "Pure Weight & Value", "Cash For Purchase", "NIL"];
/** A payment row of the form (Cash and Carry split payments). */
interface PayRow extends PaymentRow { key: string }
let payKey = 0;
const payRow = (p: PaymentRow = { mode: null, amount: null, reference: "" }): PayRow => ({ ...p, key: `p${++payKey}` });

interface Row {
  key: string;
  /** Existing line id — updated in place, never recreated. null = new line. */
  id: number | null;
  tagged_qty: number;
  tagged_g_wt: number;
  /** Fields locked because pieces are already tagged from this line. */
  locked: string[];
  /** Pricing method of this row; null = legacy row saved before Transaction Type. */
  transaction_type: TransactionType | null;
  hsn_id: number | null; category_id: number | null; subcategory_id: number | null; section_id: number | null;
  pcs: number; gross_wt: number; net_wt: number; purity: number; misc_cost: number; stone_cost: number;
  /** Owner 2026-12-12: the billed purity kept by a purity correction (null = none) and the
   *  purity as saved (null on a new row); see purchaseRules.calculationPurity. */
  billed_purity: number | null; saved_purity: number | null;
  calc_type: string; wastage: number; wst_type: string; touch_pct: number;
  mc_value: number; mc_units: string; piece_rate: number; piece_rate_units: string; rate_per_gram: number;
  tax_id: number | null; remark: string;
}

function blank(): Row {
  return {
    key: Math.random().toString(36).slice(2),
    id: null, tagged_qty: 0, tagged_g_wt: 0, locked: [],
    // New rows start weight-based (the form's existing behaviour); switch to Piece per row.
    transaction_type: "gm",
    hsn_id: null, category_id: null, subcategory_id: null, section_id: null,
    pcs: 0, gross_wt: 0, net_wt: 0, purity: 0, misc_cost: 0, stone_cost: 0,
    billed_purity: null, saved_purity: null,
    calc_type: "Touch in %", wastage: 0, wst_type: "%", touch_pct: 0,
    mc_value: 0, mc_units: "flat", piece_rate: 0, piece_rate_units: "flat", rate_per_gram: 0,
    tax_id: null, remark: "",
  };
}

// mirror of backend service._compute_item: Piece rows use Piece Rate x Pcs only,
// gm rows the weight-based formulas only, legacy rows the original combined maths.
// Money follows the server's convention (core/money.ts): entered amounts are taken to
// the nearest paisa (half-up) and every amount is rounded where it is produced.
// settlementRules (a purchase under the current rules): Metal Value = the STORED Pure Wt
// (3 dp, half-up) x this line's Rate/Grm, to the paisa. A historical purchase keeps its
// original calculation (unrounded Pure Wt x Rate/Grm inside the Sub Total).
function calcItem(r: Row, taxRate: number, settlementRules = false) {
  if (r.transaction_type === "piece") {
    const totPR = R(m(r.piece_rate) * n(r.pcs));
    const subTotal = R(totPR + m(r.stone_cost));
    const taxVal = R((subTotal * taxRate) / 100);
    return {
      gross: 0, net: 0, totWst: 0, pure: 0, mcAmt: 0, mcPerGram: 0, misc: 0, totPR, subTotal, taxVal,
      totalWithTax: subTotal + taxVal,
    };
  }
  const net = n(r.net_wt) || n(r.gross_wt);
  let totWst = 0;
  if (r.wst_type === "%") totWst = (net * n(r.wastage)) / 100;
  else if (r.wst_type === "/gm") totWst = net * n(r.wastage);
  else if (r.wst_type === "/pcs") totWst = n(r.pcs) * n(r.wastage);
  else totWst = n(r.wastage);
  const useTouch = (r.calc_type === "Touch in %" || r.calc_type === "Both") && n(r.touch_pct) > 0;
  const fineness = useTouch ? n(r.touch_pct) : calculationPurity(r);
  const pure = (net * fineness) / 100 + (r.calc_type === "Wastage" || r.calc_type === "Both" ? totWst : 0);
  const mcAmt = r.mc_units === "gm" ? R(m(r.mc_value) * net) : m(r.mc_value);
  const mcPerGram = r.mc_units === "gm" ? m(r.mc_value) : net ? R(m(r.mc_value) / net) : 0;
  const totPR = r.transaction_type === "gm" ? 0
    : R(r.piece_rate_units === "gm" ? m(r.piece_rate) * net : m(r.piece_rate) * n(r.pcs));
  const subTotal = settlementRules
    ? R(R(roundWeight(pure) * m(r.rate_per_gram)) + mcAmt + totPR + m(r.misc_cost) + m(r.stone_cost))
    : R(pure * m(r.rate_per_gram) + mcAmt + totPR + m(r.misc_cost) + m(r.stone_cost));
  const taxVal = R((subTotal * taxRate) / 100);
  return {
    gross: n(r.gross_wt), net, totWst, pure, mcAmt, mcPerGram, misc: m(r.misc_cost), totPR, subTotal, taxVal,
    totalWithTax: R(subTotal + taxVal),
  };
}

export function PurchaseFormPage() {
  const { id } = useParams();
  const pid = id ? Number(id) : undefined;
  const isEdit = Boolean(pid);
  const navigate = useNavigate();
  const { message, modal } = App.useApp();
  const { can } = useAuth();
  const cancel = useCancelPurchase();

  const { data: existing } = usePurchase(pid);
  const create = useCreatePurchase();
  const update = useUpdatePurchase(pid ?? 0);
  const amend = useAmendPurchase(pid ?? 0);
  const post = usePostPurchase();
  const [historyOpen, setHistoryOpen] = useState(false);
  const [reason, setReason] = useState("");

  // new | draft (freely editable) | amend (posted, authorised) | view (posted & locked, or cancelled)
  const isPosted = existing?.status === "posted";
  const isCancelled = existing?.status === "cancelled";
  // ?view=1 (owner 2026-12-17, item 5): opened from another screen to look at, read-only, even
  // for users who may amend or cancel it.
  const [params] = useSearchParams();
  const viewOnly = params.get("view") === "1";
  const mode: "new" | "draft" | "amend" | "view" =
    !isEdit ? "new"
      : isCancelled || viewOnly ? "view"
        : isPosted ? (can("purchase:amend") && !existing?.import_blocked ? "amend" : "view") : "draft";
  const readOnly = mode === "view";

  const { data: dealers } = useDealerOptions();
  const { data: productTypes } = useProductTypeOptions();
  const { data: categories } = useCategoryOptions();
  const { data: subcategories } = useSubcategoryOptions();
  const { data: sections } = useSections();
  const { data: hsnCodes } = useHsnCodes();
  const { data: taxes } = useTaxes();
  // header state
  const [dealerId, setDealerId] = useState<number | null>(null);
  const [productTypeId, setProductTypeId] = useState<number | null>(null);
  const [receivedType, setReceivedType] = useState("Direct Purchase");
  const [invoiceNo, setInvoiceNo] = useState("");
  const [txnType, setTxnType] = useState<"Value" | "Metal">("Metal");
  const [txnAdjustType, setTxnAdjustType] = useState("Pure Wt With Mc(Value)");
  // The Txn Adjust Type the saved purchase holds (a withdrawn type stays usable only then).
  const [heldAdjustType, setHeldAdjustType] = useState<string | null>(null);
  const [businessModel, setBusinessModel] = useState("Credit");
  const [crDays, setCrDays] = useState(0);
  const [creditDate, setCreditDate] = useState(dayjs());
  const [txnDate, setTxnDate] = useState(dayjs());
  const [rows, setRows] = useState<Row[]>([blank()]);
  const [billValueBy, setBillValueBy] = useState("Net Weight & Value");
  const [hallmarkCharge, setHallmarkCharge] = useState(0);
  const [hmTaxPct, setHmTaxPct] = useState(0);
  const [currentRate, setCurrentRate] = useState(0);
  const [taxDetailId, setTaxDetailId] = useState<number | null>(null);
  // Purchase-level tax (settlement rules): basis, type, and the SGST row of CGST + SGST.
  const [taxBasis, setTaxBasis] = useState("");
  const [taxType, setTaxType] = useState("");
  const [taxSgstId, setTaxSgstId] = useState<number | null>(null);
  const [roundOff, setRoundOff] = useState(0);
  // The Round Off the saved purchase holds (a negative one is kept while unchanged, ERP-DEV-005).
  const heldRoundOff = existing ? n(existing.round_off) : 0;
  const [tcs, setTcs] = useState(0);
  // Credit: an optional single Payment Mode. Cash and Carry: payments (one row per mode).
  const [payments, setPayments] = useState<PayRow[]>([]);
  // Highlight missing required inputs (line Category / Subcategory / Section, payments)
  // once Save & Post / Save Amendment was refused for them.
  const [showRequired, setShowRequired] = useState(false);
  // Cash and Carry, silver settlement as two sales: the silver given. A draft does not keep it, so a refused Save & Post
  // hands it to the draft's page.
  const handed = useLocation().state as { silver?: MetalRow[]; silverHsn?: string | null } | null;
  const [silver, setSilver] = useState<MetalRow[]>(handed?.silver ?? []);
  const [silverHsn, setSilverHsn] = useState<string | null>(handed?.silverHsn ?? null);     // null = the saved code, else the setting
  const [remark, setRemark] = useState("");
  const [tdsApplicable, setTdsApplicable] = useState(0);
  const [tdsSlab, setTdsSlab] = useState(0);

  // GST Phase 1A: the date on the supplier's invoice decides which tax applies, and a purchase whose tax is not changed
  // calculates with the rates saved on it.
  const [supplierDate, setSupplierDate] = useState<dayjs.Dayjs | null>(null);
  const [refreshSupplier, setRefreshSupplier] = useState(false);
  // GST Phase 1B: the shop pays the GST itself; silver settlement as two sales decides the tax basis.
  const [reverseCharge, setReverseCharge] = useState(false);
  const register = useRegisterState(txnDate.format("YYYY-MM-DD")).data;
  const twoSupply = existing && existing.status !== "draft" ? existing.metal_two_supply : register?.active ? register.metal_two_supply : null;
  const [taxConfirmed, setTaxConfirmed] = useState(false);     // historical purchase: the shown tax is right
  const taxDay = (supplierDate ?? txnDate).format("YYYY-MM-DD");
  const kept = useMemo(() => keptTaxRates(existing, { basis: taxBasis, type: taxType, mainId: taxDetailId, sgstId: taxSgstId }),
    [existing, taxBasis, taxType, taxDetailId, taxSgstId]);
  const taxRate = useMemo(() => {
    const m = new Map<number, number>();
    (taxes ?? []).forEach((t) => m.set(t.id, Number(t.rate)));
    kept?.forEach((rate, tid) => m.set(tid, rate));
    return m;
  }, [taxes, kept]);

  // A purchase recorded before the settlement rules keeps its original calculation
  // (Bill Value / Charges, line tax) and is not in the dealer ledger. A historical DRAFT
  // is shown under the current rules: saving it applies them.
  const legacy = Boolean(existing && existing.calc_version == null && existing.status !== "draft");
  const historicalDraft = Boolean(existing && existing.calc_version == null && existing.status === "draft");

  // Dealer CR/DR: the dealer's balance without this purchase (opening + ledger).
  const { data: liveBalance } = useDealerBalance(dealerId);
  const sameDealer = Boolean(existing && existing.dealer_id === dealerId);
  const prevValue = n(sameDealer ? existing?.cr_dr.previous_value : liveBalance?.bal_value);
  const prevMetal = n(sameDealer ? existing?.cr_dr.previous_metal : liveBalance?.bal_metal);
  const opening = sameDealer ? existing?.cr_dr : liveBalance;

  useEffect(() => {
    if (!existing) return;
    setDealerId(existing.dealer_id); setProductTypeId(existing.product_type_id);
    setReceivedType(existing.received_type); setInvoiceNo(existing.invoice_no);
    setTxnType(existing.txn_type as "Value" | "Metal"); setTxnAdjustType(existing.txn_adjust_type); setHeldAdjustType(existing.txn_adjust_type);
    setBusinessModel(existing.business_model); setCrDays(existing.cr_days);
    if (existing.credit_date) setCreditDate(dayjs(existing.credit_date));
    if (existing.transaction_date) setTxnDate(dayjs(existing.transaction_date));
    setBillValueBy(existing.bill_value_by);
    setHallmarkCharge(n(existing.hallmark_charge)); setHmTaxPct(n(existing.hm_tax_pct));
    setCurrentRate(n(existing.current_rate)); setTaxDetailId(existing.tax_detail_id);
    setTaxBasis(existing.tax_basis ?? ""); setTaxType(existing.tax_type ?? ""); setTaxSgstId(existing.tax_detail_sgst_id ?? null);
    setReverseCharge(existing.reverse_charge);
    setSupplierDate(existing.supplier_invoice_date ? dayjs(existing.supplier_invoice_date) : null);
    setRoundOff(n(existing.round_off)); setTcs(n(existing.tcs_collected));
    setRemark(existing.remark);
    // A purchase recorded with a single Payment Mode before split payments opens (when it
    // can be edited) with that mode pre-filled for the full Net Payable, to be checked.
    const editable = !viewOnly && (existing.status === "draft" || (existing.status === "posted" && can("purchase:amend")));
    // Posted before its GST rate was kept (owner 2026-12-25): the tax is chosen again, never filled in from today's rates.
    if (editable && existing.tax_choice_needed && existing.calc_version != null) { setTaxType(""); setTaxDetailId(null); setTaxSgstId(null); }
    setPayments(initialPayments(existing.payments ?? [], editable ? existing.recorded_payment_mode : null,
      n(existing.pay_amount)).map(payRow));
    if (existing.status !== "draft") {
      const s = existing.silver;
      setSilver(s && (s.status === "active" || existing.status === "cancelled") ? s.rows.map((r) => ({ gross_wt: r.gross_wt, purity_pct: r.purity_pct })) : []);
    }
    setTdsApplicable(n(existing.tds_applicable_amt)); setTdsSlab(n(existing.tds_slab_pct));
    setRows(existing.items.map((it) => ({
      key: String(it.id),
      id: it.id, tagged_qty: it.tagged_qty ?? 0, tagged_g_wt: n(it.tagged_g_wt),
      locked: it.locked_fields ?? [],
      transaction_type: it.transaction_type ?? null,
      hsn_id: it.hsn?.id ?? null, category_id: it.category?.id ?? null,
      subcategory_id: it.subcategory?.id ?? null, section_id: it.section?.id ?? null,
      pcs: n(it.pcs), gross_wt: n(it.gross_wt), net_wt: n(it.net_wt), purity: n(it.purity),
      billed_purity: it.billed_purity == null ? null : n(it.billed_purity), saved_purity: n(it.purity),
      misc_cost: n(it.misc_cost), stone_cost: n(it.stone_cost), calc_type: it.calc_type,
      wastage: n(it.wastage), wst_type: it.wst_type, touch_pct: n(it.touch_pct),
      mc_value: n(it.mc_value), mc_units: it.mc_units, piece_rate: n(it.piece_rate),
      piece_rate_units: it.piece_rate_units, rate_per_gram: n(it.rate_per_gram),
      tax_id: it.tax?.id ?? null, remark: it.remark,
    })));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [existing]);

  function setCell(key: string, patch: Partial<Row>) {
    setRows((rs) => rs.map((r) => (r.key === key ? { ...r, ...patch } : r)));
  }
  const addRow = () => setRows((rs) => [...rs, blank()]);
  // A line with tagged pieces can never be removed (its id is referenced by inventory).
  const removeRow = (key: string) =>
    setRows((rs) => (rs.length > 1 ? rs.filter((r) => r.key !== key || r.tagged_qty > 0) : rs));
  const isLocked = (r: Row, f: string) => r.locked.includes(f);
  // A Subcategory must belong to its row's Category (enforced by the backend too).
  const subsFor = (catId: number | null) => subcategoriesFor(subcategories ?? [], catId);
  // Changing the Category clears a Subcategory that does not belong to the new one.
  const subOf = (subId: number | null, catId: number | null) => keepSubcategory(subcategories ?? [], subId, catId);
  /** Highlights a required line input left empty (or a Subcategory of another Category)
   *  after posting / amending was refused. */
  const lineStatus = (r: Row, f: LineRequiredField) =>
    showRequired && (missingLineFields(r).includes(f)
      || (f === "subcategory_id" && mismatchedSubcategory(r, subcategories ?? []) != null)) ? "error" as const : undefined;

  // Rate/Grm cell: missing (once posting was tried) or not the rate the other weight lines share.
  const rateStatus = (r: Row) => {
    if (legacy || byPiece(r)) return undefined;
    const rate = m(r.rate_per_gram);
    if (rate <= 0) return showRequired ? "error" as const : undefined;
    const lines = rows.map((x) => ({ transactionType: x.transaction_type, ratePerGram: m(x.rate_per_gram) }));
    return commonRatePerGram(lines) == null && ratePerGramProblems(lines).some((p) => p.startsWith("All weight"))
      ? "error" as const : undefined;
  };

  const dealerShort = (dealers ?? []).find((dl) => dl.id === dealerId)?.short_code ?? "";

  // HSN codes of the Product Type, and the code of the line's own category, which is suggested when the category is chosen.
  const categoryHsn = (catId: number | null) => (categories ?? []).find((c) => c.id === catId)?.hsn_id ?? null;
  const hsnOptions = (r: Row) => lineHsnCodes(hsnCodes ?? [], productTypeId, categoryHsn(r.category_id), r.hsn_id)
    .map((h) => ({ value: h.id, label: `${h.hsn_name} — ${h.hsn_code}` }));
  // When Product Type changes, clear any line HSN that belongs neither to it nor to the line's category.
  useEffect(() => {
    if (productTypeId == null || !hsnCodes || !categories) return;
    const typeOf = new Map(hsnCodes.map((h) => [h.id, h.product_type?.id ?? null]));
    setRows((rs) => rs.map((r) => (r.hsn_id == null || typeOf.get(r.hsn_id) === productTypeId || r.hsn_id === categoryHsn(r.category_id)
      ? r : { ...r, hsn_id: null })));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [productTypeId, hsnCodes, categories]);

  const choiceNeeded = mode === "amend" && Boolean(existing?.tax_choice_needed);
  const tax: TaxSelection = { basis: taxBasis, type: taxType, mainId: taxDetailId, sgstId: taxSgstId };
  // Weight rounding, 3 dp: ROUND_HALF_UP (approved rule); a historical purchase keeps its
  // original half-even rounding, exactly as the backend stores it.
  const rw = legacy ? roundWeightHalfEven : roundWeight;
  // Line tax exists only on historical purchases (read-only); the current rules have none.
  const lineTaxRate = (r: Row) => (legacy ? taxRate.get(r.tax_id ?? -1) ?? 0 : 0);
  const lineCalc = (r: Row) => calcItem(r, lineTaxRate(r), !legacy);
  // Purchase tax rows (settlement rules): Purchase purpose only; SGST at the CGST row's rate.
  const taxRow = (taxId: number | null) => (taxes ?? []).find((t) => t.id === taxId) ?? null;
  const mainTaxRow = taxRow(taxDetailId);
  const sgstTaxRow = taxRow(taxSgstId);

  // live totals + header calc
  const calc = useMemo(() => {
    let pcs = 0, g = 0, net = 0, pure = 0, mcAmt = 0, pr = 0, stone = 0, misc = 0, lineSub = 0, lineTax = 0;
    const sLines: SettlementLine[] = [];
    for (const r of rows) {
      const c = lineCalc(r);
      // Totals are sums of the rounded line weights, as the backend stores them.
      pcs += n(r.pcs); g += rw(c.gross); net += rw(c.net); pure += rw(c.pure);
      mcAmt += c.mcAmt; pr += c.totPR; stone += m(r.stone_cost); misc += c.misc;
      lineSub += c.subTotal; lineTax += c.taxVal;
      sLines.push({
        transactionType: r.transaction_type, pure: rw(c.pure), subTotal: c.subTotal,
        charges: R(c.mcAmt + c.misc + m(r.stone_cost)), pieceValue: c.totPR, ratePerGram: m(r.rate_per_gram),
      });
    }
    const charges = R(mcAmt + pr + misc + stone);
    const rate = m(currentRate);
    let bill = 0;
    if (billValueBy === "Pure Weight") bill = pure * rate;
    else if (billValueBy === "Net Weight") bill = net * rate;
    else if (billValueBy === "MC & Other Charge") bill = charges;
    else if (billValueBy === "Net Weight & Value") bill = net * rate + charges;
    else if (billValueBy === "Pure Weight & Value") bill = pure * rate + charges;
    else if (billValueBy === "Cash For Purchase") bill = lineSub;
    bill = R(bill);
    const hm = m(hallmarkCharge);
    const hmTaxValue = R((hm * hmTaxPct) / 100);
    const hmTaxWithCharge = R(hm + hmTaxValue);
    const headerTax = taxDetailId ? R((bill * (taxRate.get(taxDetailId) ?? 0)) / 100) : R(lineTax);
    const totalWithTax = R(bill + hmTaxWithCharge + headerTax + m(tcs) + m(roundOff));
    const tdsAmt = R((m(tdsApplicable) * tdsSlab) / 100);
    // Settlement rules: purchase-level tax on the chosen basis, Txn Adjust Type settlement.
    const rates = taxComplete(tax)
      ? [taxRate.get(taxDetailId ?? -1) ?? 0, ...(taxType === "CGST + SGST" ? [taxRate.get(taxSgstId ?? -1) ?? 0] : [])]
      : [];
    const base = { adjustType: txnAdjustType, lines: sLines, taxBasis, taxRates: rates, tcs: m(tcs), tds: tdsAmt };
    const withRoundOff = settle({ ...base, roundOff: m(roundOff) });
    // Round Off only applies with a monetary settlement (it does not decide that itself).
    const s = withRoundOff.hasMonetary ? withRoundOff : settle({ ...base, roundOff: 0 });
    const totals: NonMetalTotals = { mcAmt: R(mcAmt), pieceValue: R(pr), misc: R(misc), stone: R(stone) };
    // Stone Cost is historical only: a purchase under the current rules must have none.
    const stoneRows = rows.map((r, i) => (m(r.stone_cost) !== 0 ? i + 1 : 0)).filter(Boolean)
      .map((i) => `Row ${i}: Stone Cost is no longer used for new purchases (it must be 0).`);
    return {
      pcs, g, net, pure, mcAmt: R(mcAmt), pr: R(pr), stone: R(stone), misc: R(misc), bill, hmTaxValue, hmTaxWithCharge,
      headerTax, totalWithTax, tdsAmt, payAmt: R(totalWithTax - tdsAmt),
      s, problems: [...stoneRows, ...taxRowProblems(taxType, mainTaxRow, sgstTaxRow, taxDay, kept != null),
        ...(legacy ? [] : ratePerGramProblems(sLines)), ...(legacy ? [] : gstBasisProblems(twoSupply, txnAdjustType, taxBasis)),
        ...settlementProblems(txnAdjustType, sLines, s, tax, totals),
        ...(legacy ? [] : roundOffProblems(s.hasMonetary ? m(roundOff) : 0, heldRoundOff, s))],
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [rows, taxRate, taxes, billValueBy, currentRate, hallmarkCharge, hmTaxPct, taxDetailId, taxSgstId, taxBasis, taxType,
    txnAdjustType, tcs, roundOff, tdsApplicable, tdsSlab, legacy, heldRoundOff, kept, taxDay, twoSupply]);
  const roundOffOn = legacy || calc.s.hasMonetary;
  // Silver given on a Cash and Carry purchase: its Metal Invoice comes from the backend, which decides.
  const twoSales = !legacy && businessModel === CASH_AND_CARRY && Boolean(twoSupply);
  const savedSilver = existing?.silver ?? null;
  const silverRows = twoSales ? metalPayload(silver) : [];
  const askSilver = twoSales && !readOnly && dealerId != null && silverRows.every((r) => n(r.purity_pct) > 0)
    && (silverRows.length > 0 || (mode === "amend" && savedSilver?.status === "active"));
  const silverAsk = useSilverPreview(askSilver ? {
    purchase_id: mode === "amend" ? pid : null, dealer_id: dealerId, transaction_date: txnDate.format("YYYY-MM-DD"),
    silver: silverRows, silver_hsn: silverRows.length ? silverHsn : null, refresh_supplier: refreshSupplier,
  } : null);
  const silverFigures = readOnly ? savedSilver : silverRows.length ? silverAsk.data?.figures ?? null : null;
  const silverError = askSilver && silverAsk.isError ? errorMessage(silverAsk.error) : "";
  const silverProblems = readOnly || !silverRows.length || (silverFigures && !silverError && !silverAsk.isPlaceholderData) ? []
    : [silverError || (dealerId == null ? "Choose the dealer to value the silver given"
      : askSilver ? "The value of the silver given is still being worked out" : "Enter the purity of the silver given")];
  const invoice = legacy ? 0 : invoiceTotal(calc.s);
  // Silver taken off by an amendment no longer counts; on a cancelled purchase it stays as it was settled.
  const counted = !readOnly || savedSilver?.status === "active"
    || (isCancelled && netAfterSilver(invoice, n(savedSilver?.total)).net === n(existing?.pay_amount));
  const silverTotal = counted ? n(silverFigures?.total) : 0;
  const settled = netAfterSilver(invoice, silverTotal);
  // What this purchase settles and adds to the dealer's outstanding balance.
  const currValue = legacy ? n(existing?.cr_dr.curr_txn_value) : twoSales ? settled.net : calc.s.netPayable;
  const currMetal = legacy ? n(existing?.cr_dr.curr_txn_metal) : twoSales ? 0 : calc.s.settlePure;
  const credit_ = !legacy && !isCancelled && businessModel === "Credit";
  const addedValue = credit_ ? currValue : twoSales && !isCancelled ? -settled.dealerOwes : 0;
  const addedMetal = credit_ ? currMetal : 0;

  /** One row as sent to the API. Only the row's own pricing method's inputs are sent:
   *  values left in the other method's (disabled) fields are kept on screen while
   *  editing, but are sent as 0 so they are never saved or priced. */
  function rowPayload(r: Row) {
    const piece = r.transaction_type === "piece";
    const gm = r.transaction_type === "gm";
    const w = (v: number) => String(piece ? 0 : v);
    return {
      id: r.id, transaction_type: r.transaction_type, hsn_id: r.hsn_id, category_id: r.category_id,
      subcategory_id: r.subcategory_id, section_id: r.section_id, pcs: r.pcs,
      gross_wt: w(r.gross_wt), net_wt: w(r.net_wt), purity: w(r.purity), misc_cost: w(r.misc_cost),
      stone_cost: String(r.stone_cost), calc_type: r.calc_type, wastage: w(r.wastage), wst_type: r.wst_type,
      touch_pct: w(r.touch_pct), mc_value: w(r.mc_value), mc_units: r.mc_units,
      piece_rate: String(gm ? 0 : r.piece_rate), piece_rate_units: piece ? "flat" : r.piece_rate_units,
      rate_per_gram: w(r.rate_per_gram), remark: r.remark,
      // Line tax exists only on historical purchases (kept unchanged, never re-entered).
      ...(legacy ? { tax_id: r.tax_id } : {}),
    };
  }

  // Cr.Days / Credit Date as shown and saved (Cash and Carry: 0 days, Credit Date = Transaction Date).
  const credit = creditFields(businessModel, crDays, creditDate.format("YYYY-MM-DD"), txnDate.format("YYYY-MM-DD"));
  // ERP-DEV-065: Credit Days and Credit Date follow each other from the Transaction Date;
  // a new Transaction Date keeps the Credit Days and moves the Credit Date.
  const ymd = (d: dayjs.Dayjs) => d.format("YYYY-MM-DD");
  const changeCrDays = (days: number) => {
    const d = Math.max(0, Math.trunc(days));
    setCrDays(d); setCreditDate(dayjs(creditDateFor(ymd(txnDate), d)));
  };
  const changeCreditDate = (v: dayjs.Dayjs) => { setCreditDate(v); setCrDays(creditDaysFor(ymd(txnDate), ymd(v))); };
  const changeTxnDate = (v: dayjs.Dayjs) => { setTxnDate(v); setCreditDate(dayjs(creditDateFor(ymd(v), crDays))); };
  // Cash and Carry payments: what must be paid (Net Payable after TDS) and what is entered.
  const cashAndCarry = paymentsApply(businessModel);
  const netPayable = legacy ? calc.payAmt : twoSales ? settled.net : calc.s.netPayable;
  const payBalance = paymentBalance(netPayable, payments.filter((p) => p.mode));
  // Blocks every save (the backend refuses them on a draft too).
  const paymentEntryErrors = cashAndCarry ? paymentEntryProblems(payments) : [];
  // Posting / amending: the payments must equal Net Payable (a draft may be incomplete).
  const paymentErrors = paymentProblems(businessModel, netPayable, payments);
  // Every line needs a Category, a matching Subcategory and a Section to be posted or amended.
  const lineProblems = lineClassificationProblems(rows, subcategories ?? [], categories ?? []);
  const requiredProblems = [...lineProblems, ...silverProblems, ...paymentEntryErrors, ...(silverProblems.length ? [] : paymentErrors)];
  // Historical purchases keep their original calculation: only the required inputs are listed.
  const postProblems = [...(legacy ? [] : calc.problems), ...requiredProblems];
  /** Refuses Save Draft while a payment row cannot be saved (no mode, a mode twice). */
  function entryBlocks(): boolean {
    if (paymentEntryErrors.length === 0) return false;
    setShowRequired(true);
    message.error(`${paymentEntryErrors[0]}.`);
    return true;
  }
  /** Refuses Save & Post / Save Amendment while a required input is missing (line Category,
   *  Subcategory, Section; Cash and Carry payments equal to Net Payable), keeping every input
   *  and highlighting them. */
  function requiredBlocks(): boolean {
    if (requiredProblems.length === 0) return false;
    setShowRequired(true);
    const more = requiredProblems.length - 1;
    message.error(`${requiredProblems[0]}.${more > 0 ? ` (${more} more listed in the form)` : ""}`);
    return true;
  }

  function buildPayload() {
    return {
      invoice_no: invoiceNo, dealer_id: dealerId, product_type_id: productTypeId,
      received_type: receivedType, txn_type: txnType, txn_adjust_type: txnAdjustType,
      business_model: businessModel, cr_days: credit.crDays,
      credit_date: credit.creditDate, transaction_date: txnDate.format("YYYY-MM-DD"),
      supplier_invoice_date: supplierDate?.format("YYYY-MM-DD") ?? null,
      // Historical purchases keep their frozen Bill Value / Hallmark / Current Rate / tax
      // inputs (the backend keeps them when not sent). The settlement rules use the
      // purchase-level tax and send Round Off only with a monetary settlement.
      ...(legacy ? {} : {
        tax_basis: taxBasis, tax_type: taxType, tax_detail_id: taxDetailId,
        tax_detail_sgst_id: taxType === "CGST + SGST" ? taxSgstId : null, reverse_charge: reverseCharge,
      }),
      round_off: String(roundOffOn ? roundOff : 0), tcs_collected: String(tcs),
      // Cash and Carry: the payments (its Payment Mode is derived from them by the server).
      // Credit: the optional single mode, and payments [] (removes any, after confirmation).
      // Cash and Carry: derived from the payments. Credit: always blank (ERP-DEV-008).
      payment_mode: "", payments: paymentsPayload(businessModel, payments), remark,
      tds_applicable_amt: String(tdsApplicable), tds_slab_pct: String(tdsSlab),
      items: rows.map(rowPayload),
    };
  }

  /** PUR-029: a duplicate dealer invoice is acknowledged in the Failed dialog; any other
   *  error keeps the usual message. The form keeps everything the user entered. */
  function reportError(e: unknown) {
    const failed = failedDialogMessage(e);
    if (failed && showFailed(failed)) return;
    message.error(errorMessage(e));
  }

  // ---------------------------------------------------------------- payments
  const setPay = (key: string, patch: Partial<PaymentRow>) =>
    setPayments((ps) => ps.map((p) => (p.key === key ? { ...p, ...patch } : p)));
  /** Choosing a mode fills an EMPTY amount with what the other rows leave unpaid; an
   *  entered amount is never overwritten. */
  function choosePayMode(key: string, mode: string | null) {
    setPayments((ps) => ps.map((p, i) => (p.key !== key ? p : {
      ...p, mode, amount: mode && p.amount == null ? defaultPaymentAmount(netPayable, ps, i) : p.amount,
    })));
  }
  const addPayment = () => setPayments((ps) => (ps.length < PAYMENT_MODES.length ? [...ps, payRow()] : ps));
  const removePayment = (key: string) => setPayments((ps) => ps.filter((p) => p.key !== key));
  /** Credit <-> Cash and Carry. Leaving Cash and Carry removes the payments, after a
   *  confirmation when any were entered; entering it starts with one empty payment row. */
  function changeBusinessModel(next: string) {
    if (next === businessModel) return;
    if (next === CASH_AND_CARRY) {
      setBusinessModel(next);
      setPayments((ps) => (ps.length ? ps : [payRow()]));
      return;
    }
    const entered = payments.filter((p) => p.mode || p.amount);
    if (entered.length === 0) { setPayments([]); setBusinessModel(next); return; }
    modal.confirm({
      title: `Switch to ${next}?`,
      content: `The payments entered (${entered.map((p) => `${p.mode ?? "no mode"} ${money(m(p.amount))}`).join(", ")}) will be removed: `
        + "a Credit purchase records no payments here. Its outstanding amount goes to the dealer's balance when posted.",
      okText: `Switch to ${next}`, cancelText: "Keep Cash and Carry",
      onOk: () => { setPayments([]); setBusinessModel(next); },
    });
  }

  /** Save a draft (create or edit), optionally posting it straight after. */
  async function saveDraft(andPost: boolean) {
    if (!dealerId) { message.error("Select a dealer"); return; }
    if (!invoiceNo.trim()) { message.error("Purchase Invoice No is required"); return; }
    if (entryBlocks()) return;
    if (andPost && requiredBlocks()) return;
    let savedId = pid;
    try {
      if (isEdit) await update.mutateAsync(buildPayload());
      else savedId = (await create.mutateAsync(buildPayload())).id;
    } catch (e) { reportError(e); return; }
    if (!andPost) {
      message.success(silverRows.length ? "Draft saved without the silver given: enter it again when you post" : "Draft saved");
      navigate("/dealers-purchase");
      return;
    }
    try {
      const p = await post.mutateAsync({ id: savedId!, silver: silverRows, silver_hsn: silverRows.length ? silverHsn : null });
      message.success(`Posted — Purchase ID ${p.receipt_no}. The purchase is now locked.`);
      navigate("/dealers-purchase");
    } catch (e) {
      reportError(e);
      if (!isEdit) navigate(`/dealers-purchase/${savedId}/edit`, { state: { silver: silverRows, silverHsn } }); // kept as a draft
    }
  }

  /** Controlled amendment of a posted purchase (authorised roles only). */
  async function saveAmendment() {
    if (reason.trim().length < 5) { message.error("Enter the reason for this amendment (min 5 characters)."); return; }
    if (entryBlocks() || requiredBlocks()) return;
    if (choiceNeeded && (legacy ? !taxConfirmed : taxBasis && !taxComplete(tax))) { message.error(CHOOSE_TAX); return; }
    // ERP-DEV-033 3d: say before saving that a Piece Rate change reaches tagged pieces.
    const notices = pieceRateNotices(rows, existing?.items ?? []);
    if (notices.length) {
      modal.confirm({
        title: "This amendment changes the Piece Rate of tagged pieces",
        width: 560,
        content: <div>{notices.map((n) => <p key={n.lineNo} style={{ marginBottom: 6 }}>{pieceRateNoticeText(n)}</p>)}
          <p style={{ marginBottom: 0 }}>Each re-rated piece records the old and new rate in its Change History.</p></div>,
        okText: "Save Amendment",
        onOk: doAmend,
      });
      return;
    }
    await doAmend();
  }

  async function doAmend() {
    try {
      await amend.mutateAsync({
        ...buildPayload(), reason: reason.trim(), refresh_supplier: refreshSupplier,
        tax_selected: choiceNeeded && (legacy ? taxConfirmed : true), ...(twoSales ? { silver: silverRows, silver_hsn: silverRows.length ? silverHsn : null } : {}),
      });
      message.success("Amendment saved and recorded in the change history.");
      setReason("");
      // Save and exit (ERP-DEV-013); the list keeps its filters, sorting and page (listState).
      navigate("/dealers-purchase");
    } catch (e) { reportError(e); }   // refused: stay here with every input kept
  }

  const opt = (arr: { id: number; name?: string; label?: string }[] | undefined) =>
    (arr ?? []).map((x) => ({ value: x.id, label: x.label ?? x.name }));
  // Transaction Type: a Piece row disables the weight-based fields, a gm row the
  // piece-rate fields. Legacy rows (null) keep every field, as before.
  const byPiece = (r: Row) => r.transaction_type === "piece";
  const byGm = (r: Row) => r.transaction_type === "gm";
  const wCell = (r: Row) => (byPiece(r) ? INACTIVE_CELL : {});
  const pCell = (r: Row) => (byGm(r) ? INACTIVE_CELL : {});
  const NA = <Typography.Text type="secondary">—</Typography.Text>;
  const wstDisabled = (r: Row) => byPiece(r) || r.calc_type === "Touch in %";
  const touchDisabled = (r: Row) => byPiece(r) || r.calc_type === "Wastage";
  const hasLegacy = rows.some((r) => r.transaction_type === null);

  const taggedCol = {
    title: "Tagged", width: 84, fixed: "left" as const,
    render: (_v: unknown, r: Row) => r.id == null ? <Tag color="blue">New</Tag> : (
      <Tooltip title={r.tagged_qty ? `${r.tagged_qty} piece(s) tagged${r.transaction_type === "piece" ? "" : ` (${wt(r.tagged_g_wt)} g)`}. Category, Subcategory and Transaction Type are locked (a Purity change corrects the pieces in stock only); Qty can't go below ${r.tagged_qty}.` : "Nothing tagged yet"}>
        <Tag color={r.tagged_qty ? "green" : "default"} icon={r.tagged_qty ? <LockOutlined /> : undefined}>{r.tagged_qty}/{r.pcs}</Tag>
      </Tooltip>
    ),
  };

  const cols = [
    { title: "#", width: 38, fixed: "left" as const, render: (_v: unknown, _r: Row, i: number) => i + 1 },
    ...(isPosted || isCancelled ? [taggedCol] : []),
    { title: "HSN", width: 150, render: (_v: unknown, r: Row) => <Select showSearch optionFilterProp="label" placeholder={productTypeId ? "HSN" : "Select Product Type"} style={{ width: 140 }} allowClear value={r.hsn_id ?? undefined} options={hsnOptions(r)} notFoundContent={productTypeId ? "No HSN for this type" : "Select Product Type first"} onChange={(v) => setCell(r.key, { hsn_id: v ?? null })} /> },
    { title: "Category *", width: 140, render: (_v: unknown, r: Row) => <Select showSearch optionFilterProp="label" placeholder="Category" style={{ width: 130 }} status={lineStatus(r, "category_id")} disabled={isLocked(r, "category_id")} allowClear value={r.category_id ?? undefined} options={opt(categories)} onChange={(v) => setCell(r.key, { category_id: v ?? null, subcategory_id: subOf(r.subcategory_id, v ?? null), hsn_id: categoryHsn(v ?? null) ?? r.hsn_id })} /> },
    {
      title: "Subcategory *", width: 140,
      render: (_v: unknown, r: Row) => {
        // A Category with no subcategories cannot be posted: say where to add one.
        const none = r.category_id != null && subsFor(r.category_id).length === 0;
        const hint = `No subcategories for this Category. Add one under ${SUBCATEGORY_MASTER}.`;
        return (
          <Tooltip title={none && !isLocked(r, "subcategory_id") ? hint : undefined}>
            <Select showSearch optionFilterProp="label" placeholder={none ? "None set up" : "Sub"} style={{ width: 130 }}
              status={lineStatus(r, "subcategory_id")} disabled={isLocked(r, "subcategory_id")} allowClear
              value={r.subcategory_id ?? undefined} options={opt(subsFor(r.category_id))}
              notFoundContent={none ? hint : undefined} onChange={(v) => setCell(r.key, { subcategory_id: v ?? null })} />
          </Tooltip>
        );
      },
    },
    { title: "Section *", width: 140, render: (_v: unknown, r: Row) => <Select showSearch optionFilterProp="label" placeholder="Section" style={{ width: 130 }} status={lineStatus(r, "section_id")} allowClear value={r.section_id ?? undefined} options={opt(sections)} onChange={(v) => setCell(r.key, { section_id: v ?? null })} /> },
    {
      title: "Transaction Type", width: 118,
      render: (_v: unknown, r: Row) => (
        <Tooltip title={r.tagged_qty > 0
          ? "Pieces are already tagged from this row, so its Transaction Type is fixed."
          : r.transaction_type === null
            ? "Legacy row: saved before Transaction Type and priced by the original combined method. Choose Piece or gm to convert it."
            : undefined}>
          <Select<TransactionType> style={{ width: 108 }} placeholder="Legacy" value={r.transaction_type ?? undefined}
            disabled={r.tagged_qty > 0 || isLocked(r, "transaction_type")}
            options={TRANSACTION_TYPES}
            onChange={(v) => setCell(r.key, { transaction_type: v })} />
        </Tooltip>
      ),
    },
    { title: "Pcs*", width: 66, render: (_v: unknown, r: Row) => <InputNumber min={r.tagged_qty} style={{ width: 60 }} value={r.pcs} onChange={(v) => setCell(r.key, { pcs: n(v) })} /> },
    // Right after Pcs (ERP-DEV-009): required (> 0) on every weight line to post or amend, and the
    // same on all of them (ERP-DEV-010); a Piece row has none.
    { title: <Tooltip title="Required on every weight line, and the same on all of them">Rate/Grm{legacy ? "" : "*"}</Tooltip>, width: 88, onCell: wCell,
      render: (_v: unknown, r: Row) => <InputNumber min={0} disabled={byPiece(r)} style={{ width: 80 }} value={r.rate_per_gram}
        status={rateStatus(r)} onChange={(v) => setCell(r.key, { rate_per_gram: n(v) })} /> },
    { title: "Gross Wt*", width: 90, onCell: wCell, render: (_v: unknown, r: Row) => <InputNumber min={r.tagged_g_wt} step={0.001} disabled={byPiece(r)} style={{ width: 82 }} value={r.gross_wt} onChange={(v) => setCell(r.key, { gross_wt: n(v) })} /> },
    { title: "Net Wt", width: 90, onCell: wCell, render: (_v: unknown, r: Row) => <InputNumber min={0} step={0.001} disabled={byPiece(r)} style={{ width: 82 }} value={r.net_wt} onChange={(v) => setCell(r.key, { net_wt: n(v) })} /> },
    { title: "Purity%*", width: 80, onCell: wCell, render: (_v: unknown, r: Row) => (
      <div>
        <InputNumber min={0} max={100} disabled={byPiece(r) || isLocked(r, "purity")} style={{ width: 72 }} value={r.purity} onChange={(v) => setCell(r.key, { purity: n(v) })} />
        {/* Owner 2026-12-12: a purity correction keeps the purchase figures at the billed purity. */}
        {(isPurityCorrection(r) || r.billed_purity !== null) && (
          <Tooltip title="Purity correction: the purchase figures (Pure Wt, settlement, dealer balance) stay at the billed purity; the pieces still in stock take the new purity, sold pieces and Tag Numbers do not change.">
            <div style={{ fontSize: 11, color: "#A9822F" }}>Billed {calculationPurity(r)}</div>
          </Tooltip>
        )}
      </div>
    ) },
    { title: "Misc Cost", width: 84, onCell: wCell, render: (_v: unknown, r: Row) => <InputNumber min={0} disabled={byPiece(r)} style={{ width: 76 }} value={r.misc_cost} onChange={(v) => setCell(r.key, { misc_cost: n(v) })} /> },
    { title: "Calc Type", width: 110, onCell: wCell, render: (_v: unknown, r: Row) => <Select style={{ width: 104 }} disabled={byPiece(r)} value={r.calc_type} options={["Wastage", "Touch in %", "Both"].map((x) => ({ value: x, label: x }))} onChange={(v) => setCell(r.key, { calc_type: v })} /> },
    { title: "Wastage", width: 80, onCell: wCell, render: (_v: unknown, r: Row) => <InputNumber min={0} disabled={wstDisabled(r)} style={{ width: 72 }} value={r.wastage} onChange={(v) => setCell(r.key, { wastage: n(v) })} /> },
    { title: "Wst Type", width: 84, onCell: wCell, render: (_v: unknown, r: Row) => <Select disabled={wstDisabled(r)} style={{ width: 78 }} value={r.wst_type} options={["/gm", "flat", "%", "/pcs"].map((x) => ({ value: x, label: x }))} onChange={(v) => setCell(r.key, { wst_type: v })} /> },
    { title: "Tot Wst", width: 78, align: "right" as const, onCell: wCell, render: (_v: unknown, r: Row) => byPiece(r) ? NA : <b>{wt(rw(calcItem(r, 0).totWst))}</b> },
    { title: "Touch%", width: 80, onCell: wCell, render: (_v: unknown, r: Row) => <InputNumber min={0} max={100} disabled={touchDisabled(r)} style={{ width: 72 }} value={r.touch_pct} onChange={(v) => setCell(r.key, { touch_pct: n(v) })} /> },
    { title: "Pure Wt", width: 80, align: "right" as const, onCell: wCell, render: (_v: unknown, r: Row) => byPiece(r) ? NA : <b>{wt(rw(calcItem(r, 0).pure))}</b> },
    { title: "MC Value", width: 84, onCell: wCell, render: (_v: unknown, r: Row) => <InputNumber min={0} disabled={byPiece(r)} style={{ width: 76 }} value={r.mc_value} onChange={(v) => setCell(r.key, { mc_value: n(v) })} /> },
    { title: "MC Units", width: 80, onCell: wCell, render: (_v: unknown, r: Row) => <Select style={{ width: 72 }} disabled={byPiece(r)} value={r.mc_units} options={["flat", "gm"].map((x) => ({ value: x, label: x }))} onChange={(v) => setCell(r.key, { mc_units: v })} /> },
    { title: "MC/Grm", width: 78, align: "right" as const, onCell: wCell, render: (_v: unknown, r: Row) => byPiece(r) ? NA : money(calcItem(r, 0).mcPerGram) },
    { title: "MC Amt", width: 82, align: "right" as const, onCell: wCell, render: (_v: unknown, r: Row) => byPiece(r) ? NA : money(calcItem(r, 0).mcAmt) },
    { title: "Piece Rate", width: 88, onCell: pCell, render: (_v: unknown, r: Row) => <InputNumber min={0} disabled={byGm(r)} style={{ width: 80 }} value={r.piece_rate} onChange={(v) => setCell(r.key, { piece_rate: n(v) })} /> },
    {
      // PR Units: a Piece row is always priced per piece, so the unit is fixed there.
      // The per-gram option exists only on legacy rows (historical "gm" values).
      title: "PR Units", width: 78, onCell: pCell,
      render: (_v: unknown, r: Row) => r.transaction_type === null
        ? <Select style={{ width: 72 }} value={r.piece_rate_units} options={[{ value: "flat", label: "Piece" }, { value: "gm", label: "gm" }]} onChange={(v) => setCell(r.key, { piece_rate_units: v })} />
        : byPiece(r)
          ? <Tooltip title="Piece rows are priced per piece"><span>Piece</span></Tooltip>
          : <Select style={{ width: 72 }} disabled value="flat" options={[{ value: "flat", label: "Piece" }]} />,
    },
    { title: "Tot P.Rate", width: 90, align: "right" as const, onCell: pCell, render: (_v: unknown, r: Row) => byGm(r) ? NA : money(calcItem(r, 0).totPR) },
    { title: "Sub Total", width: 96, align: "right" as const, render: (_v: unknown, r: Row) => <b>{money(lineCalc(r).subTotal)}</b> },
    // Converted charge weight (Pure Wt With Charges as Wt): the line's charges / its Rate/Grm.
    ...(!legacy && txnAdjustType === PURE_WT_CHARGES_AS_WT ? [
      { title: <Tooltip title="Other Charges (MC + Misc) ÷ this line's Rate/Grm, 3 dp half-up">Chg Wt</Tooltip>, width: 80, align: "right" as const,
        render: (_v: unknown, r: Row) => wt(calc.s.lineChargesWt[rows.indexOf(r)] ?? 0) },
    ] : []),
    // Historical purchases only: their line tax, read-only.
    ...(legacy ? [
      { title: "Tax", width: 150, render: (_v: unknown, r: Row) => <Select disabled style={{ width: 140 }} value={r.tax_id ?? undefined} options={(taxes ?? []).map((t) => ({ value: t.id, label: t.label }))} /> },
      { title: "Tax Val", width: 82, align: "right" as const, render: (_v: unknown, r: Row) => money(calcItem(r, lineTaxRate(r)).taxVal) },
      { title: "Total + Tax", width: 96, align: "right" as const, render: (_v: unknown, r: Row) => money(calcItem(r, lineTaxRate(r)).totalWithTax) },
    ] : []),
    { title: "Remark", width: 120, render: (_v: unknown, r: Row) => <Input placeholder="Remark" style={{ width: 110 }} value={r.remark} onChange={(e) => setCell(r.key, { remark: e.target.value })} /> },
    {
      title: "Actions", width: 84, fixed: "right" as const,
      render: (_v: unknown, r: Row) => (
        <Space>
          <Button size="small" type="primary" ghost icon={<PlusOutlined />} onClick={addRow} />
          <Tooltip title={r.tagged_qty ? "Pieces are tagged from this line — it cannot be removed" : undefined}>
            <Button size="small" danger icon={<DeleteOutlined />} disabled={r.tagged_qty > 0} onClick={() => removeRow(r.key)} />
          </Tooltip>
        </Space>
      ),
    },
  ];

  const L = ({ children }: { children: React.ReactNode }) => <label style={{ fontSize: 12, color: "#475569" }}>{children}</label>;
  const RO = ({ label, value }: { label: string; value: string }) => (
    <div><L>{label}</L><Input readOnly value={value} style={{ background: "#f1f5f9" }} /></div>
  );

  const title =
    mode === "new" ? "Add Purchase"
      : mode === "draft" ? "Edit Draft Purchase"
        : mode === "amend" ? `Amend Purchase ${existing?.receipt_no ?? ""}`
          : `Purchase ${existing?.receipt_no ?? ""}`;
  const postedLine = `Posted${existing?.posted_by_name ? ` by ${existing.posted_by_name}` : ""}${existing?.posted_at ? ` on ${dayjs(existing.posted_at).format("DD-MM-YYYY HH:mm")}` : ""}`;


  // Until an existing purchase loads, its status (draft / posted / cancelled) is
  // unknown — don't render draft controls (Save & Post) for what may be posted.
  if (isEdit && !existing) return <Spin style={{ display: "block", marginTop: 60 }} />;
  return (
    <div>
      <Space style={{ marginBottom: 8, justifyContent: "space-between", width: "100%" }} wrap>
        <Space align="center" wrap>
          <Typography.Title level={4} style={{ margin: 0 }}>{title}</Typography.Title>
          {existing && (isPosted
            ? <Tag color="green" icon={<LockOutlined />}>Posted · Locked</Tag>
            : isCancelled
              ? <Tag color="red" icon={<CloseCircleOutlined />}>Cancelled</Tag>
              : <Tag color="gold">Draft</Tag>)}
          {existing && existing.amendment_count > 0 && <Tag color="blue">Amended ×{existing.amendment_count}</Tag>}
        </Space>
        <Space>
          {isEdit && <Button icon={<HistoryOutlined />} onClick={() => setHistoryOpen(true)}>Change History</Button>}
          <Button onClick={() => navigate("/dealers-purchase")}>Purchase List</Button>
        </Space>
      </Space>

      {isCancelled && (
        <Alert type="error" showIcon icon={<CloseCircleOutlined />} style={{ marginBottom: 14 }}
          message={`Cancelled${existing?.cancelled_by_name ? ` by ${existing.cancelled_by_name}` : ""}${existing?.cancelled_at ? ` on ${dayjs(existing.cancelled_at).format("DD-MM-YYYY HH:mm")}` : ""} — read-only.`}
          description={<>Reason: {existing?.cancel_reason || "—"}. Pieces tagged from it were reversed out of live stock; their Tag Numbers remain searchable in Find the Asset.</>} />
      )}
      {existing?.import_blocked && <Alert type="warning" showIcon style={{ marginBottom: 14 }} message={existing.import_blocked} />}
      {mode === "view" && !isCancelled && (
        <Alert type="info" showIcon icon={<LockOutlined />} style={{ marginBottom: 14 }}
          message={`${postedLine} — this purchase is locked.`}
          description="Posted purchases can only be changed by an authorised user through an audited amendment." />
      )}
      {mode === "amend" && (
        <Alert type="warning" showIcon icon={<LockOutlined />} style={{ marginBottom: 14 }}
          message={`Controlled amendment · ${postedLine}`}
          description="Every change is recorded field-by-field with your reason. Purchase ID and Product Type cannot change. On lines with tagged pieces, Category, Subcategory and Transaction Type are locked (a Purity change is a correction: the purchase figures and dealer balance stay at the billed purity, the pieces in stock take the new one), Qty and Gross Wt cannot go below what is already tagged, and the line cannot be removed. Dealer, Invoice No and Section changes (and the Piece Rate of a Piece line) are carried to the tagged items." />
      )}
      {mode === "draft" && (
        <Alert type="info" showIcon style={{ marginBottom: 14 }}
          message="Draft — not posted yet. The Purchase ID is issued when you post; after posting the purchase is locked." />
      )}
      {historicalDraft && (
        <Alert type="warning" showIcon style={{ marginBottom: 14 }}
          message="This draft was saved before the current purchase rules."
          description="Its line tax, Bill Value By, Hallmark and Current Rate are no longer used. Review the figures and choose the purchase-level Tax Details; saving applies the current rules, then it can be posted." />
      )}
      {legacy && (
        <Alert type="info" showIcon style={{ marginBottom: 14 }}
          message="Historical purchase — recorded before the current purchase rules."
          description="It keeps its original calculation (Bill Value / Charges and line tax, shown read-only) and is not part of the dealer ledger." />
      )}

      <ConfigProvider componentDisabled={readOnly}>
        {/* Header */}
        <Card size="small" title="Purchase Header" style={{ marginBottom: 14 }}>
          <Row gutter={[14, 12]}>
            {(isPosted || isCancelled) && <Col xs={12} md={4}><RO label="Purchase ID" value={existing?.receipt_no ?? ""} /></Col>}
            {/* The number issued before the 2026-12-09 format (ERP-DEV-006), still searchable. */}
            {existing?.original_receipt_no && <Col xs={12} md={4}><RO label="Earlier Purchase ID" value={existing.original_receipt_no} /></Col>}
            <Col xs={12} md={5}><L>Dealer *</L><Select showSearch optionFilterProp="label" placeholder="Dealer name / short code" style={{ width: "100%" }} value={dealerId ?? undefined} allowClear onChange={(v) => setDealerId(v ?? null)} options={(dealers ?? []).map((dl) => ({ value: dl.id, label: `${dl.name} (${dl.short_code})` }))} /></Col>
            <Col xs={12} md={3}><L>Dealer Short Code *</L><Input readOnly value={dealerShort} placeholder="—" style={{ background: "#f1f5f9" }} /></Col>
            <Col xs={12} md={4}>
              <L>Product Type *</L>
              <Tooltip title={isPosted ? "Cannot change after posting" : undefined}>
                <Select showSearch optionFilterProp="label" placeholder="Select" style={{ width: "100%" }} disabled={isPosted || isCancelled} value={productTypeId ?? undefined} allowClear onChange={(v) => setProductTypeId(v ?? null)} options={opt(productTypes)} />
              </Tooltip>
            </Col>
            <Col xs={12} md={4}><L>Received Type *</L><Select style={{ width: "100%" }} value={receivedType} onChange={setReceivedType} options={RECEIVED_TYPES.map((x) => ({ value: x, label: x }))} /></Col>
            <Col xs={12} md={4}><L>Purchase Invoice No *</L><Input value={invoiceNo} onChange={(e) => setInvoiceNo(e.target.value)} placeholder="Invoice No" /></Col>
            <Col xs={12} md={4}>
              <L>Supplier Invoice Date</L>
              <Tooltip title="The date printed on the supplier's invoice; the tax must apply on it">
                <DatePicker style={{ width: "100%" }} format="DD-MM-YYYY" value={supplierDate} onChange={setSupplierDate} disabledDate={(d) => d.isAfter(dayjs(), "day")} />
              </Tooltip>
            </Col>
            <Col xs={12} md={4}><L>Txn Type</L><br /><Switch checked={txnType === "Metal"} onChange={(c) => { const t = c ? "Metal" : "Value"; setTxnType(t); setTxnAdjustType((cur) => (isAdjustTypeAllowed(t, cur, heldAdjustType) ? cur : ADJUST_BY_TXN[t][0])); }} checkedChildren="Metal" unCheckedChildren="Value" /></Col>
            <Col xs={12} md={5}><L>Txn Adjust Type</L><Select style={{ width: "100%" }} value={txnAdjustType} onChange={setTxnAdjustType} options={adjustTypeOptions(txnType, heldAdjustType)} /></Col>
            <Col xs={12} md={4}><L>Business Model *</L><Select style={{ width: "100%" }} value={businessModel} onChange={changeBusinessModel} options={["Cash and Carry", "Credit"].map((x) => ({ value: x, label: x }))} /></Col>
            <Col xs={12} md={3}>
              <L>Cr.Days *</L>
              <Tooltip title={credit.disabled ? "Cash and Carry has no credit period" : undefined}>
                <InputNumber min={0} precision={0} style={{ width: "100%" }} disabled={credit.disabled} value={credit.crDays} onChange={(v) => changeCrDays(n(v))} />
              </Tooltip>
            </Col>
            <Col xs={12} md={4}>
              <L>Credit Date *</L>
              <Tooltip title={credit.disabled ? "Cash and Carry: the Credit Date is the Transaction Date" : undefined}>
                <DatePicker style={{ width: "100%" }} format="DD-MM-YYYY" disabled={credit.disabled} value={credit.creditDate ? dayjs(credit.creditDate) : null} onChange={(v) => v && changeCreditDate(v)} disabledDate={(d) => d.isBefore(txnDate, "day")} allowClear={false} />
              </Tooltip>
            </Col>
            <Col xs={12} md={4}>
              <L>Transaction Date *</L>
              <Tooltip title={isPosted ? "Must stay in the Purchase ID's financial year" : undefined}>
                <DatePicker style={{ width: "100%" }} format="DD-MM-YYYY" value={txnDate} onChange={(v) => v && changeTxnDate(v)} allowClear={false} />
              </Tooltip>
            </Col>
          </Row>
        </Card>

        {/* Received Metal Details */}
        <Card size="small" title="Received Metal Details" style={{ marginBottom: 14 }}>
          <Typography.Paragraph type="secondary" style={{ fontSize: 12, marginBottom: 8 }}>
            <b>Transaction Type</b> sets how each row is priced. <b>Piece</b>: Piece Rate × Pcs.{" "}
            <b>gm</b>: weight, purity, wastage, making charge and rate per gram. The other method's
            fields are greyed out. Values already typed there stay visible while you edit and come back
            if you switch again, but they are not counted and are not saved with the row.
            {hasLegacy && " Rows marked Legacy were saved before Transaction Type and keep their original calculation until you choose Piece or gm."}
          </Typography.Paragraph>
          <Table<Row> rowKey="key" dataSource={rows} columns={cols} size="small" pagination={false} scroll={{ x: "max-content" }} />
          <Divider style={{ margin: "12px 0" }} />
          <div style={{ display: "flex", gap: 20, flexWrap: "wrap", padding: "8px 4px", background: "#fff7ed", borderRadius: 8 }}>
            <Typography.Text strong>Summary:</Typography.Text>
            <span>Pieces: <b>{calc.pcs}</b></span>
            {(isPosted || isCancelled) && <span>Tagged: <b style={{ color: "#0E7A56" }}>{existing?.tagged_qty ?? 0}</b></span>}
            <span>G.Wt: <b>{wt(calc.g)}</b></span>
            <span>N.Wt: <b>{wt(calc.net)}</b></span>
            <span>Pure Wt: <b>{wt(calc.pure)}</b></span>
            {legacy && (<>
              <span>MC Amt: <b>{money(calc.mcAmt)}</b></span>
              <span>Piece Rate: <b>{money(calc.pr)}</b></span>
              <span>Stone Cost: <b>{money(calc.stone)}</b></span>
              <span>Misc Cost: <b>{money(calc.misc)}</b></span>
            </>)}
          </div>
          {!legacy && (
            <div style={{ display: "flex", gap: 20, flexWrap: "wrap", padding: "8px 4px", marginTop: 8, background: "#f0f9ff", borderRadius: 8 }}>
              <Typography.Text strong>Settlement:</Typography.Text>
              <Tooltip title="Stored Pure Wt x each gm line's own Rate/Grm"><span>Metal Value: <b>{money(calc.s.metalValue)}</b></span></Tooltip>
              <Tooltip title="Making charges (MC Amt)"><span>MC Value: <b>{money(calc.mcAmt)}</b></span></Tooltip>
              <Tooltip title="Piece Rate x Pieces: the value of piece-priced goods (not a charge)"><span>Piece Value: <b>{money(calc.s.pieceValue)}</b></span></Tooltip>
              <span>Misc Cost: <b>{money(calc.misc)}</b></span>
              {calc.stone !== 0 && <Tooltip title="Historical field: not used for new purchases"><span>Stone Cost (historical): <b>{money(calc.stone)}</b></span></Tooltip>}
              <Tooltip title="MC Value + Misc Cost (+ historical Stone Cost)"><span>Other Charges: <b>{money(calc.s.otherCharges)}</b></span></Tooltip>
              <Tooltip title="Metal Value + Piece Value + Other Charges"><span>Gross Value: <b>{money(calc.s.grossValue)}</b></span></Tooltip>
              {txnAdjustType === PURE_WT_CHARGES_AS_WT && <span>Charges as Wt: <b>{wt(calc.s.chargesWt)}</b></span>}
              <span>Settlement Pure Wt: <b>{wt(calc.s.settlePure)}</b></span>
              <span>Total Cost (Value): <b>{money(calc.s.totalCost)}</b></span>
              <span>Tax Base: <b>{money(calc.s.taxBase)}</b></span>
              <span>Tax: <b>{money(calc.s.taxAmount)}</b></span>
              <span>TCS: <b>{money(calc.s.tcs)}</b></span>
              <span>Round Off: <b>{money(calc.s.roundOff)}</b></span>
              {!twoSales && <span>Monetary Settlement: <b>{money(calc.s.monetary)}</b></span>}
              <span>TDS: <b>{money(calc.s.tds)}</b></span>
              <span>Net Payable: <b>{money(netPayable)}</b></span>
            </div>
          )}
          {!readOnly && postProblems.length > 0 && (
            <Alert type="warning" showIcon style={{ marginTop: 8 }} message="This purchase cannot be posted yet"
              description={<ul style={{ margin: 0, paddingLeft: 18 }}>{postProblems.map((p) => <li key={p}>{p}</li>)}</ul>} />
          )}
        </Card>

        {/* Bill Value / Charges: historical purchases only (read-only; not used by the settlement rules) */}
        {legacy && (
        <Card size="small" title="Bill Value / Charges (historical)" style={{ marginBottom: 14 }}>
          <ConfigProvider componentDisabled>
          <div style={{ marginBottom: 12 }}>
            <L>Bill Value By</L><br />
            <Radio.Group value={billValueBy} onChange={(e) => setBillValueBy(e.target.value)}>
              {BILL_VALUE_BY.map((x) => <Radio key={x} value={x}>{x}</Radio>)}
            </Radio.Group>
          </div>
          <Row gutter={[14, 12]}>
            <Col xs={12} md={4}><L>Hallmark Charge</L><InputNumber min={0} style={{ width: "100%" }} value={hallmarkCharge} onChange={(v) => setHallmarkCharge(n(v))} /></Col>
            <Col xs={12} md={4}><L>H/M Tax (%)</L><InputNumber min={0} max={100} style={{ width: "100%" }} value={hmTaxPct} onChange={(v) => setHmTaxPct(n(v))} /></Col>
            <Col xs={12} md={4}><RO label="H/M Tax Value" value={money(calc.hmTaxValue)} /></Col>
            <Col xs={12} md={4}><RO label="H/M Tax With Charge" value={money(calc.hmTaxWithCharge)} /></Col>
            <Col xs={12} md={4}><L>Current Rate</L><InputNumber min={0} style={{ width: "100%" }} value={currentRate} onChange={(v) => setCurrentRate(n(v))} /></Col>
            <Col xs={12} md={4}><RO label="Bill Value" value={money(calc.bill)} /></Col>
          </Row>
          </ConfigProvider>
        </Card>
        )}

        {/* Tax / Payment */}
        <Card size="small" title="Tax / Payment" style={{ marginBottom: 14 }}>
          {existing && <PurchaseGst p={existing} choose={choiceNeeded && !legacy} />}
          {choiceNeeded && legacy && (
            <Checkbox checked={taxConfirmed} onChange={(e) => setTaxConfirmed(e.target.checked)} style={{ marginBottom: 8 }}>
              The tax shown here is as on the supplier's invoice (its rate was not kept when the purchase was saved)
            </Checkbox>
          )}
          {mode === "amend" && existing?.tax_source && (
            <Checkbox checked={refreshSupplier} onChange={(e) => setRefreshSupplier(e.target.checked)} style={{ marginBottom: 8 }}>
              Take the dealer's present GSTIN, State and registration type into this purchase
            </Checkbox>
          )}
          {!legacy && (register?.reverse_charge || reverseCharge) && (
            <Checkbox checked={reverseCharge} disabled={readOnly} style={{ marginBottom: 8 }} onChange={(e) => {
              setReverseCharge(e.target.checked);
              if (e.target.checked) { setTaxBasis(""); setTaxType(""); setTaxDetailId(null); setTaxSgstId(null); }
            }}>Reverse charge: the dealer charges no GST and the shop pays it. Posting makes a Self-Invoice.</Checkbox>
          )}
          <Row gutter={[14, 12]}>
            {legacy ? (<>
              <Col xs={12} md={5}><L>Tax Details</L><Select disabled style={{ width: "100%" }} value={taxDetailId ?? undefined} options={(taxes ?? []).map((t) => ({ value: t.id, label: t.label }))} /></Col>
              <Col xs={12} md={4}><RO label="Tax" value={money(calc.headerTax)} /></Col>
              <Col xs={12} md={4}><RO label="Total With Tax" value={money(calc.totalWithTax)} /></Col>
            </>) : (<>
              <Col xs={12} md={5}>
                <L>Tax Basis</L>
                <Select allowClear placeholder="No tax" disabled={readOnly || reverseCharge} style={{ width: "100%" }} value={taxBasis || undefined}
                  onChange={(v) => setTaxBasis(v ?? "")}
                  options={TAX_BASES.filter((b) => b === "Whole Purchase" || b === taxBasis || !basisIsWhole(twoSupply, txnAdjustType)).map((b) => ({ value: b, label: b === "Whole Purchase" ? "Tax on Whole Purchase" : "Tax Only on Other Charges" }))} />
              </Col>
              <Col xs={12} md={4}>
                <L>Tax Type</L>
                <Select allowClear placeholder="Select" disabled={readOnly || reverseCharge} style={{ width: "100%" }} value={taxType || undefined}
                  onChange={(v) => { setTaxType(v ?? ""); setTaxDetailId(null); setTaxSgstId(null); }}
                  options={TAX_TYPES.map((t) => ({ value: t, label: t }))} />
              </Col>
              <Col xs={12} md={5}>
                <L>Tax Details{taxType === "CGST + SGST" ? " (CGST)" : ""}</L>
                <Select showSearch optionFilterProp="label" allowClear placeholder={taxType ? "Select tax" : "Choose Tax Type first"} disabled={!taxType}
                  style={{ width: "100%" }} value={taxDetailId ?? undefined}
                  onChange={(v) => {
                    setTaxDetailId(v ?? null);
                    if (taxType === "CGST + SGST") {
                      // Keep the SGST row if it matches the new CGST rate, else pre-select the match.
                      const cgst = taxRow(v ?? null);
                      const keep = cgst && sgstTaxRow
                        && purchaseTaxOptions(taxes ?? [], "SGST", cgst, taxDay).some((t) => t.id === sgstTaxRow.id);
                      setTaxSgstId(keep ? sgstTaxRow.id : matchingSgst(taxes ?? [], cgst, taxDay)?.id ?? null);
                    }
                  }}
                  options={withHeld(purchaseTaxOptions(taxes ?? [], TAX_COMPONENTS[taxType]?.[0], null, taxDay), mainTaxRow, kept ? "saved on this purchase" : "not available")} />
              </Col>
              {taxType === "CGST + SGST" && (
                <Col xs={12} md={5}>
                  <L>Tax Details (SGST)</L>
                  <Select showSearch optionFilterProp="label" allowClear placeholder="Select tax" style={{ width: "100%" }}
                    value={taxSgstId ?? undefined} onChange={(v) => setTaxSgstId(v ?? null)}
                    options={withHeld(purchaseTaxOptions(taxes ?? [], "SGST", mainTaxRow, taxDay), sgstTaxRow, kept ? "saved on this purchase" : "does not match")} />
                </Col>
              )}
              <Col xs={12} md={4}><RO label={`Tax${calc.s.taxLines.length > 1 ? ` (${calc.s.taxLines.map(money).join(" + ")})` : ""}`} value={money(calc.s.taxAmount)} /></Col>
              <Col xs={12} md={4}><RO label="Tax Base" value={money(calc.s.taxBase)} /></Col>
              {!twoSales && <Col xs={12} md={4}><RO label="Monetary Settlement" value={money(calc.s.monetary)} /></Col>}
            </>)}
            <Col xs={12} md={3}>
              <L>Round Off</L>
              <Tooltip title={roundOffOn ? undefined : "Round Off applies only when the purchase settles money (Total Cost, Tax or TCS)"}>
                {/* Deducted from the settlement (ERP-DEV-005): 0 or more; only a negative value an older
                    purchase already holds is kept. Disabled like every other field when read-only. */}
                <InputNumber style={{ width: "100%" }} step={0.01} precision={2} min={legacy ? undefined : Math.min(0, heldRoundOff)}
                  disabled={readOnly || !roundOffOn} value={roundOffOn ? roundOff : 0} onChange={(v) => setRoundOff(n(v))} />
              </Tooltip>
            </Col>
            <Col xs={12} md={4}><L>TCS Collected</L><InputNumber min={0} style={{ width: "100%" }} value={tcs} onChange={(v) => setTcs(n(v))} /></Col>
            {!cashAndCarry && (
              <Col xs={12} md={4}>
                <L>Payment Mode</L>
                {/* Credit has no Payment Mode (ERP-DEV-007/008): shown disabled, saved blank. A mode an
                    older purchase recorded is still shown read-only; amending it saves it blank. */}
                <Tooltip title={CREDIT_PAYMENT_MODE_NOTE}>
                  <Select disabled placeholder="Not applicable for Credit" style={{ width: "100%" }} options={[]}
                    value={readOnly && existing?.payment_mode ? existing.payment_mode : undefined} />
                </Tooltip>
              </Col>
            )}
            <Col xs={24} md={12}><L>Remark</L><Input.TextArea rows={2} value={remark} onChange={(e) => setRemark(e.target.value)} /></Col>
          </Row>
          {twoSales && (
            <SilverGiven rows={silver} onChange={setSilver} on={txnDate.format("YYYY-MM-DD")} code={silverHsn} onCode={setSilverHsn} readOnly={readOnly} draft={mode === "new" || mode === "draft"} figures={silverFigures}
              preview={askSilver ? silverAsk.data : undefined} error={silverError} saved={readOnly || savedSilver?.status === "active" ? savedSilver : null}
              invoice={invoice} metalInvoice={silverTotal} net={netPayable} dealerOwes={settled.dealerOwes} />
          )}
          {cashAndCarry && (<>
            <Divider orientation="left" orientationMargin={0} style={{ margin: "14px 0 8px", fontSize: 13 }}>
              Payments{netPayable > 0 ? " *" : ""}
            </Divider>
            {existing?.recorded_payment_mode && (
              <Alert type="info" showIcon style={{ marginBottom: 8 }}
                message={`Recorded before split payments with a single Payment Mode: ${existing.recorded_payment_mode}.`}
                description={readOnly ? undefined : (PAYMENT_MODES as readonly string[]).includes(existing.recorded_payment_mode)
                  ? "It is pre-filled below for the full Net Payable: check it before saving."
                  : "Enter how this purchase was paid before saving."} />
            )}
            {payments.length > 0 && (
              <Table<PayRow> size="small" pagination={false} rowKey="key" dataSource={payments} style={{ maxWidth: 760 }}
                columns={[
                  { title: "#", width: 40, render: (_v, _r, i) => i + 1 },
                  {
                    title: "Payment Mode *", width: 190, render: (_v, p, i) => (
                      <Select placeholder="Select" style={{ width: "100%" }} value={p.mode ?? undefined}
                        status={(showRequired || m(p.amount) !== 0) && !p.mode ? "error" : undefined}
                        onChange={(v) => choosePayMode(p.key, v ?? null)}
                        options={availableModes(payments, i).map((x) => ({ value: x, label: x }))} />
                    ),
                  },
                  {
                    title: "Amount *", width: 170, render: (_v, p) => (
                      <InputNumber min={0} precision={2} step={0.01} style={{ width: "100%" }} value={p.amount}
                        status={showRequired && p.mode && m(p.amount) <= 0 ? "error" : undefined}
                        onChange={(v) => setPay(p.key, { amount: v == null ? null : n(v) })} />
                    ),
                  },
                  {
                    title: "Reference", render: (_v, p) => (
                      <Input maxLength={PAYMENT_REFERENCE_MAX} placeholder="UTR / UPI ref / cheque no (optional)"
                        value={p.reference} onChange={(e) => setPay(p.key, { reference: e.target.value })} />
                    ),
                  },
                  {
                    title: "", width: 48, render: (_v, p) => (readOnly ? null :
                      <Tooltip title="Remove Payment">
                        <Button size="small" danger icon={<DeleteOutlined />} onClick={() => removePayment(p.key)} />
                      </Tooltip>
                    ),
                  },
                ]} />
            )}
            {!readOnly && (
              <Button size="small" icon={<PlusOutlined />} style={{ marginTop: 8 }} onClick={addPayment}
                disabled={payments.length >= PAYMENT_MODES.length}>Add Payment</Button>
            )}
            <div style={{ display: "flex", gap: 24, flexWrap: "wrap", marginTop: 10 }}>
              <span>Net Payable: <b>{money(payBalance.net)}</b></span>
              <span>Total Paid: <b>{money(payBalance.paid)}</b></span>
              {payBalance.overpaid > 0
                ? <Typography.Text type="danger">Overpaid: <b>{money(payBalance.overpaid)}</b></Typography.Text>
                : <span>Remaining: <Typography.Text strong type={payBalance.remaining > 0 ? "warning" : "success"}>{money(payBalance.remaining)}</Typography.Text></span>}
              <span>Payment Mode: <b>{paymentSummary(payments) || "—"}</b></span>
            </div>
            {!readOnly && (showRequired || paymentEntryErrors.length > 0) && [...paymentEntryErrors, ...paymentErrors].map((p) => (
              <div key={p}><Typography.Text type="danger" style={{ fontSize: 12 }}>{p}.</Typography.Text></div>
            ))}
          </>)}
        </Card>

        <Row gutter={14}>
          <Col xs={24} md={12}>
            <Card size="small" title="TDS Details" style={{ marginBottom: 14 }}>
              <Row gutter={[14, 12]}>
                <Col xs={12} md={8}><L>TDS Applicable Amt *</L><InputNumber min={0} style={{ width: "100%" }} value={tdsApplicable} onChange={(v) => setTdsApplicable(n(v))} /></Col>
                <Col xs={12} md={8}><L>Slab in %</L><InputNumber min={0} max={100} step={0.1} style={{ width: "100%" }} value={tdsSlab} onChange={(v) => setTdsSlab(n(v))} /></Col>
                <Col xs={12} md={8}><RO label="TDS Amount" value={money(calc.tdsAmt)} /></Col>
              </Row>
              <div style={{ marginTop: 10 }}><b>TDS: Rs {money(calc.tdsAmt)}</b> &nbsp;·&nbsp; <b>Net Payable: Rs {money(netPayable)}</b></div>
            </Card>
          </Col>
          <Col xs={24} md={12}>
            <Card size="small" title="Dealer CR/DR Details" style={{ marginBottom: 14 }}>
              <Typography.Paragraph type="secondary" style={{ fontSize: 12, marginBottom: 8 }}>
                Cr = the shop owes the dealer · Dr = the dealer owes the shop.
                {legacy ? " Recorded before the dealer ledger: this purchase is not part of the balance (its position is in the imported opening balance)."
                  : businessModel === "Credit" ? " A Credit purchase adds what it settles to the dealer's balance when posted."
                  : settled.dealerOwes > 0 && twoSales ? " The silver given is worth more than the dealer's invoice: the dealer owes the rest."
                  : " Cash and Carry is settled at once: it leaves no outstanding balance."}
              </Typography.Paragraph>
              <Row gutter={[8, 6]}>
                <Col span={12}>Opening Value: <b>{crDr(n(opening?.opening_value), 2)}</b></Col>
                <Col span={12}>Opening Metal: <b>{crDr(n(opening?.opening_metal), 3)}</b></Col>
                <Col span={12}>Previous Value: <b>{crDr(prevValue, 2)}</b></Col>
                <Col span={12}>Previous Metal: <b>{crDr(prevMetal, 3)}</b></Col>
                <Col span={12}>Curr. Txn Value: <b>{money(currValue)}</b></Col>
                <Col span={12}>Curr. Txn Metal: <b>{wt(currMetal)}</b></Col>
                <Col span={12}>Added to Balance: <b>{money(addedValue)}</b></Col>
                <Col span={12}>Added Metal: <b>{wt(addedMetal)}</b></Col>
                <Col span={12}>Bal Value: <b>{crDr(prevValue + addedValue, 2)}</b></Col>
                <Col span={12}>Bal Metal: <b>{crDr(prevMetal + addedMetal, 3)}</b></Col>
              </Row>
            </Card>
          </Col>
        </Row>
      </ConfigProvider>

      {mode === "amend" && (
        <Card size="small" title="Reason for amendment *" style={{ marginBottom: 14, borderLeft: "3px solid #C6A15B" }}>
          <Input.TextArea rows={2} maxLength={500} showCount value={reason} onChange={(e) => setReason(e.target.value)}
            placeholder="e.g. Dealer re-issued the invoice with a corrected rate" />
        </Card>
      )}

      <Space wrap>
        {(mode === "new" || mode === "draft") && (
          <>
            <Button icon={<SaveOutlined />} loading={create.isPending || update.isPending} onClick={() => saveDraft(false)}>Save Draft</Button>
            {can("purchase:post") && (
              <Tooltip title="Issues the Purchase ID and locks the purchase">
                <Button type="primary" icon={<SendOutlined />} loading={post.isPending} onClick={() => saveDraft(true)}>Save & Post</Button>
              </Tooltip>
            )}
          </>
        )}
        {mode === "amend" && (
          <Button type="primary" icon={<SaveOutlined />} loading={amend.isPending} onClick={saveAmendment}>Save Amendment</Button>
        )}
        {isPosted && existing && !viewOnly && can("purchase:cancel") && !existing.import_blocked && (
          <Button danger icon={<CloseCircleOutlined />} loading={cancel.isPending}
            onClick={() => confirmCancelPurchase({ modal, message }, cancel, existing)}>
            Cancel Purchase
          </Button>
        )}
        <BackButton fallback="/dealers-purchase" icon={null}>{mode === "view" ? "Back" : "Cancel"}</BackButton>
      </Space>

      {existing && existing.status !== "draft" && (existing.reverse_charge || savedSilver) && <PurchaseDocuments id={existing.id} />}
      {existing && existing.status !== "draft" && <div style={{ marginTop: 12 }}><CreditCard source="purchase" id={existing.id} />{isPosted && <PurchaseDealerNotes purchaseId={existing.id} />}</div>}
      <PurchaseHistoryDrawer purchaseId={pid} receiptNo={existing?.receipt_no} open={historyOpen} onClose={() => setHistoryOpen(false)} />
    </div>
  );
}
