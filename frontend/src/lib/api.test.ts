import { afterEach, describe, expect, it, vi } from "vitest";

async function loadApi(base?: string) {
  vi.resetModules();
  if (base === undefined) vi.stubEnv("NEXT_PUBLIC_API_BASE_URL", "");
  else vi.stubEnv("NEXT_PUBLIC_API_BASE_URL", base);
  return import("./api");
}

afterEach(() => {
  vi.unstubAllEnvs();
  vi.restoreAllMocks();
});

describe("api base URL", () => {
  it("uses the same-origin backend proxy when not configured, never a hosted default", async () => {
    const { API_BASE, apiUrl } = await loadApi();
    expect(API_BASE).toBe("/backend");
    expect(apiUrl("/health")).toBe("/backend/health");
    expect(apiUrl("/health")).not.toMatch(/onrender|https?:/);
  });

  it("uses the configured base and trims trailing slashes", async () => {
    const { apiUrl } = await loadApi("https://api.example.in//");
    expect(apiUrl("/api/history")).toBe("https://api.example.in/api/history");
  });

  it("rejects paths without a leading slash", async () => {
    const { apiUrl } = await loadApi("https://api.example.in");
    expect(() => apiUrl("api/history")).toThrow(/must start with '\/'/);
  });
});

describe("apiFetch", () => {
  it("prefixes the base, sends JSON headers and keeps caller headers", async () => {
    const fetchMock = vi.fn().mockResolvedValue(new Response("{}"));
    vi.stubGlobal("fetch", fetchMock);
    const { apiFetch } = await loadApi("https://api.example.in");

    await apiFetch("/$expand?q=kasa", { headers: { Authorization: "Bearer k" }, method: "GET" });

    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe("https://api.example.in/$expand?q=kasa");
    expect(init.headers.get("Content-Type")).toBe("application/json");
    expect(init.headers.get("Authorization")).toBe("Bearer k");
    expect(init.credentials).toBe("include");
    expect(init.method).toBe("GET");
  });

  it("lets a caller override the content type", async () => {
    const fetchMock = vi.fn().mockResolvedValue(new Response("{}"));
    vi.stubGlobal("fetch", fetchMock);
    const { apiFetch } = await loadApi("");
    await apiFetch("/Bundle", { headers: { "Content-Type": "application/fhir+json" } });
    expect(fetchMock.mock.calls[0][1].headers.get("Content-Type")).toBe("application/fhir+json");
  });
});


it("fetches a session-bound CSRF token before a protected mutation", async () => {
  const fetchMock = vi.fn().mockResolvedValueOnce(new Response(JSON.stringify({ csrf_token: "csrf-test" }))).mockResolvedValueOnce(new Response("{}"));
  vi.stubGlobal("fetch", fetchMock);
  const { apiFetch } = await loadApi();
  await apiFetch("/api/history", { method: "POST", body: "{}" });
  expect(fetchMock.mock.calls[0][0]).toBe("/backend/api/auth/csrf");
  expect(fetchMock.mock.calls[1][1].headers.get("X-CSRF-Token")).toBe("csrf-test");
  expect(fetchMock.mock.calls[1][1].credentials).toBe("include");
});
