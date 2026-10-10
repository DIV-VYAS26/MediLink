"use client";

import { FormEvent, useCallback, useEffect, useState } from "react";
import { AlertCircle, History, RefreshCw } from "lucide-react";
import { apiFetch } from "@/lib/api";
import { useAuth } from "@/components/AuthProvider";

type HistoryItem = { id?: string; patientId: string; patientName?: string; submittedBy?: string; term: string; system: string; tm2Code?: string; icdCode?: string; icdDisplay?: string; addedDate?: string };

export default function HistoryPage() {
  const { user, ready } = useAuth();
  const [items, setItems] = useState<HistoryItem[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const load = useCallback(async () => {
    if (!user) return;
    setLoading(true); setError("");
    try { const response = await apiFetch("/api/history?limit=100"); const data = await response.json(); if (!response.ok) throw new Error(data.detail?.reason ?? data.detail?.message ?? "History could not be loaded."); setItems(data); }
    catch (cause) { setError(cause instanceof Error ? cause.message : "History could not be loaded."); }
    finally { setLoading(false); }
  }, [user]);
  useEffect(() => { queueMicrotask(() => void load()); }, [load]);

  async function add(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); const form = event.currentTarget; setError(""); setLoading(true);
    try {
      const response = await apiFetch("/api/history", { method: "POST", body: JSON.stringify(Object.fromEntries(new FormData(form))) });
      const data = await response.json(); if (!response.ok) throw new Error(data.detail?.message ?? "Record could not be saved. Check your assignment and patient consent.");
      form.reset(); await load();
    } catch (cause) { setError(cause instanceof Error ? cause.message : "Record could not be saved."); }
    finally { setLoading(false); }
  }

  return <div className="page-container application-page"><header className="app-page-header"><div><p className="eyebrow">Clinical workspace</p><h1>Clinical History</h1><p>Audited patient history visible to your authenticated role and patient access.</p></div><button className="button button-secondary" onClick={load} disabled={!user || loading}><RefreshCw size={16} />Refresh</button></header>{ready && !user && <div className="auth-required"><History size={28} /><h2>Sign in to view clinical history</h2><p>Clinical records are protected by role and patient-level access controls.</p></div>}{error && <div className="notice notice-error"><AlertCircle size={18} />{error}</div>}{user && !loading && items.length === 0 && !error && <div className="empty-state"><History size={28} /><h2>No visible history</h2><p>No records are available for this credential.</p></div>}{user?.role === "doctor" && <form className="tool-panel form-stack" onSubmit={add}><h2>Add clinical history</h2><label className="field-label" htmlFor="history-patient">Assigned patient ID</label><input className="field-input" id="history-patient" name="patientId" required /><label className="field-label" htmlFor="history-term">Diagnosis / clinical term</label><input className="field-input" id="history-term" name="term" required /><label className="field-label" htmlFor="history-system">AYUSH system</label><select className="field-select" id="history-system" name="system"><option>Ayurveda</option><option>Siddha</option><option>Unani</option></select><button className="button button-primary" disabled={loading}>Save clinical record</button></form>}<div className="table-shell">{items.length > 0 && <table className="data-table"><thead><tr><th>Date</th><th>Patient</th><th>Traditional term</th><th>System</th><th>TM2</th><th>Biomedical</th><th>Submitted by</th></tr></thead><tbody>{items.map(item => <tr key={item.id}><td>{item.addedDate ?? "—"}</td><td><strong>{item.patientName ?? item.patientId}</strong><small>{item.patientId}</small></td><td>{item.term}</td><td><span className="data-chip">{item.system}</span></td><td>{item.tm2Code ?? "Unmapped"}</td><td>{item.icdDisplay ?? item.icdCode ?? "—"}</td><td>{item.submittedBy ?? "—"}</td></tr>)}</tbody></table>}</div></div>;
}
