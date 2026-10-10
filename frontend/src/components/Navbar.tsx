"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useState } from "react";
import { Activity, Home, Users, History, Search, ArrowLeftRight, Package, UserRound, LogOut, BarChart3, ReceiptText } from "lucide-react";
import { useAuth } from "@/components/AuthProvider";
import { canVisit } from "@/lib/permissions";
import SignInDialog from "@/components/SignInDialog";

const navLinks = [
  { href: "/", label: "Home", icon: Home },
  { href: "/profile", label: "Profile", icon: UserRound },
  { href: "/admin", label: "Accounts", icon: Users },
  { href: "/people", label: "People", icon: Users },
  { href: "/history", label: "History", icon: History },
  { href: "/search", label: "Terminology", icon: Search },
  { href: "/translate", label: "Translate", icon: ArrowLeftRight },
  { href: "/bundle", label: "FHIR Bundle", icon: Package },
  { href: "/analytics", label: "Analytics", icon: BarChart3 },
  { href: "/claims", label: "Claims", icon: ReceiptText },
];

export default function Navbar() {
  const pathname = usePathname();
  const { user, ready, signOut } = useAuth();
  const [logoutError, setLogoutError] = useState("");
  const [signInOpen, setSignInOpen] = useState(false);

  return (
    <header className="site-header">
      <div className="navbar-inner">
        <Link href="/" className="brand" aria-label="MediLink — AYUSH EMR home">
          <span className="brand-mark" aria-hidden="true">
            <Activity size={23} strokeWidth={2} />
          </span>
          <span className="brand-copy">
            <span className="brand-name">MediLink<span className="brand-dot">.</span></span>
            <span className="brand-description">AYUSH EMR</span>
          </span>
        </Link>

        <nav className="primary-nav" aria-label="Primary">
          {navLinks.filter(link => canVisit(user, link.href)).map(({ href, label, icon: Icon }) => {
            const isActive = pathname === href;
            return (
              <Link
                key={href}
                href={href}
                aria-current={isActive ? "page" : undefined}
                className={`nav-link${isActive ? " nav-link-active text-primary-mint" : ""}`}
              >
                <Icon size={16} strokeWidth={1.8} aria-hidden="true" />
                <span>{label}</span>
              </Link>
            );
          })}
        </nav>

        {user ? (
          <div className="account-actions">
            <span className="account-summary"><strong>{user.name || user.role}</strong><small>{user.role.replace("_", " ")}</small></span>
            <button type="button" className="icon-button" onClick={() => { setLogoutError(""); void signOut().catch(() => setLogoutError("Sign out failed. Please try again.")); }} aria-label="Sign out"><LogOut size={17} /></button>
          </div>
        ) : (
          <button type="button" className="button button-primary sign-in" onClick={() => setSignInOpen(true)} disabled={!ready}>
            <UserRound size={15} aria-hidden="true" />
            <span>{ready ? "Sign In" : "Checking…"}</span>
          </button>
        )}
      </div>
      {logoutError && <p role="alert" className="form-error">{logoutError}</p>}
      <SignInDialog open={signInOpen} onClose={() => setSignInOpen(false)} />
    </header>
  );
}
