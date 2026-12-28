import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/core/api";
import { filterParams } from "@/core/listFilters";
import type { ListQuery } from "@/core/listState";
import { suggestionLabel, uniqueSuggestions, type Suggestion } from "@/core/typeAhead";
import type { SavedBill } from "@/features/gst/creditApi";
import type { TagResult } from "@/features/inventory/api";
import { toOrderTagBody, type OrderStatus, type OrderType } from "./orderRules";

/** Product Orders. Shapes mirror backend/app/modules/orders/schemas.py. Money and weights are decimal strings. */
export interface ModeAmount { mode: string; amount: string }

export interface OrderRow {
  id: number; order_no: string; order_date: string; delivery_date: string; status: OrderStatus;
  order_type: OrderType; customer_id: number; customer_name: string; customer_mobile: string; employee_name: string;
  summary: string; qty: number; tagged: number; estimate_total: string;
  advance_received: string; advance_held: string; balance: string; days_left: number | null;
  sale_id: number | null; bill_no: string; bill_status: string; bill_total: string | null; created_at: string;
  /** The branch that booked it; its details and pieces are changed there. The name is empty while the shop has one branch. */
  branch_id: number; branch_name: string;
}

export interface OrderPiece {
  product_id: number; tag_number: string; name: string; status: "reserved" | "consumed" | "released";
  source: "order" | "purchase" | "stock"; source_ref: string; stock_status: string; gross_wt: string; net_wt: string;
  sale_price: string | null; reserved_at: string; reserved_by_name: string; ended_at: string | null; end_reason: string;
  purchase_value: string | null; branch_name: string;
}

export interface OrderItem {
  id: number; line_no: number; description: string; label: string; transaction_type: "gm" | "piece";
  category_id: number; category_name: string; subcategory_id: number; subcategory_name: string;
  purity_id: number | null; purity_label: string; size: string; qty: number; approx_wt: string | null;
  estimate: string; instructions: string; reserved_qty: number; pieces: OrderPiece[];
  /** False: taken off the order; listed only for the pieces once reserved for it. */
  is_active: boolean;
}

export interface Acquisition {
  id: number; order_item_id: number; acquired_on: string; paid_to: string; pieces: number; tags: string[];
  status: "active" | "cancelled"; cancel_reason: string; total_cost: string | null; payments: ModeAmount[];
  can_cancel: boolean; cancel_blocker: string; gst_bill: SavedBill | null;
}

export interface OrderDetail extends OrderRow {
  customer_address: string; employee_id: number | null; maker_dealer_id: number | null; maker_dealer_name: string;
  maker_name: string; progress_note: string; remark: string; has_photo: boolean;
  advance_refunded: string; advance_credited: string; advance_applied: string; advance_by_mode: ModeAmount[];
  items: OrderItem[];
  payments: { id: number; event_no: number; receipt_no: string; date: string; kind: string; mode: string; amount: string; reference: string;
    /** Savings Scheme (Batch C): a transfer from a disbursement (mode "Chit"); returnable while it is on the order. */
    disbursement_entry_id?: number | null; returnable?: boolean; branch_name: string }[];
  /** Repair: where the item is. Delivered: where. Empty while the shop has one branch. */
  item_at: string; delivered_at: string;
  /** Savings scheme transfers in the advance held (not money). */
  scheme_held?: string;
  acquisitions: Acquisition[];
  events: { event_no: number; kind: string; date: string; reason: string; details: Record<string, unknown> | null; actor_name: string; created_at: string; branch_name: string }[];
  bill: { id: number | null; bill_no: string; bill_date: string; status: string; net_payable: string; amount_due: string } | null;
  cancel_reason: string; cancelled_at: string | null; created_by_name: string; cost_visible: boolean;
}

export interface PagedOrders {
  items: OrderRow[]; total: number; page: number; page_size: number;
  summary: { count: number; estimate_total: string; advance_held: string };
}

export interface OrderDashboard {
  overdue: number; due_today: number; due_soon: number; ordered: number; in_progress: number; ready: number;
  advances_held: string; rows: OrderRow[]; total_open: number;
  /** The cards above count New orders; open Repair orders are counted here. */
  new_open?: number; repairs?: number; repairs_in_progress?: number;
}

export interface OrderReceipt {
  order_no: string; order_type?: OrderType; receipt_no: string; receipt_date: string; order_date: string; delivery_date: string; status: string;
  seller: { name: string; address: string; gstin: string };
  customer_name: string; customer_mobile: string; customer_address: string; employee_name: string; remark: string;
  items: { line_no: number; description: string; category: string; purity: string; size: string; qty: number;
    approx_wt: string | null; estimate: string; instructions: string }[];
  estimate_total: string; payments: ModeAmount[]; amount: string; advance_total: string; balance: string;
  /** "cancellation": the advance given back when the order was cancelled (refund or Customer Credit). */
  kind: "advance" | "cancellation"; settlement: string; cancel_reason: string;
}

export interface DeliveryLine {
  product_id: number; tag_number: string; item_name: string; order_item_id: number; item_label: string; qty: number;
  category_name: string; subcategory_name: string; hsn_code: string; transaction_type: string | null; purity_label: string;
  gross_wt: string; net_wt: string; sale_price: string | null; estimate: string; purchase_value: string | null;
  gst_cost: string | null;
}

export interface DeliveryContext {
  order_id: number; order_no: string; status: OrderStatus; order_type?: OrderType; summary?: string; blocked: string; customer_id: number; customer_name: string;
  customer_mobile: string; employee_id: number | null; delivery_date: string; estimate_total: string; advance_held: string;
  advance_by_mode: ModeAmount[]; lines: DeliveryLine[]; cost_visible: boolean;
}

export interface OrderFilters { status: string; due: string; date_from: string; date_to: string; order_type: string; from_others: string }
export const EMPTY_ORDER_FILTERS: OrderFilters = { status: "", due: "", date_from: "", date_to: "", order_type: "", from_others: "" };
export type OrderQuery = ListQuery & { search: string; filters: OrderFilters };

export async function fetchOrdersPage(q: OrderQuery): Promise<PagedOrders> {
  return (await api.get<PagedOrders>("/orders", {
    params: {
      page: q.page, page_size: q.pageSize, sort_by: q.sortBy, sort_dir: q.sortDir, search: q.search || undefined,
      ...filterParams({ ...q.filters }),
    },
  })).data;
}

export const useOrders = (q: OrderQuery) =>
  useQuery({ queryKey: ["orders", q], queryFn: () => fetchOrdersPage(q), placeholderData: keepPreviousData });

export const useCustomerOrders = (customerId: number) => useQuery({
  queryKey: ["orders", "customer", customerId],
  queryFn: async () => (await api.get<PagedOrders>("/orders", {
    params: { customer_id: customerId, page_size: 200, sort_by: "order_no", sort_dir: "desc" } })).data,
});

export const useOrderDashboard = () => useQuery({
  queryKey: ["orders", "dashboard"], queryFn: async () => (await api.get<OrderDashboard>("/orders/dashboard")).data,
});

export const useOrder = (id: number | undefined) => useQuery({
  queryKey: ["order", id], queryFn: async () => (await api.get<OrderDetail>(`/orders/${id}`)).data, enabled: Boolean(id),
});

/** By Order ID, for the Tagging screen. */
export const useOrderByNumber = (orderNo: string | null) => useQuery({
  queryKey: ["order", "by-number", orderNo?.toUpperCase()],
  queryFn: async () => (await api.get<OrderDetail>(`/orders/by-number/${encodeURIComponent(orderNo!)}`)).data,
  enabled: Boolean(orderNo), retry: false,
});

export const useOrderReceipt = (id: number | undefined, eventNo: string | null) => useQuery({
  queryKey: ["order-receipt", id, eventNo],
  queryFn: async () => (await api.get<OrderReceipt>(`/orders/${id}/receipt`, { params: eventNo ? { event_no: eventNo } : {} })).data,
  enabled: Boolean(id),
});

/** Prefill of the Add Sale screen; always read fresh (the advance and the pieces may have changed). */
export const useOrderDelivery = (id: number | null) => useQuery({
  queryKey: ["order-delivery", id],
  queryFn: async () => (await api.get<DeliveryContext>(`/orders/${id}/delivery`)).data,
  enabled: Boolean(id), staleTime: 0, gcTime: 0, refetchOnWindowFocus: false,
});

/** Orders that can be tagged now: Order ID, customer, delivery date, pieces left. */
export async function suggestOrders(q: string, signal: AbortSignal): Promise<Suggestion[]> {
  const { data } = await api.get<{ order_no: string; customer_name: string; delivery_date: string; pending_qty: number }[]>(
    "/orders/suggestions", { params: { q }, signal });
  return uniqueSuggestions(data.map((o) => ({
    value: o.order_no,
    label: suggestionLabel(o.order_no, o.customer_name, `due ${o.delivery_date.split("-").reverse().join("-")}`,
      `${o.pending_qty} piece${o.pending_qty === 1 ? "" : "s"} to tag`),
  })));
}

export function useInvalidateOrders() {
  const qc = useQueryClient();
  return () => {
    for (const key of ["orders", "order", "order-receipt", "order-delivery", "inventory", "asset", "receipt", "customers", "customer",
      "customer-balance", "customer-balance-history", "dashboard-summary", "product", "report"]) {
      qc.invalidateQueries({ queryKey: [key] });
    }
  };
}

/** Every write of an order: POST /orders{path} (or PUT) under an Idempotency-Key; answers the order. */
export function useOrderWrite() {
  const done = useInvalidateOrders();
  return useMutation({
    mutationFn: async ({ path, body, key, method = "post" }: { path: string; body: unknown; key: string; method?: "post" | "put" }) =>
      (await api.request<OrderDetail>({ url: `/orders${path}`, method, data: body, headers: { "Idempotency-Key": key } })).data,
    onSuccess: done,
  });
}

export async function uploadOrderPhoto(id: number, file: File): Promise<void> {
  const form = new FormData();
  form.append("file", file);
  await api.post(`/orders/${id}/photo`, form);
}

// ------------------------------------------------------------------ tagging by Order ID
export type OrderTagResult = TagResult & { order_id: number; order_no: string; order_item_id: number; order_status: OrderStatus; reserved_qty: number; qty: number };

/** Sends a stored order tagging (kept in the browser like a purchase one, see toOrderTagBody). */
export async function sendOrderTag(payload: Record<string, unknown>, key: string): Promise<TagResult> {
  const res = await api.post<OrderTagResult>("/orders/tag", toOrderTagBody(payload), { headers: { "Idempotency-Key": key } });
  return withOrder(res.data, res.headers["idempotent-replayed"] === "true");
}

/** One shape for both taggings: the order figures sit in ``order``. */
const withOrder = (r: OrderTagResult, replayed: boolean): TagResult => ({
  ...r, replayed,
  order: { order_id: r.order_id, order_no: r.order_no, order_item_id: r.order_item_id, order_status: r.order_status, reserved_qty: r.reserved_qty, qty: r.qty },
});

export async function fetchOrderTagStatus(key: string) {
  const { data } = await api.get<{ order_no: string; order_item_id: number; result: OrderTagResult }>(
    `/orders/tag-requests/${encodeURIComponent(key)}`);
  return { recorded: true as const, receiptNo: data.order_no, purchaseItemId: data.order_item_id,
    result: withOrder(data.result, true) as unknown as Record<string, unknown> };
}
