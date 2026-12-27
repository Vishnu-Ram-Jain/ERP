import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/core/api";
import type { SavedBill } from "@/features/gst/creditApi";

export interface Ref { id: number; name: string }
export interface Category { id: number; name: string; description: string; is_active: boolean }
export interface Subcategory { id: number; category: Ref; name: string; description: string; is_active: boolean }
export interface Payment { mode: string; amount: string; reference: string }

export interface Expense {
  id: number;
  expense_no: string;
  expense_date: string;
  category: Ref;
  subcategory: Ref | null;
  amount: string;
  paid_to: string;
  description: string;
  bill_no: string;
  has_attachment: boolean;
  status: "active" | "cancelled";
  version: number;
  modes: string;
  created_by_name: string;
  created_at: string;
}

export interface HistoryEntry {
  action: string;
  at: string;
  by: string;
  reason: string;
  before: Record<string, unknown> | null;
  after: Record<string, unknown> | null;
}

export interface ExpenseDetail extends Expense {
  payments: Payment[];
  gst_bill: SavedBill | null;
  cancel_reason: string;
  cancelled_at: string | null;
  history: HistoryEntry[];
}

export interface ExpenseTotals { count: number; amount: string; by_mode: { mode: string; amount: string }[] }
export interface ExpenseList { items: Expense[]; total: number; page: number; page_size: number; totals: ExpenseTotals }

export interface ExpenseFilters {
  date_from?: string; date_to?: string; category_id?: number | ""; subcategory_id?: number | "";
  mode?: string; status?: string; search?: string;
  /** Header sort, done by the server before paging (unsorted: newest expense date first). */
  sort_by?: string; sort_dir?: "asc" | "desc";
}

export interface ExpenseBody {
  expense_date: string;
  category_id: number;
  subcategory_id: number | null;
  amount: string;
  paid_to: string;
  description: string;
  bill_no: string;
  payments: { mode: string; amount: string; reference: string }[];
  /** Left out on an edit: the saved GST bill stays as it is. Null: no GST bill. */
  gst_bill?: Record<string, unknown> | null;
}

export const clean = (o: Record<string, unknown>) =>
  Object.fromEntries(Object.entries(o).filter(([, v]) => v !== "" && v !== undefined && v !== null));

export async function fetchExpenses(f: ExpenseFilters, page: number, pageSize: number) {
  return (await api.get<ExpenseList>("/expenses", { params: clean({ ...f, page, page_size: pageSize }) })).data;
}

export function useExpenses(f: ExpenseFilters, page: number, pageSize: number) {
  return useQuery({
    queryKey: ["expenses", f, page, pageSize],
    queryFn: () => fetchExpenses(f, page, pageSize),
    placeholderData: keepPreviousData,
  });
}

export const fetchExpense = async (id: number) => (await api.get<ExpenseDetail>(`/expenses/${id}`)).data;

export function useExpense(id: number | null) {
  return useQuery({
    queryKey: ["expense", id],
    queryFn: () => fetchExpense(id!),
    enabled: !!id,
  });
}

export function useCategories(enabled = true) {
  return useQuery({
    queryKey: ["expense-categories"],
    queryFn: async () => (await api.get<Category[]>("/expense-categories")).data,
    enabled,
  });
}

export function useSubcategories(enabled = true) {
  return useQuery({
    queryKey: ["expense-subcategories"],
    queryFn: async () => (await api.get<Subcategory[]>("/expense-subcategories")).data,
    enabled,
  });
}

function useInvalidate() {
  const qc = useQueryClient();
  return () => {
    for (const key of ["expenses", "expense", "expense-categories", "expense-subcategories", "report", "gst"]) {
      qc.invalidateQueries({ queryKey: [key] });
    }
  };
}

export function useSaveCategory() {
  const done = useInvalidate();
  return useMutation({
    mutationFn: async ({ id, ...body }: { id?: number; name: string; description: string; is_active: boolean }) =>
      (id ? await api.put<Category>(`/expense-categories/${id}`, body) : await api.post<Category>("/expense-categories", body)).data,
    onSuccess: done,
  });
}

export function useSaveSubcategory() {
  const done = useInvalidate();
  return useMutation({
    mutationFn: async ({ id, ...body }: { id?: number; category_id: number; name: string; description: string; is_active: boolean }) =>
      (id ? await api.put<Subcategory>(`/expense-subcategories/${id}`, body)
        : await api.post<Subcategory>("/expense-subcategories", body)).data,
    onSuccess: done,
  });
}

export function useCreateExpense() {
  const done = useInvalidate();
  return useMutation({
    mutationFn: async ({ body, key }: { body: ExpenseBody; key: string }) =>
      (await api.post<ExpenseDetail>("/expenses", body, { headers: { "Idempotency-Key": key } })).data,
    onSuccess: done,
  });
}

export function useUpdateExpense() {
  const done = useInvalidate();
  return useMutation({
    mutationFn: async ({ id, body }: { id: number; body: ExpenseBody & { version: number; reason: string } }) =>
      (await api.put<ExpenseDetail>(`/expenses/${id}`, body)).data,
    onSuccess: done,
  });
}

export function useCancelExpense() {
  const done = useInvalidate();
  return useMutation({
    mutationFn: async ({ id, version, reason }: { id: number; version: number; reason: string }) =>
      (await api.post<ExpenseDetail>(`/expenses/${id}/cancel`, { version, reason })).data,
    onSuccess: done,
  });
}

export function useUploadReceipt() {
  const done = useInvalidate();
  return useMutation({
    mutationFn: async ({ id, file, reason }: { id: number; file: File; reason?: string }) => {
      const form = new FormData();
      form.append("file", file);
      form.append("reason", reason ?? "");
      return (await api.post<ExpenseDetail>(`/expenses/${id}/attachment`, form)).data;
    },
    onSuccess: done,
  });
}

export const receiptUrl = (id: number) => `/api/expenses/${id}/attachment`;
