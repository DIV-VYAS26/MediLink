import { Search, ArrowRight } from "lucide-react";
import Link from "next/link";

export default function Home() {
  return (
    <div className="max-w-[1240px] mx-auto px-6 py-12 animate-in fade-in duration-500 slide-in-from-bottom-4">
      <div className="text-center max-w-3xl mx-auto mt-12 mb-16">
        <h1 className="text-4xl md:text-6xl font-extrabold tracking-tight mb-6 text-text-primary">
          Intelligent Terminology for <span className="text-transparent bg-clip-text bg-gradient-to-r from-primary-sage to-primary-mint">AYUSH Systems</span>
        </h1>
        <p className="text-lg text-text-secondary mb-10">
          Seamlessly map traditional Indian medical concepts to international standards like ICD-11-TM2 and SNOMED-CT with AI-powered semantic search.
        </p>
        <div className="flex items-center justify-center gap-4">
          <Link href="/search" className="inline-flex items-center justify-center gap-2 px-6 py-3 rounded-full bg-primary-mint text-white font-semibold text-base shadow-[0_2px_8px_rgba(13,148,136,0.25)] hover:bg-[#0f766e] hover:-translate-y-0.5 hover:shadow-[0_4px_14px_rgba(13,148,136,0.35)] transition-all">
            <Search size={18} />
            <span>Search Terminology</span>
          </Link>
          <Link href="/bundle" className="inline-flex items-center justify-center gap-2 px-6 py-3 rounded-full bg-white text-text-primary border border-border-default font-semibold text-base shadow-sm hover:bg-bg-subtle hover:border-text-subtle hover:-translate-y-0.5 transition-all">
            <span>Process FHIR Bundle</span>
            <ArrowRight size={18} />
          </Link>
        </div>
      </div>
    </div>
  );
}
