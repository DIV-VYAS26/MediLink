"use client";

import { FormEvent, useState } from "react";
import { AlertCircle, Search, SlidersHorizontal } from "lucide-react";
import { apiFetch } from "@/lib/api";

type SearchResult = {
  source_term: string; display_name: string; namaste_code?: string | null; tm2_code?: string | null;
  tm2_display?: string | null; system: string; language?: string | null; mapping_status?: string | null;
  mapping_relationship?: string | null; match_method: string;
};

export default function SearchPage() {
  const [query, setQuery] = useState("");
  const [system, setSystem] = useState("");
  const [limit, setLimit] = useState("10");
  const [results, setResults] = useState<SearchResult[]>([]);
  const [searched, setSearched] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  async function search(event?: FormEvent) {
    event?.preventDefault();
    if (!query.trim()) return;
    setLoading(true); setError("");
    try {
      const params = new URLSearchParams({ q: query.trim(), limit });
      if (system) params.set("system", system);
      const response = await apiFetch(`/$expand?${params}`);
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail?.message ?? data.detail ?? "Search failed.");
      setResults(data.results ?? []); setSearched(true);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Search failed.");
    } finally { setLoading(false); }
  }

  return (
    <div className="page-container application-page">
      <header className="app-page-header">
        <div><p className="eyebrow">Terminology</p><h1>Terminology Search</h1><p>Search AYUSH concepts and inspect their available NAMASTE and ICD-11 TM2 mappings.</p></div>
        <span className="page-emblem" aria-hidden="true"><Search size={24} /></span>
      </header>
      <form className="tool-panel search-panel" onSubmit={search}>
        <label className="field-label" htmlFor="term-search">Clinical term</label>
        <div className="search-row"><div className="input-with-icon"><Search size={18} /><input id="term-search" className="field-input" value={query} onChange={event => setQuery(event.target.value)} placeholder="Try jvaraH, kAsaH, cough…" /></div><button className="button button-primary" disabled={loading || !query.trim()}>{loading ? "Searching…" : "Search"}</button></div>
        <div className="filter-row"><span className="filter-label"><SlidersHorizontal size={15} />Filters</span><label><span>System</span><select className="field-select" value={system} onChange={event => setSystem(event.target.value)}><option value="">All systems</option><option>Ayurveda</option><option>Siddha</option><option>Unani</option></select></label><label><span>Results</span><select className="field-select" value={limit} onChange={event => setLimit(event.target.value)}><option>5</option><option>10</option><option>20</option><option>50</option></select></label></div>
      </form>
      {error && <div className="notice notice-error" role="alert"><AlertCircle size={18} />{error}</div>}
      {searched && !loading && <p className="results-summary">{results.length} result{results.length === 1 ? "" : "s"} for “{query}”</p>}
      <div className="result-list">
        {results.map((result, index) => <article className="result-card" key={`${result.system}-${result.source_term}-${index}`}><div className="result-card-heading"><div><h2>{result.source_term}</h2><p>{result.display_name}</p></div><span className="status-chip">{result.match_method}</span></div><div className="chip-row"><span className="data-chip">{result.system}</span>{result.language && <span className="data-chip">{result.language.toUpperCase()}</span>}<span className={`data-chip ${result.mapping_status === "verified" ? "chip-success" : ""}`}>{result.mapping_status ?? "unknown"}</span></div><dl className="metadata-grid"><div><dt>NAMASTE code</dt><dd>{result.namaste_code ?? "Not supplied"}</dd></div><div><dt>ICD-11 TM2</dt><dd>{result.tm2_code ?? "Unmapped"}</dd></div><div><dt>Relationship</dt><dd>{result.mapping_relationship ?? "Not mapped"}</dd></div><div><dt>TM2 display</dt><dd>{result.tm2_display ?? "Not available"}</dd></div></dl></article>)}
      </div>
      {searched && results.length === 0 && !error && <div className="empty-state"><Search size={28} /><h2>No matching concepts</h2><p>Try a different spelling or remove the system filter.</p></div>}
    </div>
  );
}
