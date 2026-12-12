import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/core/api";

export interface Permission {
  id: number;
  code: string;
  module: string;
  description: string;
}

export interface Role {
  id: number;
  name: string;
  is_superuser: boolean;
}

export interface UserOut {
  id: number;
  username: string;
  full_name: string;
  is_active: boolean;
  role: Role;
  employee_id: number | null;
  permissions: string[];
}

export function usePermissions(enabled = true) {
  return useQuery({
    queryKey: ["permissions"],
    queryFn: async () => (await api.get<Permission[]>("/rbac/permissions")).data,
    staleTime: 5 * 60_000,
    enabled,
  });
}

export function useRoles(enabled = true) {
  return useQuery({
    queryKey: ["roles"],
    queryFn: async () => (await api.get<Role[]>("/rbac/roles")).data,
    staleTime: 5 * 60_000,
    enabled,
  });
}

export function useUsers(enabled = true) {
  return useQuery({
    queryKey: ["users"],
    queryFn: async () => (await api.get<UserOut[]>("/rbac/users")).data,
    enabled,
  });
}

export interface CreateUserPayload {
  username: string;
  password: string;
  full_name: string;
  role_id: number;
  employee_id?: number | null;
  permission_codes: string[];
}

export function useCreateUser() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (payload: CreateUserPayload) =>
      (await api.post<UserOut>("/rbac/users", payload)).data,
    onSuccess: () => qc.invalidateQueries({ queryKey: ["users"] }),
  });
}

export interface UpdateUserPayload {
  full_name?: string;
  is_active?: boolean;
  role_id?: number;
  permission_codes?: string[];
  password?: string;
}

export function useUpdateUser() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async ({
      id,
      payload,
    }: {
      id: number;
      payload: UpdateUserPayload;
    }) => (await api.put<UserOut>(`/rbac/users/${id}`, payload)).data,
    onSuccess: () => qc.invalidateQueries({ queryKey: ["users"] }),
  });
}
