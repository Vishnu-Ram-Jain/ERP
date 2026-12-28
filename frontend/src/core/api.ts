import axios, {
  AxiosError,
  type InternalAxiosRequestConfig,
} from "axios";
import { branchHeaders, branchRefused, forgetBranch } from "./branch";

export const BASE_URL = import.meta.env.VITE_API_BASE_URL ?? "/api";

const ACCESS_KEY = "silvix_access";
const REFRESH_KEY = "silvix_refresh";

let accessToken: string | null = localStorage.getItem(ACCESS_KEY);
let refreshToken: string | null = localStorage.getItem(REFRESH_KEY);

export function setTokens(access: string, refresh?: string) {
  accessToken = access;
  localStorage.setItem(ACCESS_KEY, access);
  if (refresh !== undefined) {
    refreshToken = refresh;
    localStorage.setItem(REFRESH_KEY, refresh);
  }
}

export function clearTokens() {
  accessToken = null;
  refreshToken = null;
  localStorage.removeItem(ACCESS_KEY);
  localStorage.removeItem(REFRESH_KEY);
}

export function hasToken() {
  return Boolean(accessToken);
}

export const api = axios.create({ baseURL: BASE_URL });

api.interceptors.request.use((config: InternalAxiosRequestConfig) => {
  if (accessToken) {
    config.headers.Authorization = `Bearer ${accessToken}`;
  }
  Object.entries(branchHeaders()).forEach(([name, value]) => config.headers.set(name, value));
  return config;
});

// Single-flight refresh: if the access token expires, try once to refresh.
let refreshing: Promise<string> | null = null;

api.interceptors.response.use(
  (res) => res,
  async (error: AxiosError) => {
    const original = error.config as
      | (InternalAxiosRequestConfig & { _retry?: boolean })
      | undefined;

    const isAuthEndpoint = original?.url?.includes("/auth/");
    if (
      error.response?.status === 401 &&
      original &&
      !original._retry &&
      refreshToken &&
      !isAuthEndpoint
    ) {
      original._retry = true;
      try {
        if (!refreshing) {
          refreshing = axios
            .post(`${BASE_URL}/auth/refresh`, { refresh_token: refreshToken })
            .then((r) => {
              const token = r.data.access_token as string;
              setTokens(token);
              return token;
            })
            .finally(() => {
              refreshing = null;
            });
        }
        const newToken = await refreshing;
        original.headers.Authorization = `Bearer ${newToken}`;
        return api(original);
      } catch {
        clearTokens();
        if (window.location.pathname !== "/login") {
          window.location.href = "/login";
        }
      }
    }
    if (branchRefused(error.response?.status, (error.response?.data as { details?: unknown } | undefined)?.details)) {
      forgetBranch();                      // start again in the person's own branch
      window.location.reload();
    }
    return Promise.reject(error);
  },
);

/** Extract a human-friendly message from an API error. */
export function errorMessage(err: unknown, fallback = "Something went wrong"): string {
  if (axios.isAxiosError(err)) {
    const data = err.response?.data as
      | { message?: string; detail?: string }
      | undefined;
    return data?.message ?? data?.detail ?? err.message ?? fallback;
  }
  return fallback;
}
