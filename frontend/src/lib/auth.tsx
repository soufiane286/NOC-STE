import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from "react";
import { api, setUnauthorizedHandler, tokenStore } from "./api";
import type { User } from "./types";

interface MePayload { user: User; permissions: string[] }
interface AuthState {
  user: User | null;
  permissions: string[];
  loading: boolean;
  login: (username: string, password: string) => Promise<void>;
  logout: () => Promise<void>;
  refresh: () => Promise<void>;
  setMe: (me: MePayload) => void;
  can: (perm: string) => boolean;
}

const Ctx = createContext<AuthState>(null as unknown as AuthState);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [permissions, setPermissions] = useState<string[]>([]);
  const [loading, setLoading] = useState(true);

  const setMe = useCallback((me: MePayload) => {
    setUser(me.user);
    setPermissions(me.permissions);
  }, []);

  const clear = useCallback(() => {
    tokenStore.clear();
    setUser(null);
    setPermissions([]);
  }, []);

  const refresh = useCallback(async () => {
    if (!tokenStore.get()) return clear();
    try {
      setMe(await api.get<MePayload>("/api/auth/me"));
    } catch {
      clear();
    }
  }, [clear, setMe]);

  useEffect(() => {
    setUnauthorizedHandler(clear);
    refresh().finally(() => setLoading(false));
  }, [clear, refresh]);

  const login = async (username: string, password: string) => {
    const r = await api.post<MePayload & { token: string }>("/api/auth/login", { username, password });
    tokenStore.set(r.token);
    setMe(r);
  };

  const logout = async () => {
    try { await api.post("/api/auth/logout"); } catch { /* session may already be gone */ }
    clear();
  };

  const can = (perm: string) => permissions.includes(perm);

  return (
    <Ctx.Provider value={{ user, permissions, loading, login, logout, refresh, setMe, can }}>
      {children}
    </Ctx.Provider>
  );
}

export const useAuth = () => useContext(Ctx);
