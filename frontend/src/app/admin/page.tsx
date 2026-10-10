"use client";
import { FormEvent, useCallback, useEffect, useState } from "react";
import { apiFetch } from "@/lib/api";
import { useAuth } from "@/components/AuthProvider";

type Account = { id: string; name: string; email: string; role: string; status: string };
export default function AdminPage() {
  const { user } = useAuth();
  const [accounts, setAccounts] = useState<Account[]>([]);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [offset, setOffset] = useState(0);
  const [more, setMore] = useState(false);
  const load = useCallback(async () => {
    setError("");
    try {
      const response = await apiFetch(`/api/auth/users?limit=100&offset=${offset}`);
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail?.message ?? "Accounts could not be loaded.");
      setAccounts(data); setMore(data.length === 100);
    } catch (cause) { setError(cause instanceof Error ? cause.message : "Accounts could not be loaded."); }
  }, [offset]);
  useEffect(() => { queueMicrotask(() => void load()); }, [load]);
  async function change(account: Account, status: string) {
    setBusy(true); setError("");
    try {
      const response = await apiFetch(`/api/auth/users/${account.id}`, { method: "PATCH", body: JSON.stringify({ status }) });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail?.message ?? "Account could not be updated.");
      await load();
    } catch (cause) { setError(cause instanceof Error ? cause.message : "Account could not be updated."); }
    finally { setBusy(false); }
  }
  async function create(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); const form = event.currentTarget;
    const data = Object.fromEntries(new FormData(form));
    setBusy(true); setError("");
    try {
      const response = await apiFetch("/api/auth/users", { method: "POST", body: JSON.stringify(data) });
      const body = await response.json();
      if (!response.ok) throw new Error(body.detail?.message ?? "Check the form. Passwords must contain at least 12 characters.");
      form.reset(); await load();
    } catch (cause) { setError(cause instanceof Error ? cause.message : "Account could not be created."); }
    finally { setBusy(false); }
  }
  return <div className="page-container application-page"><header className="app-page-header"><div><p className="eyebrow">Administration</p><h1>Accounts and approvals</h1><p>Approve doctors, manage access, and create additional accounts.</p></div><button className="button button-secondary" disabled={busy} onClick={load}>Refresh</button></header>
    {error && <p role="alert" className="notice notice-error">{error}</p>}
    <div className="table-shell"><table className="data-table"><thead><tr><th>Name</th><th>Email</th><th>Role</th><th>Status</th><th>Access</th></tr></thead><tbody>{accounts.map(account => <tr key={account.id}><td>{account.name}<small>{account.id}</small></td><td>{account.email}</td><td>{account.role}</td><td>{account.status}</td><td>{account.id === user?.sub ? "Your account" : <button className="button button-secondary" disabled={busy} onClick={() => change(account, account.status === "active" ? "disabled" : "active")}>{account.status === "pending" ? "Approve doctor" : account.status === "active" ? "Disable" : "Enable"}</button>}</td></tr>)}</tbody></table></div>
    <div className="hero-actions"><button className="button button-secondary" disabled={offset === 0 || busy} onClick={() => setOffset(Math.max(0, offset - 100))}>Previous</button><button className="button button-secondary" disabled={!more || busy} onClick={() => setOffset(offset + 100)}>Next</button></div>
    <form className="tool-panel form-stack" onSubmit={create}><h2>Create an account</h2><label className="field-label" htmlFor="new-name">Full name</label><input className="field-input" id="new-name" name="name" required maxLength={255} /><label className="field-label" htmlFor="new-email">Email</label><input className="field-input" type="email" id="new-email" name="email" required /><label className="field-label" htmlFor="new-role">Role</label><select className="field-select" id="new-role" name="role"><option value="patient">Patient</option><option value="doctor">Doctor (approved)</option><option value="admin">Administrator</option></select><label className="field-label" htmlFor="new-password">Initial password</label><input className="field-input" type="password" id="new-password" name="password" autoComplete="new-password" minLength={12} maxLength={128} required /><button className="button button-primary" disabled={busy}>Create account</button></form>
  </div>;
}
