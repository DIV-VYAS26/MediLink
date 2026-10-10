"use client";

import { ArrowRight, ArrowDown, Search, Leaf, ArrowLeftRight, Files } from "lucide-react";
import { useAuth } from "@/components/AuthProvider";
import { canVisit } from "@/lib/permissions";
import Link from "next/link";

export default function Home() {
  const { user, ready } = useAuth();
  if (!ready) return <div className="page-container application-page">Checking your session…</div>;
  if (user) {
    const links = [
      { href: "/profile", label: "Your profile and consent", text: "Account details and patient consent settings." },
      { href: "/history", label: "Clinical history", text: "View the patient records available to your account." },
      { href: "/people", label: user.role === "patient" ? "Your doctor" : "Patient assignments", text: "Your care relationships." },
      { href: "/admin", label: "Accounts and approvals", text: "Approve doctors and manage user accounts." },
      { href: "/search", label: "Terminology search", text: "Find available traditional medicine concepts." },
      { href: "/translate", label: "Translation", text: "Inspect available coding mappings." },
      { href: "/bundle", label: "Clinical bundles", text: "Add clinical records for assigned patients." },
      { href: "/claims", label: "Claims", text: "Inspect claim readiness." },
      { href: "/analytics", label: "Analytics", text: "Inspect aggregate system activity." },
    ];
    return <div className="page-container application-page"><header className="app-page-header"><div><p className="eyebrow">{user.role} workspace</p><h1>Welcome, {user.name}</h1><p>{user.account_status === "pending" ? "Your doctor account is saved and awaiting administrator approval. Clinical access will become available after approval; refresh this page to check." : "Choose a feature available to your account."}</p></div></header><div className="metric-grid">{links.filter(link => canVisit(user, link.href)).map(link => <Link className="tool-panel" key={link.href} href={link.href}><h2>{link.label}</h2><p>{link.text}</p></Link>)}</div></div>;
  }
  return (
    <div className="page-container home-page">
      <section className="hero" aria-labelledby="hero-title">
        <div className="hero-copy">
          <p className="eyebrow"><span className="eyebrow-line" />AYUSH EMR · Terminology Portal</p>
          <h1 id="hero-title">
            Intelligent terminology.<br />
            <span>Connected AYUSH care.</span>
          </h1>
          <p className="hero-description">
            Bridge traditional Indian medical concepts and international healthcare standards.
            A clearer language for Ayurveda, Siddha, and Unani.
          </p>
          <div className="hero-actions">
            <Link href="/search" className="button button-primary">
              <Search size={18} aria-hidden="true" />
              <span>Search Terminology</span>
              <ArrowRight size={17} aria-hidden="true" />
            </Link>
            <Link href="/bundle" className="button button-secondary">
              <span>Process FHIR Bundle</span>
              <ArrowRight size={17} aria-hidden="true" />
            </Link>
          </div>
          <div className="hero-context">
            <span className="context-label">Rooted in traditional medicine</span>
            <span className="traditions">Ayurveda <span aria-hidden="true">/</span> Siddha <span aria-hidden="true">/</span> Unani</span>
          </div>
        </div>

        <figure className="terminology-figure" aria-labelledby="terminology-caption">
          <figcaption id="terminology-caption">
            <span className="eyebrow">Bridging clinical languages</span>
            <span className="figure-caption">Traditional knowledge. Shared standards.</span>
          </figcaption>
          <div className="language-node">
            <span className="node-icon" aria-hidden="true"><Leaf size={22} strokeWidth={1.6} /></span>
            <div><span className="node-label">Traditional terminology</span><span className="node-title">NAMASTE</span></div>
            <span className="node-number" aria-hidden="true">01</span>
          </div>
          <div className="node-connector" aria-hidden="true"><span /><ArrowDown size={16} /></div>
          <div className="language-node language-node-emphasis">
            <span className="node-icon" aria-hidden="true"><ArrowLeftRight size={22} strokeWidth={1.6} /></span>
            <div><span className="node-label">International coding</span><span className="node-title">ICD-11 TM2</span></div>
            <span className="node-number" aria-hidden="true">02</span>
          </div>
          <div className="node-connector" aria-hidden="true"><span /><ArrowDown size={16} /></div>
          <div className="language-node">
            <span className="node-icon" aria-hidden="true"><Files size={22} strokeWidth={1.6} /></span>
            <div><span className="node-label">Healthcare interoperability</span><span className="node-title">FHIR R4</span></div>
            <span className="node-number" aria-hidden="true">03</span>
          </div>
          <p className="figure-note">A common language across systems of care.</p>
        </figure>
      </section>

      <div className="home-baseline">
        <p>Traditional medicine. <span>Modern interoperability.</span></p>
        <span className="baseline-standard">NAMASTE <span aria-hidden="true">·</span> ICD-11 TM2 <span aria-hidden="true">·</span> FHIR R4</span>
      </div>
    </div>
  );
}
