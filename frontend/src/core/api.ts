import axios, {
  AxiosError,
  type InternalAxiosRequestConfig,
} from "axios";
import { loginOver, unattended } from "./loginRules";
import { branchHeaders, branchRefused, forgetBranch } from "./branch";

export const BASE_URL = import.meta.env.VITE_API_BASE_URL ?? "/api";

// The short token lives only in this page's memory. The long one is in a cookie that no script can read (docs/LOGIN_SAFETY.md).
let accessToken: string | null = null;
let person: number | null = null;
const MARK = "silvix_logged_in";                       // no secret: says that asking for a new short token is worth it
["silvix_access", "silvix_refresh"].forEach((old) => localStorage.removeItem(old));

let lastTouch = Date.now();
["pointerdown", "keydown"].forEach((e) => window.addEventListener(e, () => { lastTouch = Date.now(); }, { capture: true, passive: true }));

export function setLogin(token: string, userId: number) {
  accessToken = token;
  person = userId;
  lastTouch = Date.now();
  localStorage.setItem(MARK, "1");
}

export function clearLogin() {
  accessToken = null;
  person = null;
  localStorage.removeItem(MARK);
}

export const mayBeLoggedIn = () => localStorage.getItem(MARK) !== null;

/** One tab after the other, so that each gets the token after the last one. */
function inTurn<T>(work: () => Promise<T>): Promise<T> {
  return navigator.locks ? navigator.locks.request("silvix_login", work) as Promise<T> : work();
}

let refreshing: Promise<string> | null = null;

/** A new short token for the login in the cookie. */
export function renewLogin(): Promise<string> {
  refreshing ??= inTurn(async () => {
    const { data } = await axios.post<{ access_token: string; user_id: number }>(`${BASE_URL}/auth/refresh`);
    if (person !== null && person !== data.user_id) window.location.reload();       // somebody else logged in on this computer
    accessToken = data.access_token;
    person = data.user_id;
    return data.access_token;
  }).finally(() => { refreshing = null; });
  return refreshing;
}

export const api = axios.create({ baseURL: BASE_URL });

api.interceptors.request.use((config: InternalAxiosRequestConfig) => {
  if (accessToken) {
    config.headers.Authorization = `Bearer ${accessToken}`;
  }
  Object.entries(branchHeaders()).forEach(([name, value]) => config.headers.set(name, value));
  return config;
});

api.interceptors.response.use(
  (res) => res,
  async (error: AxiosError) => {
    const original = error.config as
      | (InternalAxiosRequestConfig & { _retry?: boolean })
      | undefined;

    // A 401 there is an answer about the password or the code, not about the token.
    const isLoginAddress = ["/auth/login", "/auth/second-step", "/auth/logout"].some((x) => original?.url === x);
    if (
      error.response?.status === 401 &&
      original &&
      !original._retry &&
      accessToken &&
      !isLoginAddress
    ) {
      original._retry = true;
      try {
        if (unattended(lastTouch, Date.now())) throw error;
        original.headers.Authorization = `Bearer ${await renewLogin()}`;
        return api(original);
      } catch (e) {
        if (axios.isAxiosError(e) && loginOver(e.response?.status)) {
          clearLogin();
          if (window.location.pathname !== "/login") window.location.href = "/login";
        }
      }
    }
    if ((error.response?.data as { code?: string } | undefined)?.code === "login_setup") window.location.reload();     // opens the set-up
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
