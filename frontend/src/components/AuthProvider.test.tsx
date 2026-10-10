import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, it, vi } from "vitest";
import { AuthProvider, useAuth } from "./AuthProvider";
import SignInDialog from "./SignInDialog";
const patient = { sub: "patient-123", name: "Saved Patient", email: "patient@example.com", role: "patient", patient_id: "patient-123", account_status: "active", csrf_token: "csrf-test" };
function Workspace() {
  const { user, ready, signOut } = useAuth();
  return <><p>{!ready ? "Checking session" : user ? `${user.name} (${user.role}, ${user.account_status})` : "Signed out"}</p>{user ? <button onClick={() => void signOut()}>Logout</button> : ready && <SignInDialog open onClose={() => undefined} />}</>;
}
afterEach(() => { vi.unstubAllGlobals(); localStorage.clear(); sessionStorage.clear(); });
it("logs in through the backend, uses its identity, and revokes the session on logout", async () => {
  const fetchMock = vi.fn()
    .mockResolvedValueOnce(new Response("{}", { status: 401 }))
    .mockResolvedValueOnce(new Response(JSON.stringify(patient)))
    .mockResolvedValueOnce(new Response(null, { status: 204 }));
  vi.stubGlobal("fetch", fetchMock);
  const user = userEvent.setup();
  render(<AuthProvider><Workspace /></AuthProvider>);
  await screen.findByLabelText("Email address");
  await user.type(screen.getByLabelText("Email address"), "patient@example.com");
  await user.type(screen.getByLabelText("Password"), "Correct-Horse-937!");
  await user.click(screen.getByRole("button", { name: "Sign in", exact: true }));
  expect(await screen.findByText("Saved Patient (patient, active)")).toBeInTheDocument();
  const [url, init] = fetchMock.mock.calls[1];
  expect(url).toContain("/api/auth/login");
  expect(JSON.parse(init.body)).toEqual({ email: "patient@example.com", password: "Correct-Horse-937!", role: "patient" });
  expect(localStorage.getItem("medilink_mock_accounts")).toBeNull();
  expect(sessionStorage.getItem("medilink_api_key")).toBeNull();
  await user.click(screen.getByRole("button", { name: "Logout" }));
  await waitFor(() => expect(screen.getByText("Signed out")).toBeInTheDocument());
  expect(fetchMock.mock.calls[2][1].headers.get("X-CSRF-Token")).toBe("csrf-test");
});
it("restores the server identity instead of trusting a forged browser profile", async () => {
  sessionStorage.setItem("medilink_session_profile", JSON.stringify({ role: "admin" }));
  localStorage.setItem("medilink_mock_accounts", JSON.stringify([{ role: "admin" }]));
  vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(JSON.stringify(patient))));
  render(<AuthProvider><Workspace /></AuthProvider>);
  expect(await screen.findByText("Saved Patient (patient, active)")).toBeInTheDocument();
  expect(sessionStorage.getItem("medilink_session_profile")).toBeNull();
  expect(localStorage.getItem("medilink_mock_accounts")).toBeNull();
});
it("shows a backend duplicate-email error without creating a browser account", async () => {
  vi.stubGlobal("fetch", vi.fn().mockResolvedValueOnce(new Response("{}", { status: 401 })).mockResolvedValueOnce(new Response(JSON.stringify({ detail: { message: "An account with this email already exists. Please sign in." } }), { status: 409 })));
  const user = userEvent.setup();
  render(<AuthProvider><Workspace /></AuthProvider>);
  await screen.findByLabelText("Email address");
  await user.click(screen.getByRole("tab", { name: "Sign up" }));
  await user.type(screen.getByLabelText("Full name"), "Patient");
  await user.type(screen.getByLabelText("Email address"), "patient@example.com");
  await user.type(screen.getByLabelText("Password", { exact: true }), "Correct-Horse-937!");
  await user.type(screen.getByLabelText("Confirm password"), "Correct-Horse-937!");
  await user.click(screen.getByRole("button", { name: "Create account" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("already exists");
  expect(localStorage.getItem("medilink_mock_accounts")).toBeNull();
});
