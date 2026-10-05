/**
 * api.ts: central API base URL and fetch helper.
 *
 * NEXT_PUBLIC_API_BASE_URL selects the backend. If it is unset the base is empty, so requests go to
 * the same origin (a reverse proxy in front of both apps). There is deliberately NO default pointing
 * at a hosted server: a misconfigured build must fail visibly, not talk to someone's production API.
 */

export const API_BASE = (process.env.NEXT_PUBLIC_API_BASE_URL || "/backend").replace(/\/+$/, "");
const SESSION_KEY = "medilink_api_key";

export function getSessionKey(): string {
  return typeof window === "undefined" ? "" : window.sessionStorage.getItem(SESSION_KEY) ?? "";
}

export function setSessionKey(value: string): void {
  if (typeof window !== "undefined") window.sessionStorage.setItem(SESSION_KEY, value);
}

export function clearSessionKey(): void {
  if (typeof window !== "undefined") window.sessionStorage.removeItem(SESSION_KEY);
}

/** Absolute (or same-origin) URL for an API path such as "/api/history". */
export function apiUrl(path: string): string {
  if (!path.startsWith("/")) {
    throw new Error(`API path must start with '/': ${path}`);
  }
  return `${API_BASE}${path}`;
}

/**
 * fetch() with the API base prepended and JSON headers. Authentication headers are supplied by the
 * caller (see docs/DECISIONS.md D5: how the browser obtains credentials is decided in Phase 8).
 */
export async function apiFetch(path: string, options?: RequestInit): Promise<Response> {
  const key = getSessionKey();
  return fetch(apiUrl(path), {
    ...options,
    headers: {
      "Content-Type": "application/json",
      ...(key ? { Authorization: `Bearer ${key}` } : {}),
      ...options?.headers,
    },
  });
}
