"use client";

import { FormEvent, useState } from "react";
import { AlertCircle, ArrowLeftRight, CheckCircle2 } from "lucide-react";
import { apiFetch } from "@/lib/api";

type Translation = Record<string, string | number | boolean | null | undefined>;

export default function TranslatePage() {
  const [sourceCode, setSourceCode] = useState("");
  const [targetSystem, setTargetSystem] = useState("ICD-11-TM2");
  const [result, setResult] = useState<Translation | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  async function translate(event: FormEvent) {
    event.preventDefault();
    if (!sourceCode.trim()) return;
    setLoading(true); setError(""); setResult(null);
    try {
      const response = await apiFetch("/$translate", { method: "POST", body: JSON.stringify({ source_code: sourceCode.trim(), target_system: targetSystem }) });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail?.message ?? data.detail ?? "Translation failed.");
      setResult(data);
    } catch (cause) { setError(cause instanceof Error ? cause.message : "Translation failed."); }
    finally { setLoading(false); }
  }

  return (
    <div className="page-container application-page">
      <header className="app-page-header"><div><p className="eyebrow">Terminology</p><h1>Translation Engine</h1><p>Resolve a traditional medicine term against available international coding mappings.</p></div><span className="page-emblem"><ArrowLeftRight size={24} /></span></header>
      <div className="two-column-layout">
        <form className="tool-panel form-stack" onSubmit={translate}>
          <div><label className="field-label" htmlFor="source-code">AYUSH concept or code</label><input id="source-code" className="field-input" value={sourceCode} onChange={event => setSourceCode(event.target.value)} placeholder="e.g. kAsaH or jvaraH" /></div>
          <div><label className="field-label" htmlFor="target-system">Target coding standard</label><select id="target-system" className="field-select" value={targetSystem} onChange={event => setTargetSystem(event.target.value)}><option>ICD-11-TM2</option><option>SNOMED-CT</option><option>ICD-10</option></select></div>
          <button className="button button-primary button-full" disabled={loading || !sourceCode.trim()}><ArrowLeftRight size={17} />{loading ? "Translating…" : "Translate concept"}</button>
          <div className="quick-terms"><span>Examples</span>{["kAsaH", "jvaraH", "Amlapitta", "humma"].map(term => <button type="button" key={term} onClick={() => setSourceCode(term)}>{term}</button>)}</div>
        </form>
        <section className="tool-panel result-panel" aria-live="polite">
          <div className="panel-title"><ArrowLeftRight size={18} /><h2>Mapping result</h2></div>
          {error && <div className="notice notice-error"><AlertCircle size={18} />{error}</div>}
          {!result && !error && <div className="empty-state compact"><ArrowLeftRight size={26} /><h3>Ready to translate</h3><p>Enter a term to inspect available mappings and provenance.</p></div>}
          {result && <div className="mapping-result"><div className="mapping-status"><CheckCircle2 size={18} /><span>{String(result.mapping_status ?? "resolved")}</span>{result.demo_data && <span className="demo-flag">Demo data</span>}</div><h3>{String(result.source_term ?? result.source_code)}</h3><p>{String(result.display_name ?? "")}</p><dl className="metadata-grid single"><div><dt>NAMASTE code</dt><dd>{String(result.namaste_code ?? "Not supplied")}</dd></div><div><dt>ICD-11 TM2</dt><dd>{String(result.tm2_code ?? "Unmapped")}</dd></div><div><dt>Biomedical code</dt><dd>{String(result.biomedicine_code ?? "Not available")}</dd></div><div><dt>Mapping source</dt><dd>{String(result.mapping_source ?? "Not supplied")}</dd></div><div><dt>Relationship</dt><dd>{String(result.mapping_relationship ?? "Not mapped")}</dd></div><div><dt>Confidence</dt><dd>{Math.round(Number(result.confidence ?? 0) * 100)}%</dd></div></dl></div>}
        </section>
      </div>
    </div>
  );
}
