"use client";

import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import { apiFetch, setCsrfToken } from "@/lib/api";

export type AppRole = "admin" | "doctor" | "patient" | "practitioner" | "researcher" | "insurance_clerk";
export type AccountRole = "doctor" | "patient" | "admin";
export type Principal = {
  sub: string; name: string; email?: string; role: AppRole;
  practitioner_id?: string | null; patient_id?: string | null; abha_id?: string | null;
  account_status: "active" | "pending" | "disabled";
};
export type SignUpDetails = { name: string; email: string; password: string; role: "doctor" | "patient" };
type AuthContextValue = {
  user: Principal | null; ready: boolean;
  signIn: (email: string, password: string, role: AccountRole) => Promise<void>;
  signUp: (details: SignUpDetails) => Promise<void>;
  signOut: () => Promise<void>;
};
const AuthContext = createContext<AuthContextValue>({
  user: null, ready: true, signIn: async () => undefined, signUp: async () => undefined, signOut: async () => undefined,
});

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [user, setUser] = useState<Principal | null>(null);
  const [ready, setReady] = useState(false);
  useEffect(() => {
    let mounted = true;
    // Remove credentials and accounts from the retired browser-only demo implementation.
    localStorage.removeItem("medilink_mock_accounts");
    sessionStorage.removeItem("medilink_session_profile");
    sessionStorage.removeItem("medilink_api_key");
    const expired = () => setUser(null);
    window.addEventListener("medilink-session-expired", expired);
    apiFetch("/api/auth/me").then(async response => {
      if (response.ok && mounted) setUser(await response.json());
    }).catch(() => undefined).finally(() => { if (mounted) setReady(true); });
    return () => { mounted = false; window.removeEventListener("medilink-session-expired", expired); };
  }, []);

  const authenticate = useCallback(async (path: string, payload: object) => {
    const response = await apiFetch(path, { method: "POST", body: JSON.stringify(payload) });
    const data = await response.json();
    if (!response.ok) throw new Error(typeof data.detail === "string" ? data.detail : data.detail?.message ?? "Please check the form and try again.");
    const { csrf_token, ...identity } = data;
    setCsrfToken(csrf_token);
    setUser(identity);
  }, []);
  const signIn = useCallback((email: string, password: string, role: AccountRole) =>
    authenticate("/api/auth/login", { email, password, role }), [authenticate]);
  const signUp = useCallback((details: SignUpDetails) => authenticate("/api/auth/signup", details), [authenticate]);
  const signOut = useCallback(async () => {
    const response = await apiFetch("/api/auth/logout", { method: "POST" });
    if (!response.ok && response.status !== 401) throw new Error("Sign out failed. Please try again.");
    setCsrfToken(""); setUser(null);
  }, []);
  const value = useMemo(() => ({ user, ready, signIn, signUp, signOut }), [user, ready, signIn, signUp, signOut]);
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}
export function useAuth() { return useContext(AuthContext); }
