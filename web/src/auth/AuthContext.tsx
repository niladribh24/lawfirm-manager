import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { getToken, setToken, setUnauthorizedHandler } from "../api/client";
import * as ep from "../api/endpoints";
import type { Me } from "../lib/types";
import type { Role } from "../lib/enums";

interface AuthState {
  user: Me | null;
  loading: boolean;
  login: (username: string, password: string) => Promise<void>;
  register: (body: unknown) => Promise<void>;
  logout: () => void;
  can: (...roles: Role[]) => boolean;
}

const AuthCtx = createContext<AuthState | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const qc = useQueryClient();
  const [user, setUser] = useState<Me | null>(null);
  const [loading, setLoading] = useState<boolean>(!!getToken());

  const logout = useCallback(() => {
    setToken(null);
    setUser(null);
    qc.clear();
  }, [qc]);

  useEffect(() => {
    setUnauthorizedHandler(() => {
      setUser(null);
      qc.clear();
    });
    if (getToken()) {
      ep.me().then(setUser).catch(() => setToken(null)).finally(() => setLoading(false));
    }
  }, [qc]);

  const login = useCallback(async (username: string, password: string) => {
    const t = await ep.login(username, password);
    setToken(t.access_token);
    qc.clear();
    setUser(await ep.me());
  }, [qc]);

  const register = useCallback(async (body: unknown) => {
    const t = await ep.register(body);
    setToken(t.access_token);
    qc.clear();
    setUser(await ep.me());
  }, [qc]);

  const value = useMemo<AuthState>(() => ({
    user, loading, login, register, logout,
    can: (...roles) => !!user && roles.includes(user.role),
  }), [user, loading, login, register, logout]);

  return <AuthCtx.Provider value={value}>{children}</AuthCtx.Provider>;
}

export function useAuth(): AuthState {
  const ctx = useContext(AuthCtx);
  if (!ctx) throw new Error("useAuth outside AuthProvider");
  return ctx;
}
