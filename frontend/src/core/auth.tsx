import {
  createContext,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from "react";
import { api, clearTokens, hasToken, setTokens } from "./api";
import { forgetBranch } from "./branch";
import { queryClient } from "./queryClient";

export interface AuthUser {
  id: number;
  username: string;
  full_name: string;
  role: string;
  is_superuser: boolean;
  permissions: string[];
}

interface AuthContextValue {
  user: AuthUser | null;
  loading: boolean;
  login: (username: string, password: string) => Promise<void>;
  logout: () => void;
  can: (...codes: string[]) => boolean;
}

const AuthContext = createContext<AuthContextValue | undefined>(undefined);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<AuthUser | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let active = true;
    async function bootstrap() {
      if (!hasToken()) {
        setLoading(false);
        return;
      }
      try {
        const { data } = await api.get<AuthUser>("/auth/me");
        if (active) setUser(data);
      } catch {
        clearTokens();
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
    const { data } = await api.post("/auth/login", form, {
      headers: { "Content-Type": "application/x-www-form-urlencoded" },
    });
    setTokens(data.access_token, data.refresh_token);
    setUser(data.user as AuthUser);
  }

  function logout() {
    clearTokens();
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
    () => ({ user, loading, login, logout, can }),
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
