"use client";

import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import { apiFetch, clearSessionKey, getSessionKey, setSessionKey } from "@/lib/api";

export type AppRole = "admin" | "doctor" | "patient" | "practitioner" | "researcher" | "insurance_clerk";

export type Principal = {
  sub: string;
  name: string;
  email?: string;
  role: AppRole;
  practitioner_id?: string | null;
  abha_id?: string | null;
};

export type SignUpDetails = {
  name: string;
  email: string;
  password: string;
  role: "doctor" | "patient";
};

export type DemoRole = "doctor" | "patient" | "admin";

type StoredAccount = Omit<SignUpDetails, "password"> & { id: string; passwordHash: string };
type PublicAccount = { id: string; name: string; email: string; role: DemoRole };

type AuthContextValue = {
  user: Principal | null;
  ready: boolean;
  signIn: (email: string, password: string) => Promise<void>;
  signUp: (details: SignUpDetails) => Promise<void>;
  demoSignIn: (role: DemoRole) => Promise<void>;
  signOut: () => void;
};

const LOCAL_USERS_KEY = "medilink_mock_accounts";
const SESSION_PROFILE_KEY = "medilink_session_profile";

const DEMO_ACCOUNTS: Record<DemoRole, PublicAccount & { password: string; token: string }> = {
  doctor: {
    id: "demo-doctor",
    name: "Dr. Asha Sharma",
    email: "doctor@medilink.demo",
    password: "Doctor@123",
    role: "doctor",
    token: "medilink-demo-doctor",
  },
  patient: {
    id: "demo-patient",
    name: "Arjun Mehta",
    email: "patient@medilink.demo",
    password: "Patient@123",
    role: "patient",
    token: "medilink-demo-patient",
  },
  admin: {
    id: "demo-admin",
    name: "MediLink Administrator",
    email: "admin@medilink.demo",
    password: "Admin@123",
    role: "admin",
    token: "medilink-demo-admin",
  },
};

const ROLE_TOKENS: Record<"doctor" | "patient", string> = {
  doctor: DEMO_ACCOUNTS.doctor.token,
  patient: DEMO_ACCOUNTS.patient.token,
};

const AuthContext = createContext<AuthContextValue>({
  user: null,
  ready: true,
  signIn: async () => undefined,
  signUp: async () => undefined,
  demoSignIn: async () => undefined,
  signOut: () => undefined,
});

function normalizeEmail(email: string) {
  return email.trim().toLowerCase();
}

async function hashPassword(password: string): Promise<string> {
  const bytes = new TextEncoder().encode(password);
  const digest = await crypto.subtle.digest("SHA-256", bytes);
  return Array.from(new Uint8Array(digest), byte => byte.toString(16).padStart(2, "0")).join("");
}

function storedAccounts(): StoredAccount[] {
  if (typeof window === "undefined") return [];
  try {
    return JSON.parse(window.localStorage.getItem(LOCAL_USERS_KEY) ?? "[]") as StoredAccount[];
  } catch {
    return [];
  }
}

function sessionProfile(): PublicAccount | null {
  if (typeof window === "undefined") return null;
  try {
    return JSON.parse(window.sessionStorage.getItem(SESSION_PROFILE_KEY) ?? "null") as PublicAccount | null;
  } catch {
    return null;
  }
}

async function identity(): Promise<Principal> {
  const response = await apiFetch("/api/auth/me");
  if (!response.ok) throw new Error("The local demo session could not be started. Make sure Docker is running.");
  return response.json();
}

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [user, setUser] = useState<Principal | null>(null);
  const [ready, setReady] = useState(false);

  useEffect(() => {
    const profile = sessionProfile();
    if (!getSessionKey() || !profile) {
      queueMicrotask(() => setReady(true));
      return;
    }
    identity()
      .then(backendUser => setUser({ ...backendUser, sub: profile.id, name: profile.name, email: profile.email, role: profile.role }))
      .catch(() => {
        clearSessionKey();
        window.sessionStorage.removeItem(SESSION_PROFILE_KEY);
      })
      .finally(() => setReady(true));
  }, []);

  const establishSession = useCallback(async (account: PublicAccount, token: string) => {
    setSessionKey(token);
    try {
      const backendUser = await identity();
      const profile = { id: account.id, name: account.name, email: account.email, role: account.role };
      window.sessionStorage.setItem(SESSION_PROFILE_KEY, JSON.stringify(profile));
      setUser({ ...backendUser, sub: account.id, name: account.name, email: account.email, role: account.role });
    } catch (error) {
      clearSessionKey();
      throw error;
    }
  }, []);

  const demoSignIn = useCallback(async (role: DemoRole) => {
    const account = DEMO_ACCOUNTS[role];
    await establishSession(account, account.token);
  }, [establishSession]);

  const signIn = useCallback(async (email: string, password: string) => {
    const normalizedEmail = normalizeEmail(email);
    const demo = Object.values(DEMO_ACCOUNTS).find(account => account.email === normalizedEmail);
    if (demo) {
      if (demo.password !== password) throw new Error("Email or password is incorrect.");
      await establishSession(demo, demo.token);
      return;
    }

    const account = storedAccounts().find(candidate => normalizeEmail(candidate.email) === normalizedEmail);
    if (!account || account.passwordHash !== await hashPassword(password)) {
      throw new Error("Email or password is incorrect.");
    }
    await establishSession(account, ROLE_TOKENS[account.role]);
  }, [establishSession]);

  const signUp = useCallback(async (details: SignUpDetails) => {
    const email = normalizeEmail(details.email);
    if (Object.values(DEMO_ACCOUNTS).some(account => account.email === email) || storedAccounts().some(account => normalizeEmail(account.email) === email)) {
      throw new Error("An account with this email already exists.");
    }
    const account: StoredAccount = {
      name: details.name,
      role: details.role,
      id: `local-${crypto.randomUUID()}`,
      email,
      passwordHash: await hashPassword(details.password),
    };
    const accounts = storedAccounts();
    accounts.push(account);
    window.localStorage.setItem(LOCAL_USERS_KEY, JSON.stringify(accounts));
    await establishSession(account, ROLE_TOKENS[account.role]);
  }, [establishSession]);

  const signOut = useCallback(() => {
    clearSessionKey();
    window.sessionStorage.removeItem(SESSION_PROFILE_KEY);
    setUser(null);
  }, []);

  const value = useMemo(
    () => ({ user, ready, signIn, signUp, demoSignIn, signOut }),
    [user, ready, signIn, signUp, demoSignIn, signOut],
  );
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth() {
  return useContext(AuthContext);
}
