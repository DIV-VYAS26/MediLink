"use client";

import { FormEvent, useMemo, useState } from "react";
import { AlertCircle, CheckCircle2, Code2, Package } from "lucide-react";
import { apiFetch } from "@/lib/api";

const SAMPLE_BUNDLE = {
  resourceType: "Bundle", type: "transaction", entry: [
    { fullUrl: "Patient/p1", resource: { resourceType: "Patient", id: "p1" } },
    { fullUrl: "Condition/c1", resource: { resourceType: "Condition", id: "c1", subject: { reference: "Patient/p1" }, code: { coding: [{ system: "http://namaste.ayush.gov.in", code: "kAsaH", display: "Cough" }] } } },
  ],
};

export default function BundlePage() {
  const initial = useMemo(() => JSON.stringify(SAMPLE_BUNDLE, null, 2), []);
  const [bundleText, setBundleText] = useState(initial);
  const [result, setResult] = useState<Record<string, unknown> | null>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);

  async function submit(event: FormEvent) {
    event.preventDefault(); setError(""); setResult(null);
    let bundle: unknown;
    try { bundle = JSON.parse(bundleText); } catch { setError("The Bundle is not valid JSON."); return; }
    setLoading(true);
    try {
      const response = await apiFetch("/Bundle", { method: "POST", body: JSON.stringify({ bundle }) });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail?.message ?? data.detail?.issue?.[0]?.diagnostics ?? "Bundle submission failed.");
      setResult(data);
    } catch (cause) { setError(cause instanceof Error ? cause.message : "Bundle submission failed."); }
    finally { setLoading(false); }
  }

  return (
    <div className="page-container application-page">
      <header className="app-page-header"><div><p className="eyebrow">FHIR interoperability</p><h1>FHIR Bundle Processor</h1><p>Validate and persist a clinical FHIR R4 Bundle, then check its NHCX claim readiness.</p></div><span className="page-emblem"><Package size={24} /></span></header>
      <div className="two-column-layout bundle-layout">
        <form className="tool-panel form-stack" onSubmit={submit}><div className="panel-title"><Code2 size={18} /><h2>Bundle JSON</h2></div><label className="field-label" htmlFor="bundle-json">FHIR R4 Bundle</label><textarea id="bundle-json" className="code-input" value={bundleText} onChange={event => setBundleText(event.target.value)} spellCheck={false} /><div className="form-actions"><button type="button" className="button button-secondary" onClick={() => setBundleText(initial)}>Reset sample</button><button className="button button-primary" disabled={loading}>{loading ? "Processing…" : "Process Bundle"}</button></div></form>
        <section className="tool-panel result-panel" aria-live="polite"><div className="panel-title"><Package size={18} /><h2>Processing result</h2></div>{error && <div className="notice notice-error"><AlertCircle size={18} />{error}</div>}{!result && !error && <div className="empty-state compact"><Package size={28} /><h3>Ready for validation</h3><p>Sign in as a doctor, practitioner, or administrator, then submit a Bundle.</p></div>}{result && <div className="success-result"><CheckCircle2 size={28} /><h3>Bundle processed</h3><dl className="metadata-grid single"><div><dt>Bundle ID</dt><dd>{String(result.bundle_id)}</dd></div><div><dt>Status</dt><dd>{String(result.status)}</dd></div><div><dt>Audit ID</dt><dd>{String(result.audit_id ?? "Not available")}</dd></div><div><dt>Correction logged</dt><dd>{result.correction_logged ? "Yes" : "No"}</dd></div></dl><pre className="json-output">{JSON.stringify(result, null, 2)}</pre></div>}</section>
      </div>
    </div>
  );
}
