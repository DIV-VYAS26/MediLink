import { ArrowRight, ArrowDown, Search, Leaf, ArrowLeftRight, Files } from "lucide-react";
import Link from "next/link";

export default function Home() {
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
