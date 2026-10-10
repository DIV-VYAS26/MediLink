"use client";
import { FormEvent, useCallback, useEffect, useState } from "react";
import { apiFetch } from "@/lib/api";
import { useAuth } from "@/components/AuthProvider";

type Connection = { patientId: string; patientName?: string; doctorId?: string; doctorName?: string; system?: string };
export default function PeoplePage() {
  const { user } = useAuth();
  const [connections, setConnections] = useState<Connection[]>([]);
  const [error, setError] = useState(""); const [busy, setBusy] = useState(false);
  const load = useCallback(async () => {
    try {
      const response = await apiFetch("/api/connections?limit=200"); const data = await response.json();
      if (!response.ok) throw new Error(data.detail?.message ?? "Connections could not be loaded.");
      setConnections(data);
    } catch (cause) { setError(cause instanceof Error ? cause.message : "Connections could not be loaded."); }
  }, []);
  useEffect(() => { queueMicrotask(() => void load()); }, [load]);
  async function connect(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); const form = event.currentTarget; setBusy(true); setError("");
    try {
      const response = await apiFetch("/api/connections", { method: "POST", body: JSON.stringify(Object.fromEntries(new FormData(form))) });
      const data = await response.json(); if (!response.ok) throw new Error(data.detail?.message ?? "Connection could not be saved.");
      form.reset(); await load();
    } catch (cause) { setError(cause instanceof Error ? cause.message : "Connection could not be saved."); }
    finally { setBusy(false); }
  }
  return <div className="page-container application-page"><header className="app-page-header"><div><p className="eyebrow">Care team</p><h1>{user?.role === "patient" ? "Your doctor" : "Patient assignments"}</h1><p>{user?.role === "admin" ? "Assign registered patients to approved doctors. Account IDs are listed under Accounts." : "Only your own care relationships appear here."}</p></div><button className="button button-secondary" onClick={load}>Refresh</button></header>{error && <p className="notice notice-error" role="alert">{error}</p>}
    {user?.role === "admin" && <form className="tool-panel form-stack" onSubmit={connect}><h2>Assign or reassign a patient</h2><label className="field-label" htmlFor="patient-id">Patient account ID</label><input className="field-input" id="patient-id" name="patientId" required /><label className="field-label" htmlFor="doctor-id">Approved doctor account ID</label><input className="field-input" id="doctor-id" name="doctorId" required /><label className="field-label" htmlFor="patient-system">AYUSH system</label><select id="patient-system" className="field-select" name="system"><option>Ayurveda</option><option>Siddha</option><option>Unani</option></select><button className="button button-primary" disabled={busy}>Save assignment</button></form>}
    <section className="tool-panel"><h2>{user?.role === "patient" ? "Assigned care team" : "Visible patients"}</h2>{connections.length === 0 && <p>No assignments yet.</p>}<div className="connection-list">{connections.map(connection => <article key={connection.patientId}><div><h3>{connection.patientName ?? "Patient"}</h3><p>{connection.patientId}</p><small>{connection.doctorName ?? connection.doctorId} · {connection.system}</small></div></article>)}</div></section>
  </div>;
}
