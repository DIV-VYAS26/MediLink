import { render, screen, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import axe from "axe-core";
import type { Principal } from "./AuthProvider";
let pathname = "/";
let user: Principal | null = null;
vi.mock("next/navigation", () => ({ usePathname: () => pathname }));
vi.mock("./AuthProvider", () => ({ useAuth: () => ({ user, ready: true, signOut: vi.fn() }) }));
import Navbar from "./Navbar";
const principal = (role: Principal["role"]): Principal => ({ sub: "user", name: "Test", role, account_status: "active" });
const links = () => within(screen.getByRole("navigation")).getAllByRole("link").map(a => a.getAttribute("href"));
beforeEach(() => { user = null; pathname = "/"; });
describe("Navbar", () => {
  it("shows only public navigation to visitors", () => { render(<Navbar />); expect(links()).toEqual(["/"]); });
  it("hides clinical editing and translation tools from patients", () => {
    user = principal("patient"); render(<Navbar />);
    expect(links()).toEqual(["/", "/profile", "/people", "/history"]);
  });
  it("shows clinical tools but no administration to approved doctors", () => {
    user = principal("doctor"); pathname = "/translate"; render(<Navbar />);
    expect(links()).toContain("/bundle"); expect(links()).not.toContain("/admin"); expect(links()).not.toContain("/analytics");
    expect(screen.getByRole("link", { name: /translate/i })).toHaveAttribute("aria-current", "page");
    expect(screen.getByRole("link", { name: /history/i })).not.toHaveAttribute("aria-current");
  });
  it("shows account management but no clinical bundle editor to admins", () => {
    user = principal("admin"); render(<Navbar />); expect(links()).toContain("/admin"); expect(links()).not.toContain("/bundle");
  });
  it("hides tools until doctor approval", () => {
    user = { ...principal("doctor"), account_status: "pending" }; render(<Navbar />); expect(links()).toEqual(["/"]);
  });
  it("has no automatically detectable accessibility violations", async () => {
    const { container } = render(<Navbar />);
    const results = await axe.run(container, { rules: { "color-contrast": { enabled: false } } });
    expect(results.violations.map(v => `${v.id}: ${v.help}`)).toEqual([]);
  });
});
