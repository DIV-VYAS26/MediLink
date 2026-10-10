import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import SignInDialog from "./SignInDialog";

describe("SignInDialog", () => {
  it("offers email login and all three account types without exposing API keys", () => {
    render(<SignInDialog open onClose={vi.fn()} />);

    expect(screen.getByLabelText(/email address/i)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Doctor Clinical workspace/ })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Patient Your health records/ })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Administrator Account management/ })).toBeInTheDocument();
    expect(screen.queryByLabelText(/api key/i)).not.toBeInTheDocument();
  });

  it("switches to the database-backed signup form", async () => {
    const user = userEvent.setup();
    render(<SignInDialog open onClose={vi.fn()} />);

    await user.click(screen.getByRole("tab", { name: /sign up/i }));

    expect(screen.getByLabelText(/full name/i)).toBeInTheDocument();
    expect(screen.getByLabelText(/account type/i)).toBeInTheDocument();
    expect(screen.getByLabelText(/confirm password/i)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /create account/i })).toBeInTheDocument();
    expect(screen.queryByRole("option", { name: "Administrator" })).not.toBeInTheDocument();
  });
});
