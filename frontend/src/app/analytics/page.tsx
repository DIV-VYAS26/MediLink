"use client";

import { useCallback, useEffect, useState } from "react";
import { AlertCircle, BarChart3, RefreshCw } from "lucide-react";
import { apiFetch } from "@/lib/api";
import { useAuth } from "@/components/AuthProvider";

type Morbidity = { total_records: number; systems: Record<string, number>; top_conditions: Array<{ system: string; term: string; tm2_code?: string; count: number; percentage: number }>; is_demo: boolean; data_provenance: string };

export default function AnalyticsPage() {
  const { user, ready } = useAuth(); const [data, setData] = useState<Morbidity | null>(null); const [error, setError] = useState(""); const [loading, setLoading] = useState(false);
  const load = useCallback(async () => { if (!user) return; setLoading(true); setError(""); try { const response = await apiFetch("/analytics/morbidity-frequency"); const body = await response.json(); if (!response.ok) throw new Error(body.detail?.reason ?? body.detail?.message ?? "Analytics could not be loaded."); setData(body); } catch (cause) { setError(cause instanceof Error ? cause.message : "Analytics could not be loaded."); } finally { setLoading(false); } }, [user]);
  useEffect(() => { queueMicrotask(() => void load()); }, [load]);
  const max = Math.max(1, ...(data?.top_conditions.map(item => item.count) ?? [1]));
  return <div className="page-container application-page"><header className="app-page-header"><div><p className="eyebrow">De-identified reporting</p><h1>Population Analytics</h1><p>Privacy-suppressed aggregate morbidity reporting for administrators and researchers.</p></div><button className="button button-secondary" onClick={load} disabled={!user || loading}><RefreshCw size={16} />Refresh</button></header>{ready && !user && <div className="auth-required"><BarChart3 size={28} /><h2>Sign in to view analytics</h2><p>An administrator or researcher API key is required.</p></div>}{error && <div className="notice notice-error"><AlertCircle size={18} />{error}</div>}{data && <><div className="metric-grid"><article><span>Total records</span><strong>{data.total_records.toLocaleString()}</strong></article>{Object.entries(data.systems).map(([system, count]) => <article key={system}><span>{system}</span><strong>{count.toLocaleString()}</strong></article>)}</div><section className="tool-panel"><div className="panel-title"><BarChart3 size={18} /><h2>Top conditions</h2>{data.is_demo && <span className="demo-flag">Demo / synthetic</span>}</div><p className="provenance-line">Provenance: {data.data_provenance}</p><div className="bar-list">{data.top_conditions.map(item => <div key={`${item.system}-${item.term}`}><div><span><strong>{item.term}</strong><small>{item.system} · {item.tm2_code ?? "Unmapped"}</small></span><span>{item.count} · {item.percentage}%</span></div><span className="bar-track"><span style={{ width: `${item.count / max * 100}%` }} /></span></div>)}</div></section></>}</div>;
}
