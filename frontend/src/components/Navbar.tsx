"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { Activity, Home, Users, History, Search, ArrowLeftRight, Package, Key } from "lucide-react";

export default function Navbar() {
  const pathname = usePathname();

  const navLinks = [
    { href: "/", label: "Home", icon: Home },
    { href: "/people", label: "People", icon: Users },
    { href: "/history", label: "History", icon: History },
    { href: "/search", label: "Terminology", icon: Search },
    { href: "/translate", label: "Translate", icon: ArrowLeftRight },
    { href: "/bundle", label: "FHIR Bundle", icon: Package },
  ];

  return (
    <nav className="sticky top-0 z-50 bg-white/88 backdrop-blur-md border-b border-border-default px-8 h-[70px] flex items-center gap-5 transition-all">
      <Link href="/" className="flex items-center gap-3 mr-auto group">
        <div className="w-[38px] h-[38px] bg-gradient-to-br from-primary-sage to-primary-mint rounded-md flex items-center justify-center text-white shrink-0 shadow-[0_4px_10px_rgba(13,148,136,0.25)] transition-transform group-hover:scale-105">
          <Activity size={20} strokeWidth={2.5} />
        </div>
        <div className="flex flex-col leading-tight">
          <span className="text-[1.05rem] font-bold text-text-primary tracking-tight">AYUSH EMR</span>
          <span className="text-[0.68rem] font-semibold text-primary-mint uppercase tracking-wider">Terminology Portal</span>
        </div>
      </Link>

      <div className="flex items-center gap-1 bg-bg-subtle p-1 rounded-full border border-border-subtle">
        {navLinks.map((link) => {
          const isActive = pathname === link.href;
          const Icon = link.icon;
          return (
            <Link
              key={link.href}
              href={link.href}
              className={`flex items-center gap-2 px-4 py-2 rounded-full text-[0.88rem] transition-all whitespace-nowrap ${
                isActive 
                  ? "bg-bg-surface text-primary-mint shadow-sm font-bold" 
                  : "text-text-secondary font-semibold hover:text-text-primary hover:bg-white/70"
              }`}
            >
              <Icon size={16} strokeWidth={2} />
              <span>{link.label}</span>
            </Link>
          );
        })}
      </div>

      <div className="flex items-center gap-3 ml-auto">
        <button className="inline-flex items-center justify-center gap-2 px-4 py-2 rounded-full bg-primary-mint text-white font-semibold text-[0.9rem] shadow-[0_2px_8px_rgba(13,148,136,0.25)] hover:bg-[#0f766e] hover:shadow-[0_4px_14px_rgba(13,148,136,0.35)] transition-all">
          <Key size={14} />
          <span>Sign In</span>
        </button>
      </div>
    </nav>
  );
}
