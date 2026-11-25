import axios from "axios";

/** JWT lives in memory and in sessionStorage (cleared when the tab closes; never localStorage). */
const KEY = "legal-cms.token";
let token: string | null = sessionStorage.getItem(KEY);
let onUnauthorized: (() => void) | null = null;

export const getToken = () => token;
export function setToken(t: string | null) {
  token = t;
  if (t) sessionStorage.setItem(KEY, t);
  else sessionStorage.removeItem(KEY);
}
export function setUnauthorizedHandler(fn: () => void) {
  onUnauthorized = fn;
}

// All calls go to /api, which Vite (dev) or nginx (docker) proxies to the FastAPI backend.
export const api = axios.create({ baseURL: "/api", timeout: 30000 });

api.interceptors.request.use((cfg) => {
  if (token) cfg.headers.Authorization = `Bearer ${token}`;
  return cfg;
});

api.interceptors.response.use(
  (r) => r,
  (err) => {
    const isLogin = err.config?.url?.includes("/auth/login");
    if (err.response?.status === 401 && !isLogin && token) {
      setToken(null);
      onUnauthorized?.();
    }
    return Promise.reject(err);
  },
);
