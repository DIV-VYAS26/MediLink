import { render, screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import axe from "axe-core";

let pathname = "/";
vi.mock("next/navigation", () => ({ usePathname: () => pathname }));

import Navbar from "./Navbar";

describe("Navbar", () => {
  it("links to every section of the app", () => {
    render(<Navbar />);
    const nav = screen.getByRole("navigation");
    const hrefs = within(nav)
      .getAllByRole("link")
      .map((a) => a.getAttribute("href"));
    expect(hrefs).toEqual(expect.arrayContaining(["/", "/people", "/history", "/search", "/translate", "/bundle"]));
  });

  it("highlights the current page only", () => {
    pathname = "/translate";
    render(<Navbar />);
    const translate = screen.getByRole("link", { name: /translate/i });
    const history = screen.getByRole("link", { name: /history/i });
    expect(translate.className).toContain("text-primary-mint");
    expect(history.className).not.toContain("text-primary-mint font-bold");
  });

  it("has no automatically detectable accessibility violations", async () => {
    pathname = "/";
    const { container } = render(<Navbar />);
    // colour contrast needs real layout and styles, which jsdom does not provide: checked in Phase 8 in a browser
    const results = await axe.run(container, { rules: { "color-contrast": { enabled: false } } });
    expect(results.violations.map((v) => `${v.id}: ${v.help}`)).toEqual([]);
  });
});
