"use client";
import { usePathname } from "next/navigation";
import { useState } from "react";
import { useAuth } from "./AuthProvider";
import SignInDialog from "./SignInDialog";
import { canVisit } from "@/lib/permissions";
import Link from "next/link";

export default function AccessGate({ children }: { children: React.ReactNode }) {
  const { user, ready } = useAuth();
  const path = usePathname();
  const [open, setOpen] = useState(false);
  if (path === "/") return children;
  if (!ready) return <div className="page-container application-page">Checking your session…</div>;
  if (!user) return <div className="page-container application-page auth-required"><h1>Sign in to continue</h1><p>Your workspace is available after you sign in.</p><button className="button button-primary" onClick={() => setOpen(true)}>Sign in</button><SignInDialog open={open} onClose={() => setOpen(false)} /></div>;
  if (user.account_status === "pending") return <div className="page-container application-page auth-required"><h1>Doctor approval pending</h1><p>Your account has been saved. An administrator must approve it before you can access clinical tools.</p></div>;
  if (!canVisit(user, path)) return <div className="page-container application-page auth-required"><h1>Access restricted</h1><p>This feature is not available for your account.</p><Link href="/" className="button button-primary">Return to your workspace</Link></div>;
  return children;
}
