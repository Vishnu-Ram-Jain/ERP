import {
  createContext,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from "react";
import { api, clearLogin, mayBeLoggedIn, renewLogin, setLogin } from "./api";
import { forgetBranch } from "./branch";
import { queryClient } from "./queryClient";

export interface AuthUser {
  id: number;
  username: string;
  full_name: string;
  role: string;
  is_superuser: boolean;
  permissions: string[];
  /** To be done before anything else opens. */
  setup: "" | "password" | "second_step";
}

/** After the password: logged in, or the ticket for the code of the phone. */
export interface LoginAnswer {
  access_token: string;
  user: AuthUser | null;
  second_step: boolean;
  ticket: string;
}

interface AuthContextValue {
  user: AuthUser | null;
  loading: boolean;
  /** Returns the ticket when the code of the phone is still needed. */
  login: (username: string, password: string) => Promise<string>;
  enterCode: (ticket: string, code: string, recovery: boolean) => Promise<void>;
  /** A new login of the same person (after a new password), or fresh details of the present one. */
  accept: (answer: LoginAnswer) => void;
  reload: () => Promise<void>;
  logout: () => Promise<void>;
  can: (...codes: string[]) => boolean;
}

const AuthContext = createContext<AuthContextValue | undefined>(undefined);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<AuthUser | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let active = true;
    async function bootstrap() {
      // The page a server prints to a PDF has no login and asks for none.
      if (!mayBeLoggedIn() || window.location.pathname.startsWith("/render/")) {
        setLoading(false);
        return;
      }
      try {
        await renewLogin();
        const { data } = await api.get<AuthUser>("/auth/me");
        if (active) setUser(data);
      } catch {
        clearLogin();
      } finally {
        if (active) setLoading(false);
      }
    }
    bootstrap();
    return () => {
      active = false;
    };
  }, []);

  async function login(username: string, password: string) {
    const form = new URLSearchParams();
    form.append("username", username);
    form.append("password", password);
    const { data } = await api.post<LoginAnswer>("/auth/login", form, {
      headers: { "Content-Type": "application/x-www-form-urlencoded" },
    });
    accept(data);
    return data.ticket;
  }

  async function enterCode(ticket: string, code: string, recovery: boolean) {
    accept((await api.post<LoginAnswer>("/auth/second-step", { ticket, code, recovery })).data);
  }

  function accept(answer: LoginAnswer) {
    if (!answer.user) return;
    setLogin(answer.access_token, answer.user.id);
    setUser(answer.user);
  }

  async function reload() {
    setUser((await api.get<AuthUser>("/auth/me")).data);
  }

  async function logout() {
    await api.post("/auth/logout").catch(() => undefined);         // not reachable: the login ends by itself later
    clearLogin();
    forgetBranch();
    queryClient.clear();
    setUser(null);
  }

  function can(...codes: string[]) {
    if (!user) return false;
    if (user.is_superuser || user.permissions.includes("*")) return true;
    return codes.some((c) => user.permissions.includes(c));
  }

  const value = useMemo<AuthContextValue>(
    () => ({ user, loading, login, enterCode, accept, reload, logout, can }),
    [user, loading],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

// eslint-disable-next-line react-refresh/only-export-components
export function useAuth() {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used within AuthProvider");
  return ctx;
}
