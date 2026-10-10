import type { Principal } from "@/components/AuthProvider";

export function canVisit(user: Principal | null, path: string): boolean {
  if (path === "/") return true;
  if (!user || user.account_status !== "active") return false;
  const roles: Record<string, string[]> = {
    "/profile": ["patient", "doctor", "admin"],
    "/people": ["patient", "doctor", "admin"],
    "/history": ["patient", "doctor", "admin"],
    "/search": ["doctor", "admin"], "/translate": ["doctor", "admin"],
    "/bundle": ["doctor"], "/claims": ["doctor", "admin"],
    "/analytics": ["admin"], "/admin": ["admin"],
  };
  return (roles[path] ?? []).includes(user.role);
}
