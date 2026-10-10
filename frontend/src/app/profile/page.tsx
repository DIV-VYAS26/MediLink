"use client";
import { useCallback, useEffect, useState } from "react";
import { useAuth } from "@/components/AuthProvider";
import { apiFetch } from "@/lib/api";
type Consent = { id: string; purpose: string; revokedAt?: string | null; expiresAt?: string | null };
export default function ProfilePage() {
  const { user } = useAuth();
  const [consents, setConsents] = useState<Consent[]>([]);
  const [error, setError] = useState(""); const [busy, setBusy] = useState(false);
  const load = useCallback(async () => {
    if (!user?.patient_id) return;
    try {
      const response = await apiFetch(`/api/consents/${user.patient_id}`); const data = await response.json();
      if (!response.ok) throw new Error(data.detail?.message ?? "Consent settings could not be loaded.");
      setConsents(data);
    } catch (cause) { setError(cause instanceof Error ? cause.message : "Consent settings could not be loaded."); }
  }, [user]);
  useEffect(() => { queueMicrotask(() => void load()); }, [load]);
  async function update(id?: string) {
    setBusy(true); setError("");
    try {
      const response = await apiFetch(id ? `/api/consents/${id}/revoke` : "/api/consents", { method: "POST", body: id ? undefined : JSON.stringify({ patientId: user?.patient_id, purpose: "treatment", noticeVersion: "medilink-treatment-v1" }) });
      const data = await response.json(); if (!response.ok) throw new Error(data.detail?.message ?? "Consent could not be updated.");
      await load();
    } catch (cause) { setError(cause instanceof Error ? cause.message : "Consent could not be updated."); }
    finally { setBusy(false); }
  }
  const active = consents.filter(c => !c.revokedAt && (!c.expiresAt || new Date(c.expiresAt) > new Date()));
  return <div className="page-container application-page"><header className="app-page-header"><div><p className="eyebrow">Your account</p><h1>{user?.name}</h1><p>{user?.email}</p></div></header><section className="tool-panel"><dl className="metadata-grid"><div><dt>Account type</dt><dd>{user?.role}</dd></div><div><dt>Account ID</dt><dd>{user?.sub}</dd></div><div><dt>Status</dt><dd>{user?.account_status}</dd></div></dl></section>{user?.role === "patient" && <section className="tool-panel"><h2>Treatment consent</h2><p>Allow your assigned doctor to add diagnoses and clinical history to your MediLink record. You can withdraw this permission here. Existing records are retained; withdrawal prevents further clinical writes when consent enforcement is enabled.</p>{active.length === 0 ? <button className="button button-primary" disabled={busy} onClick={() => update()}>Allow treatment records</button> : active.map(c => <div key={c.id}><p>{c.purpose}: granted</p><button className="button button-secondary" disabled={busy} onClick={() => update(c.id)}>Withdraw consent</button></div>)}</section>}{error && <p role="alert" className="notice notice-error">{error}</p>}</div>;
}
