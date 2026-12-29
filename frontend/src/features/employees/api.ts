import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/core/api";

export interface LookupRef {
  id: number;
  label: string;
}
export interface BranchRef {
  id: number;
  name: string;
}
export interface ReportsToRef {
  id: number;
  name: string;
  code: string;
}

export interface EmployeeListRow {
  id: number;
  code: string;
  name: string;
  contact_number: string;
  branch: BranchRef | null;
  address1: string;
  designation: LookupRef | null;
  doj: string | null;
  is_active: boolean;
}

export interface Paged<T> {
  items: T[];
  total: number;
  page: number;
  page_size: number;
}

export interface EmployeeDetail {
  id: number;
  code: string;
  name: string;
  father_husband_name: string;
  gender: string;
  dob: string | null;
  contact_number: string;
  alt_mobile: string;
  email: string;
  secondary_email: string;
  blood_group: LookupRef | null;
  emergency_contact: string;
  is_department_head: boolean;
  reports_to: ReportsToRef | null;
  branch: BranchRef | null;
  default_branch: BranchRef | null;
  branch_ids: number[];
  department: LookupRef | null;
  designation: LookupRef | null;
  work_shift: LookupRef | null;
  pf_uan_no: string;
  esi_ref_no: string;
  doj: string | null;
  address1: string;
  address2: string;
  pincode: string;
  country: string;
  state: string;
  district: string;
  latitude: string;
  longitude: string;
  digipin: string;
  is_travel_trackable: boolean;
  is_active: boolean;
  photo_path: string;
  bank: { bank: LookupRef | null; account_number: string; ifsc_code: string } | null;
  salary: string | null;
}

export interface EmployeeQuery {
  search?: string;
  sortBy?: string;
  sortDir?: "asc" | "desc";
  page: number;
  pageSize: number;
  active: boolean;
}

export function useEmployees(q: EmployeeQuery) {
  return useQuery({
    queryKey: ["employees", q],
    queryFn: async () => {
      const params: Record<string, unknown> = {
        page: q.page,
        page_size: q.pageSize,
        active: q.active,
      };
      if (q.search) params.search = q.search;
      if (q.sortBy) {
        params.sort_by = q.sortBy;
        params.sort_dir = q.sortDir ?? "asc";
      }
      return (await api.get<Paged<EmployeeListRow>>("/employees", { params })).data;
    },
  });
}

export function useEmployee(id: number | undefined) {
  return useQuery({
    queryKey: ["employee", id],
    queryFn: async () => (await api.get<EmployeeDetail>(`/employees/${id}`)).data,
    enabled: Boolean(id),
  });
}

/** The drop-down of employees; ``saved`` is who the record already names, also when they no longer work here. */
export function employeeChoices(list: ReportsToRef[] | undefined, saved?: { id: number | null | undefined; name: string }) {
  const rows = (list ?? []).map((e) => ({ value: e.id, label: e.name }));
  return saved?.id && !rows.some((r) => r.value === saved.id) ? [{ value: saved.id, label: saved.name }, ...rows] : rows;
}

/** Everybody (*Reports To*, the filter of a report), or with ``here`` who can be named on a new record of this branch. */
export function useEmployeeOptions(here = false) {
  return useQuery({
    queryKey: ["employee-options", here],
    queryFn: async () =>
      (await api.get<ReportsToRef[]>("/employees/options", { params: here ? { here } : undefined })).data,
    staleTime: 60_000,
  });
}

export function useCreateEmployee() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (payload: Record<string, unknown>) =>
      (await api.post<EmployeeDetail>("/employees", payload)).data,
    onSuccess: () => qc.invalidateQueries({ queryKey: ["employees"] }),
  });
}

export function useUpdateEmployee(id: number) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (payload: Record<string, unknown>) =>
      (await api.put<EmployeeDetail>(`/employees/${id}`, payload)).data,
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["employees"] });
      qc.invalidateQueries({ queryKey: ["employee", id] });
    },
  });
}

export function useSetActive() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async ({ id, is_active }: { id: number; is_active: boolean }) =>
      (await api.patch(`/employees/${id}/active`, { is_active })).data,
    onSuccess: () => qc.invalidateQueries({ queryKey: ["employees"] }),
  });
}

export function useDeleteEmployee() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (id: number) => (await api.delete(`/employees/${id}`)).data,
    onSuccess: () => qc.invalidateQueries({ queryKey: ["employees"] }),
  });
}

export function useUploadPhoto(id: number) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (file: File) => {
      const form = new FormData();
      form.append("file", file);
      return (
        await api.post<{ photo_path: string }>(`/employees/${id}/photo`, form)
      ).data;
    },
    onSuccess: () => qc.invalidateQueries({ queryKey: ["employee", id] }),
  });
}

export interface EmployeeDocument {
  id: number;
  title: string;
  file_path: string;
  created_at: string;
}

export function useDocuments(id: number | undefined) {
  return useQuery({
    queryKey: ["employee-docs", id],
    queryFn: async () =>
      (await api.get<EmployeeDocument[]>(`/employees/${id}/documents`)).data,
    enabled: Boolean(id),
  });
}

export function useUploadDocument(id: number) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async ({ file, title }: { file: File; title: string }) => {
      const form = new FormData();
      form.append("file", file);
      form.append("title", title);
      return (await api.post(`/employees/${id}/documents`, form)).data;
    },
    onSuccess: () => qc.invalidateQueries({ queryKey: ["employee-docs", id] }),
  });
}

export function useDeleteDocument(id: number) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (docId: number) =>
      (await api.delete(`/employees/${id}/documents/${docId}`)).data,
    onSuccess: () => qc.invalidateQueries({ queryKey: ["employee-docs", id] }),
  });
}
