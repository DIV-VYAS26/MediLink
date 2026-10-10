"use client";

import { useEffect, useRef, useState } from "react";
import { HeartPulse, LogIn, ShieldCheck, Stethoscope, UserRound, UserRoundPlus, X } from "lucide-react";
import { AccountRole, useAuth } from "@/components/AuthProvider";

type Mode = "signin" | "signup";

const ACCOUNT_TYPES: Array<{ role: AccountRole; name: string; email: string; icon: typeof Stethoscope }> = [
  { role: "doctor", name: "Doctor", email: "Clinical workspace", icon: Stethoscope },
  { role: "patient", name: "Patient", email: "Your health records", icon: HeartPulse },
  { role: "admin", name: "Administrator", email: "Account management", icon: ShieldCheck },
];

export default function SignInDialog({ open, onClose }: { open: boolean; onClose: () => void }) {
  const { signIn, signUp } = useAuth();
  const [mode, setMode] = useState<Mode>("signin");
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [role, setRole] = useState<AccountRole>("patient");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  const inputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (open) window.setTimeout(() => inputRef.current?.focus(), 0);
  }, [open, mode]);

  if (!open) return null;

  function reset(nextMode: Mode) {
    setMode(nextMode);
    if (nextMode === "signup" && role === "admin") setRole("patient");
    setError("");
    setPassword("");
    setConfirmPassword("");
  }

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    setError("");
    if (mode === "signup" && password !== confirmPassword) {
      setError("Passwords do not match.");
      return;
    }
    if (mode === "signup" && password.length < 12) {
      setError("Password must be at least 12 characters.");
      return;
    }
    setLoading(true);
    try {
      if (mode === "signin") await signIn(email, password, role);
      else {
        if (role === "admin") throw new Error("Administrator accounts must be created by an administrator.");
        await signUp({ name: name.trim(), email, password, role });
      }
      setName("");
      setEmail("");
      setPassword("");
      setConfirmPassword("");
      onClose();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Authentication failed.");
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="dialog-backdrop" role="presentation" onMouseDown={event => event.target === event.currentTarget && onClose()}>
      <section className="dialog auth-dialog" role="dialog" aria-modal="true" aria-labelledby="auth-title">
        <button className="icon-button dialog-close" type="button" onClick={onClose} aria-label="Close authentication dialog"><X size={18} /></button>
        <span className="dialog-icon" aria-hidden="true">{mode === "signin" ? <UserRound size={24} /> : <UserRoundPlus size={24} />}</span>
        <p className="eyebrow">MediLink account</p>
        <h2 id="auth-title">{mode === "signin" ? "Welcome back" : "Create your account"}</h2>
        <p className="dialog-description">{mode === "signin" ? "Choose your account type and sign in with your saved credentials." : "Create a patient account or request a doctor account."}</p>

        <div className="auth-tabs" role="tablist" aria-label="Authentication mode">
          <button type="button" role="tab" aria-selected={mode === "signin"} className={mode === "signin" ? "active" : ""} onClick={() => reset("signin")}>Sign in</button>
          <button type="button" role="tab" aria-selected={mode === "signup"} className={mode === "signup" ? "active" : ""} onClick={() => reset("signup")}>Sign up</button>
        </div>

        <form onSubmit={submit} className="form-stack auth-form">
          {mode === "signup" && <div><label className="field-label" htmlFor="auth-name">Full name</label><input ref={inputRef} id="auth-name" className="field-input" value={name} onChange={event => setName(event.target.value)} autoComplete="name" required /></div>}
          <div><label className="field-label" htmlFor="auth-email">Email address</label><input ref={mode === "signin" ? inputRef : undefined} id="auth-email" className="field-input" type="email" value={email} onChange={event => setEmail(event.target.value)} placeholder="you@example.com" autoComplete="email" required /></div>
          <div><label className="field-label" htmlFor="auth-role">Account type</label><select id="auth-role" className="field-select" value={role} onChange={event => setRole(event.target.value as AccountRole)}><option value="patient">Patient</option><option value="doctor">Doctor</option>{mode === "signin" && <option value="admin">Administrator</option>}</select></div>
          <div><label className="field-label" htmlFor="auth-password">Password</label><input id="auth-password" className="field-input" type="password" value={password} onChange={event => setPassword(event.target.value)} autoComplete={mode === "signin" ? "current-password" : "new-password"} required /></div>
          {mode === "signup" && <div><label className="field-label" htmlFor="auth-confirm-password">Confirm password</label><input id="auth-confirm-password" className="field-input" type="password" value={confirmPassword} onChange={event => setConfirmPassword(event.target.value)} autoComplete="new-password" required /></div>}
          {error && <p className="form-error" role="alert">{error}</p>}
          <button className="button button-primary button-full" type="submit" disabled={loading || !email.trim() || !password || (mode === "signup" && !name.trim())}><LogIn size={17} />{loading ? "Please wait…" : mode === "signin" ? "Sign in" : "Create account"}</button>
        </form>

        {mode === "signin" && <div className="demo-login-section"><div className="auth-divider"><span>Choose your workspace</span></div><div className="demo-account-grid">{ACCOUNT_TYPES.map(({ role: accountRole, name: accountName, email: description, icon: Icon }) => <button type="button" key={accountRole} className="demo-account" aria-label={`${accountName} ${description}`} aria-pressed={role === accountRole} disabled={loading} onClick={() => setRole(accountRole)}><Icon size={18} /><span><strong>{accountName}</strong><small>{description}</small></span></button>)}</div></div>}
        <p className="dialog-note">{mode === "signup" && role === "doctor" ? "Doctor accounts require administrator approval before clinical access." : "Your account is saved securely and can be used again from any device."}</p>
      </section>
    </div>
  );
}
