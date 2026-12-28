import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/core/api";
import type { LoginAnswer } from "@/core/auth";

export interface LoginRow { id: number; device: string; address: string; since: string; last_used: string; until: string; this_one: boolean }
export interface MyLogin {
  second_step: boolean; compulsory: boolean; since: string | null; recovery_left: number; shortest_password: number; logins: LoginRow[];
}
export interface Proof { password: string; code?: string }
export interface Setup { secret: string; address: string; setup: string }
export interface PersonLogin {
  user_id: number; username: string; full_name: string; second_step: boolean; compulsory: boolean; open_logins: number;
  last_used: string | null; wrong_today: number; waiting: boolean; alert: boolean;
}
export interface LoginOverview { people: PersonLogin[]; unknown: { address: string; tries: number; last: string }[]; alerts: string[] }

const MINE = "my-login", ALL = "logins";

export const useMyLogin = () => useQuery({ queryKey: [MINE], queryFn: async () => (await api.get<MyLogin>("/auth/my")).data, staleTime: 0 });

export const useLoginOverview = (enabled = true) =>
  useQuery({ queryKey: [ALL], enabled, queryFn: async () => (await api.get<LoginOverview>("/rbac/logins")).data, staleTime: 60_000 });

export const usePersonLogins = (userId: number) =>
  useQuery({ queryKey: [ALL, userId], queryFn: async () => (await api.get<LoginRow[]>(`/rbac/users/${userId}/logins`)).data, staleTime: 0 });

/** A change of a login; the lists are read again after it. */
export function useLoginChange<T, R = void>(send: (body: T) => Promise<{ data: R }>) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (body: T) => (await send(body)).data,
    onSettled: () => { void qc.invalidateQueries({ queryKey: [MINE] }); void qc.invalidateQueries({ queryKey: [ALL] }); },
  });
}

export const sendPassword = (b: Proof & { new_password: string }) => api.post<LoginAnswer>("/auth/my/password", b);
export const startSetup = (b: Proof) => api.post<Setup>("/auth/my/second-step/start", b);
export const confirmSetup = (b: { setup: string; code: string }) => api.post<{ codes: string[] }>("/auth/my/second-step/confirm", b);
export const newCodes = (b: { code: string }) => api.post<{ codes: string[] }>("/auth/my/second-step/codes", b);
export const turnOff = (b: Proof) => api.post<void>("/auth/my/second-step/off", b);
export const endMine = (loginId: number | null) => api.post<void>("/auth/my/logins/end", null, { params: loginId ? { login_id: loginId } : {} });
export const endTheirs = (b: { user: number; login: number | null }) =>
  api.post<void>(`/rbac/users/${b.user}/end-logins`, null, { params: b.login ? { login_id: b.login } : {} });
export const endWait = (user: number) => api.post<void>(`/rbac/users/${user}/end-wait`);
export const resetSecondStep = (b: Proof & { user: number }) => api.post<void>(`/rbac/users/${b.user}/reset-second-step`, { password: b.password, code: b.code });
