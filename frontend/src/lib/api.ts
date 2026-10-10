/** Requests use the same-origin Next.js proxy and server-owned HttpOnly sessions. */
export const API_BASE = (process.env.NEXT_PUBLIC_API_BASE_URL || "/backend").replace(/\/+$/, "");
let csrfToken = "";
export function setCsrfToken(value: string) { csrfToken = value; }

export function apiUrl(path: string): string {
  if (!path.startsWith("/")) throw new Error("API path must start with '/'");
  return `${API_BASE}${path}`;
}

export async function apiFetch(path: string, options?: RequestInit): Promise<Response> {
  const method = (options?.method ?? "GET").toUpperCase();
  const mutation = !["GET", "HEAD", "OPTIONS"].includes(method);
  if (mutation && !csrfToken && !["/api/auth/login", "/api/auth/signup"].includes(path)) {
    const response = await fetch(apiUrl("/api/auth/csrf"), { credentials: "include", cache: "no-store" });
    if (response.ok) csrfToken = (await response.json()).csrf_token;
  }
  const headers = new Headers({ "Content-Type": "application/json", "X-MediLink-Request": "1" });
  new Headers(options?.headers).forEach((value, key) => headers.set(key, value));
  if (mutation && csrfToken) headers.set("X-CSRF-Token", csrfToken);
  const response = await fetch(apiUrl(path), { ...options, credentials: "include", cache: "no-store", headers });
  if (response.status === 401) {
    csrfToken = "";
    if (typeof window !== "undefined") window.dispatchEvent(new Event("medilink-session-expired"));
  }
  return response;
}
