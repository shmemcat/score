import { render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { User } from "./User";
import { ApiError } from "../lib/api";

const mockUseAccount = vi.fn();
const mockFetchUserStats = vi.fn();

vi.mock("../context/AccountContext", () => ({
  useAccount: () => mockUseAccount(),
}));

vi.mock("../lib/api", async () => {
  const actual = await vi.importActual<typeof import("../lib/api")>("../lib/api");
  return {
    ...actual,
    fetchUserStats: (...args: unknown[]) => mockFetchUserStats(...args),
  };
});

describe("User stats error state", () => {
  afterEach(() => {
    vi.clearAllMocks();
  });

  it("clears Loading stats… and shows error banner when fetchUserStats fails", async () => {
    mockUseAccount.mockReturnValue({
      user: { id: "1", username: "Alice", profile_icon: "cat" },
      loading: false,
      accountsAvailable: true,
      login: vi.fn(),
      logout: vi.fn(),
      refresh: vi.fn(),
    });
    mockFetchUserStats.mockRejectedValue(new ApiError("Stats service unavailable.", 503));

    render(<User />);

    await waitFor(() => {
      expect(screen.getByRole("alert").textContent).toContain("Stats service unavailable.");
    });
    expect(screen.queryByText("Loading stats…")).toBeNull();
  });
});
