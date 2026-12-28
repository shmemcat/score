import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { Lobby } from "./Lobby";
import { ApiError } from "../lib/api";
import type { LobbyView } from "../types";

const mockFetchLobby = vi.fn();
const mockJoinLobby = vi.fn();
const mockAddOfflinePlayer = vi.fn();
const mockAddRound = vi.fn();
const mockDeleteLastRound = vi.fn();
const mockRemoveColumn = vi.fn();
const mockSetRoundScore = vi.fn();
const mockFinishLobby = vi.fn();
const mockCloseLobby = vi.fn();
const mockUpdateLobbySettings = vi.fn();

let accountState: {
  user: { id: string; username: string; name?: string; profile_icon?: string } | null;
  loading: boolean;
  accountsAvailable: boolean;
  refresh: () => Promise<void>;
  login: () => Promise<void>;
  logout: () => Promise<void>;
} = {
  user: null,
  loading: false,
  accountsAvailable: true,
  refresh: async () => {},
  login: async () => {},
  logout: async () => {},
};

const socketHandlers = new Map<string, (...args: unknown[]) => void>();
const socketEmitMock = vi.fn();

vi.mock("socket.io-client", () => ({
  io: () => ({
    on: (event: string, handler: (...args: unknown[]) => void) => {
      socketHandlers.set(event, handler);
    },
    emit: (...args: unknown[]) => socketEmitMock(...args),
    disconnect: vi.fn(),
  }),
}));

vi.mock("../context/AccountContext", () => ({
  useAccount: () => accountState,
}));

vi.mock("../lib/api", async () => {
  const actual = await vi.importActual<typeof import("../lib/api")>("../lib/api");
  return {
    ...actual,
    fetchLobby: (...args: unknown[]) => mockFetchLobby(...args),
    joinLobby: (...args: unknown[]) => mockJoinLobby(...args),
    addOfflinePlayer: (...args: unknown[]) => mockAddOfflinePlayer(...args),
    addRound: (...args: unknown[]) => mockAddRound(...args),
    deleteLastRound: (...args: unknown[]) => mockDeleteLastRound(...args),
    removeColumn: (...args: unknown[]) => mockRemoveColumn(...args),
    setRoundScore: (...args: unknown[]) => mockSetRoundScore(...args),
    finishLobby: (...args: unknown[]) => mockFinishLobby(...args),
    closeLobby: (...args: unknown[]) => mockCloseLobby(...args),
    updateLobbySettings: (...args: unknown[]) => mockUpdateLobbySettings(...args),
  };
});

function makeLobby(overrides: Partial<LobbyView> = {}): LobbyView {
  return {
    id: "lobby-1",
    code: "1234",
    status: "active",
    closedReason: null,
    preset: "clear_the_deck",
    presetLabel: "Clear the Deck",
    title: "Clear the Deck",
    settings: {
      winDirection: "lowest",
      targetScore: null,
      roundLimit: null,
      startingScore: 0,
      scoringMode: "individual",
      roundLabel: "Round",
      lockedRules: false,
      selfOnlyLock: false,
    },
    revision: 1,
    columns: [
      {
        id: "col-1",
        name: "Alice",
        color: "#c6a6b0",
        members: [{ id: "m-1", name: "Alice", profileIcon: "user", offline: false, isHost: true, isYou: true, signedIn: false }],
        total: 0,
        rank: 1,
        canEdit: true,
      },
      {
        id: "col-2",
        name: "Bob",
        color: "#d2b477",
        members: [{ id: "m-2", name: "Bob", profileIcon: "user", offline: false, isHost: false, isYou: false, signedIn: false }],
        total: 0,
        rank: 1,
        canEdit: true,
      },
    ],
    rounds: [
      { number: 1, scores: {} },
      { number: 2, scores: {} },
    ],
    standings: [],
    winners: [],
    endCondition: { met: false, reason: null },
    claimableSeats: [],
    me: { memberId: "m-1", name: "Alice", isHost: true, columnId: "col-1" },
    activeMemberCount: 2,
    createdAt: "2026-01-01T00:00:00Z",
    updatedAt: "2026-01-01T00:00:00Z",
    finishedAt: null,
    ...overrides,
  };
}

function renderLobby(code = "1234") {
  return render(
    <MemoryRouter initialEntries={[`/lobby/${code}`]}>
      <Routes>
        <Route path="/lobby/:code" element={<Lobby />} />
      </Routes>
    </MemoryRouter>,
  );
}

describe("Lobby regressions", () => {
  beforeEach(() => {
    vi.resetAllMocks();
    socketHandlers.clear();
    localStorage.clear();
    accountState = {
      user: null,
      loading: false,
      accountsAvailable: true,
      refresh: async () => {},
      login: async () => {},
      logout: async () => {},
    };
  });

  afterEach(() => {
    vi.clearAllMocks();
  });

  it("hides Remove last round for non-hosts when selfOnlyLock is enabled", async () => {
    const lockedNonHost = makeLobby({
      settings: { ...makeLobby().settings, selfOnlyLock: true },
      me: { memberId: "m-2", name: "Bob", isHost: false, columnId: "col-2" },
    });
    mockFetchLobby.mockResolvedValue(lockedNonHost);

    renderLobby();
    await screen.findByRole("heading", { name: "Clear the Deck" });
    expect(screen.queryByRole("button", { name: /Remove last round/i })).toBeNull();
  });

  it("sends visibly selected Team 1 as teamId when submitting team-mode Join form untouched", async () => {
    const teamLobby = makeLobby({
      settings: { ...makeLobby().settings, scoringMode: "teams" },
      columns: [
        { id: "team-1", name: "Team 1", color: "#c6a6b0", members: [], total: 0, rank: 1, canEdit: false },
        { id: "team-2", name: "Team 2", color: "#d2b477", members: [], total: 0, rank: 1, canEdit: false },
      ],
      me: null,
    });
    mockFetchLobby.mockResolvedValue(teamLobby);
    mockJoinLobby.mockResolvedValue({
      ...teamLobby,
      revision: 2,
      me: { memberId: "m-3", name: "Sam", isHost: false, columnId: "team-1" },
    });

    renderLobby();
    await screen.findByText("Join this scoresheet");
    fireEvent.change(screen.getByPlaceholderText("Enter your name"), { target: { value: "Sam" } });
    fireEvent.click(screen.getByRole("button", { name: "Join Table" }));

    await waitFor(() => {
      expect(mockJoinLobby).toHaveBeenCalledWith("1234", {
        displayName: "Sam",
        teamId: "team-1",
      });
    });
  });

  it("clears claimSeatId and unblocks Team select when selected claimable seat disappears concurrently", async () => {
    const withSeat = makeLobby({
      settings: { ...makeLobby().settings, scoringMode: "teams" },
      columns: [
        { id: "team-1", name: "Team 1", color: "#c6a6b0", members: [], total: 0, rank: 1, canEdit: false },
        { id: "team-2", name: "Team 2", color: "#d2b477", members: [], total: 0, rank: 1, canEdit: false },
      ],
      claimableSeats: [{ memberId: "seat-1", name: "OfflinePat", columnName: "Team 2" }],
      me: null,
      revision: 1,
    });
    const withoutSeat = {
      ...withSeat,
      claimableSeats: [],
      revision: 2,
    };

    mockFetchLobby.mockResolvedValueOnce(withSeat).mockResolvedValueOnce(withoutSeat);
    mockJoinLobby.mockResolvedValue({
      ...withoutSeat,
      revision: 3,
      me: { memberId: "m-new", name: "Sam", isHost: false, columnId: "team-1" },
    });

    renderLobby();
    await screen.findByText("Join this scoresheet");

    fireEvent.click(screen.getByRole("button", { name: /OfflinePat/i }));
    expect(screen.getByRole("button", { name: "Claim Seat & Join" })).toBeTruthy();
    expect(screen.queryByLabelText("Team")).toBeNull();

    // Another player claims OfflinePat over Socket.IO
    await act(async () => {
      socketHandlers.get("lobby_updated")?.({ revision: 2 });
    });

    await waitFor(() => {
      expect(screen.getByRole("button", { name: "Join Table" })).toBeTruthy();
      expect(screen.getByLabelText("Team")).toBeTruthy();
    });

    fireEvent.change(screen.getByPlaceholderText("Enter your name"), { target: { value: "Sam" } });
    fireEvent.click(screen.getByRole("button", { name: "Join Table" }));

    await waitFor(() => {
      expect(mockJoinLobby).toHaveBeenCalledWith("1234", {
        displayName: "Sam",
        teamId: "team-1",
      });
    });
  });

  it("ignores stale load responses with lower revision and refreshes silently when user resolves", async () => {
    const rev1 = makeLobby({ revision: 1, rounds: [{ number: 1, scores: {} }] });
    const rev2 = makeLobby({
      revision: 2,
      rounds: [{ number: 1, scores: {} }, { number: 2, scores: {} }],
    });
    const rev2WithUser = {
      ...rev2,
      me: { memberId: "m-1", name: "Alice", isHost: true, columnId: "col-1" },
    };

    let resolveStaleLoad!: (value: LobbyView) => void;
    const stalePromise = new Promise<LobbyView>((resolve) => {
      resolveStaleLoad = resolve;
    });

    mockFetchLobby
      .mockResolvedValueOnce(rev1)
      .mockReturnValueOnce(stalePromise)
      .mockResolvedValueOnce(rev2WithUser);
    mockAddRound.mockResolvedValue(rev2);

    const { rerender } = renderLobby();
    await screen.findByRole("heading", { name: "Clear the Deck" });

    // Start a silent refresh that resolves late with rev 1
    await act(async () => {
      socketHandlers.get("lobby_updated")?.({ revision: 2 });
    });

    // Meanwhile a faster mutation advances UI to rev 2 (2 rounds)
    fireEvent.click(screen.getByRole("button", { name: "+ Add Round" }));
    await screen.findByText("R2");

    // Late rev 1 load resolves -> must NOT regress back to 1 round
    await act(async () => {
      resolveStaleLoad(rev1);
      await stalePromise;
    });
    expect(screen.getByText("R2")).toBeTruthy();

    // Open Manage modal, then resolve user in AccountContext -> no loading flash, modal stays open!
    fireEvent.click(screen.getByRole("button", { name: "Manage" }));
    expect(screen.getByRole("dialog", { name: "Manage lobby" })).toBeTruthy();

    accountState = {
      ...accountState,
      user: { id: "1", username: "Alice", profile_icon: "cat" },
    };
    rerender(
      <MemoryRouter initialEntries={["/lobby/1234"]}>
        <Routes>
          <Route path="/lobby/:code" element={<Lobby />} />
        </Routes>
      </MemoryRouter>,
    );

    expect(screen.queryByText("Loading scoresheet…")).toBeNull();
    expect(screen.getByRole("dialog", { name: "Manage lobby" })).toBeTruthy();
  });

  it("shows mutation errors inside open modals and auto-closes modals on remote finish/close", async () => {
    const activeLobby = makeLobby({ revision: 1 });
    const finishedLobby = makeLobby({
      revision: 2,
      status: "finished",
      winners: ["col-1"],
    });

    mockFetchLobby.mockResolvedValueOnce(activeLobby).mockResolvedValueOnce(finishedLobby);
    mockSetRoundScore.mockRejectedValue(new ApiError("Score rejected by server.", 403));
    mockFinishLobby.mockRejectedValue(new ApiError("Could not finish right now.", 500));
    mockUpdateLobbySettings.mockRejectedValue(new ApiError("Settings update failed.", 500));

    renderLobby();
    await screen.findByRole("heading", { name: "Clear the Deck" });

    // 1. Error inside ScoreEntryModal
    fireEvent.click(screen.getByRole("button", { name: /Alice, Round 1/i }));
    const scoreDialog = screen.getByRole("dialog", { name: /Enter score for Alice/i });
    fireEvent.change(within(scoreDialog).getByLabelText("Score value"), { target: { value: "10" } });
    fireEvent.click(within(scoreDialog).getByRole("button", { name: "Save Score" }));
    await waitFor(() => {
      expect(within(scoreDialog).getByRole("alert").textContent).toContain("Score rejected by server.");
    });
    fireEvent.click(within(scoreDialog).getByRole("button", { name: "Cancel" }));

    // 2. Error inside Finish Confirm modal
    fireEvent.click(screen.getByRole("button", { name: "Finish Game" }));
    const finishDialog = screen.getByRole("dialog", { name: "Confirm finishing game" });
    fireEvent.click(within(finishDialog).getByRole("button", { name: "Confirm & Finish" }));
    await waitFor(() => {
      expect(within(finishDialog).getByRole("alert").textContent).toContain("Could not finish right now.");
    });
    fireEvent.click(within(finishDialog).getByRole("button", { name: "Keep Playing" }));

    // 3. Error inside Manage modal, then auto-close on remote finish
    fireEvent.click(screen.getByRole("button", { name: "Manage" }));
    const manageDialog = screen.getByRole("dialog", { name: "Manage lobby" });
    fireEvent.click(within(manageDialog).getByRole("checkbox"));
    await waitFor(() => {
      expect(within(manageDialog).getByRole("alert").textContent).toContain("Settings update failed.");
    });

    // Remote finish arrives via Socket.IO -> Manage modal auto-closes!
    await act(async () => {
      socketHandlers.get("lobby_updated")?.({ revision: 2 });
    });
    await waitFor(() => {
      expect(screen.queryByRole("dialog", { name: "Manage lobby" })).toBeNull();
      expect(screen.getByText("Game Complete")).toBeTruthy();
    });
  });

  it("clears loading state even when Socket.IO connect triggers load(true) while initial load(false) is in flight", async () => {
    const rev1 = makeLobby({ revision: 1 });
    const rev2 = makeLobby({ revision: 2 });

    let resolveInitial!: (value: LobbyView) => void;
    let resolveSilent!: (value: LobbyView) => void;
    const initialPromise = new Promise<LobbyView>((resolve) => {
      resolveInitial = resolve;
    });
    const silentPromise = new Promise<LobbyView>((resolve) => {
      resolveSilent = resolve;
    });

    mockFetchLobby
      .mockReturnValueOnce(initialPromise)
      .mockReturnValueOnce(silentPromise);

    socketEmitMock.mockImplementation((event: string, _payload: unknown, ack?: (res: { ok: boolean; revision: number }) => void) => {
      if (event === "subscribe" && ack) {
        ack({ ok: true, revision: 2 });
      }
    });

    renderLobby();
    expect(screen.getByText("Loading scoresheet…")).toBeTruthy();

    // Socket connects and triggers silent load(true) before initial load(false) completes
    await act(async () => {
      socketHandlers.get("connect")?.();
    });
    expect(mockFetchLobby).toHaveBeenCalledTimes(2);

    // Initial load(false) resolves first, then silent load(true) resolves
    await act(async () => {
      resolveInitial(rev1);
      await initialPromise;
    });
    await act(async () => {
      resolveSilent(rev2);
      await silentPromise;
    });

    await screen.findByRole("heading", { name: "Clear the Deck" });
    expect(screen.queryByText("Loading scoresheet…")).toBeNull();
  });

  it("ignores stale failed initial load(false) when a newer silent load(true) has already applied", async () => {
    const rev2 = makeLobby({ revision: 2 });

    let rejectInitial!: (reason?: unknown) => void;
    let resolveSilent!: (value: LobbyView) => void;
    const initialPromise = new Promise<LobbyView>((_resolve, reject) => {
      rejectInitial = reject;
    });
    const silentPromise = new Promise<LobbyView>((resolve) => {
      resolveSilent = resolve;
    });

    mockFetchLobby
      .mockReturnValueOnce(initialPromise)
      .mockReturnValueOnce(silentPromise);

    socketEmitMock.mockImplementation((event: string, _payload: unknown, ack?: (res: { ok: boolean; revision: number }) => void) => {
      if (event === "subscribe" && ack) {
        ack({ ok: true, revision: 2 });
      }
    });

    renderLobby();
    expect(screen.getByText("Loading scoresheet…")).toBeTruthy();

    // Socket connects and triggers silent load(true) before initial load(false) settles
    await act(async () => {
      socketHandlers.get("connect")?.();
    });
    expect(mockFetchLobby).toHaveBeenCalledTimes(2);

    // Newer silent load(true) resolves first and renders the lobby
    await act(async () => {
      resolveSilent(rev2);
      await silentPromise;
    });
    await screen.findByRole("heading", { name: "Clear the Deck" });
    expect(screen.queryByText("Loading scoresheet…")).toBeNull();

    // Older initial load(false) then rejects -> must NOT overwrite the loaded lobby with loadError
    await act(async () => {
      rejectInitial(new ApiError("Temporary fetch failure", 503));
      await initialPromise.catch(() => {});
    });

    expect(screen.queryByRole("heading", { name: "Scoresheet not found" })).toBeNull();
    expect(screen.getByRole("heading", { name: "Clear the Deck" })).toBeTruthy();
  });

  it("submits visibly selected first team when adding an offline player after the previously selected team is removed", async () => {
    const team1 = {
      id: "team-1",
      name: "Team 1",
      color: "#c6a6b0",
      members: [
        { id: "m-1", name: "Alice", profileIcon: "user", offline: false, isHost: true, isYou: true, signedIn: false },
      ],
      total: 0,
      rank: 1,
      canEdit: true,
    };
    const team2 = {
      id: "team-2",
      name: "Team 2",
      color: "#d2b477",
      members: [],
      total: 0,
      rank: 1,
      canEdit: true,
    };
    const team3 = {
      id: "team-3",
      name: "Team 3",
      color: "#8eb29f",
      members: [],
      total: 0,
      rank: 1,
      canEdit: true,
    };

    const initialLobby = makeLobby({
      revision: 1,
      settings: { ...makeLobby().settings, scoringMode: "teams" },
      columns: [team1, team2, team3],
      me: { memberId: "m-1", name: "Alice", isHost: true, columnId: "team-1" },
    });
    const afterRemoveTeam3 = makeLobby({
      revision: 2,
      settings: { ...makeLobby().settings, scoringMode: "teams" },
      columns: [team1, team2],
      me: { memberId: "m-1", name: "Alice", isHost: true, columnId: "team-1" },
    });
    const afterAddOffline = makeLobby({
      revision: 3,
      settings: { ...makeLobby().settings, scoringMode: "teams" },
      columns: [
        {
          ...team1,
          members: [
            ...team1.members,
            { id: "m-2", name: "GuestPat", profileIcon: "user", offline: true, isHost: false, isYou: false, signedIn: false },
          ],
        },
        team2,
      ],
      me: { memberId: "m-1", name: "Alice", isHost: true, columnId: "team-1" },
    });

    mockFetchLobby.mockResolvedValueOnce(initialLobby);
    mockRemoveColumn.mockResolvedValueOnce(afterRemoveTeam3);
    mockAddOfflinePlayer.mockResolvedValueOnce(afterAddOffline);

    renderLobby();
    await screen.findByRole("heading", { name: "Clear the Deck" });

    fireEvent.click(screen.getByRole("button", { name: "Manage" }));
    const manageDialog = screen.getByRole("dialog", { name: "Manage lobby" });

    // Select Team 3 in the offline player team dropdown
    const teamSelect = within(manageDialog).getByLabelText("Select team for offline player") as HTMLSelectElement;
    fireEvent.change(teamSelect, { target: { value: "team-3" } });
    expect(teamSelect.value).toBe("team-3");

    // Remove Team 3 in the same Manage modal (Remove buttons exist for Team 2 and Team 3)
    const removeButtons = within(manageDialog).getAllByRole("button", { name: "Remove" });
    fireEvent.click(removeButtons[1]);

    await waitFor(() => {
      expect(mockRemoveColumn).toHaveBeenCalledWith("1234", "team-3", 1);
      expect(within(manageDialog).getAllByRole("button", { name: "Remove" })).toHaveLength(1);
    });

    // Dropdown falls back cleanly to Team 1 and submits Team 1
    expect(teamSelect.value).toBe("team-1");

    fireEvent.change(within(manageDialog).getByPlaceholderText("Player name"), {
      target: { value: "GuestPat" },
    });
    fireEvent.click(within(manageDialog).getByRole("button", { name: "Add" }));

    await waitFor(() => {
      expect(mockAddOfflinePlayer).toHaveBeenCalledWith("1234", "GuestPat", "team-1");
    });
  });

  it("hides Finish Game buttons and Manage team reassignment select for non-hosts when selfOnlyLock is enabled", async () => {
    const lockedTeamNonHost = makeLobby({
      revision: 4,
      settings: {
        ...makeLobby().settings,
        scoringMode: "teams",
        selfOnlyLock: true,
      },
      endCondition: { met: true, reason: "Target score reached." },
      columns: [
        {
          id: "team-us",
          name: "Us",
          color: "#c6a6b0",
          members: [
            { id: "m-1", name: "Alice", profileIcon: "user", offline: false, isHost: true, isYou: false, signedIn: false },
          ],
          total: 100,
          rank: 1,
          canEdit: false,
        },
        {
          id: "team-them",
          name: "Them",
          color: "#d2b477",
          members: [
            { id: "m-2", name: "Bob", profileIcon: "user", offline: false, isHost: false, isYou: true, signedIn: false },
          ],
          total: 80,
          rank: 2,
          canEdit: true,
        },
      ],
      me: { memberId: "m-2", name: "Bob", isHost: false, columnId: "team-them" },
    });
    mockFetchLobby.mockResolvedValue(lockedTeamNonHost);

    renderLobby();
    await screen.findByRole("heading", { name: "Clear the Deck" });

    // Grid view & end-condition banner: no Finish Game buttons for non-host
    expect(screen.queryByRole("button", { name: "Finish Game" })).toBeNull();

    // Cards view: also no Finish Game button
    fireEvent.click(screen.getByRole("button", { name: "Cards" }));
    expect(screen.queryByRole("button", { name: "Finish Game" })).toBeNull();

    // Manage modal: team reassignment dropdown is hidden for non-host when selfOnlyLock is enabled
    fireEvent.click(screen.getByRole("button", { name: "Manage" }));
    const manageDialog = screen.getByRole("dialog", { name: "Manage lobby" });
    expect(within(manageDialog).queryByLabelText("Move Bob to team")).toBeNull();
  });

  it("passes expectedRevision on structural mutations and refreshes on 409 STALE_REVISION", async () => {
    const rev5 = makeLobby({
      revision: 5,
      rounds: [
        { number: 1, scores: { "col-1": { value: 10 } } },
        { number: 2, scores: { "col-1": { value: 20 } } },
        { number: 3, scores: {} },
      ],
    });
    const rev6AfterRemoteDelete = makeLobby({
      revision: 6,
      rounds: [
        { number: 1, scores: { "col-1": { value: 10 } } },
        { number: 2, scores: { "col-1": { value: 20 } } },
      ],
    });
    const rev7AfterAdd = makeLobby({
      revision: 7,
      rounds: [
        { number: 1, scores: { "col-1": { value: 10 } } },
        { number: 2, scores: { "col-1": { value: 20 } } },
        { number: 3, scores: {} },
      ],
    });
    const rev8Finished = makeLobby({
      revision: 8,
      status: "finished",
      winners: ["col-1"],
    });

    mockFetchLobby.mockResolvedValue(rev5);
    mockDeleteLastRound.mockRejectedValueOnce(
      new ApiError("Scoresheet was updated by someone else. Refreshing.", 409, "STALE_REVISION", rev6AfterRemoteDelete),
    );
    mockAddRound.mockResolvedValueOnce(rev7AfterAdd);
    mockCloseLobby.mockRejectedValueOnce(new ApiError("Close canceled", 409));
    mockFinishLobby.mockResolvedValueOnce(rev8Finished);

    renderLobby();
    await screen.findByText("R3");

    // Stale deleteLastRound sends revision 5, receives 409 + fresh rev 6 LobbyView (R2 intact, R3 gone)
    fireEvent.click(screen.getByRole("button", { name: /Remove last round/i }));
    await waitFor(() => {
      expect(mockDeleteLastRound).toHaveBeenCalledWith("1234", 5);
      expect(screen.queryByText("R3")).toBeNull();
      expect(screen.getByText("R2")).toBeTruthy();
    });

    // Next addRound sends updated revision 6
    fireEvent.click(screen.getByRole("button", { name: "+ Add Round" }));
    await waitFor(() => {
      expect(mockAddRound).toHaveBeenCalledWith("1234", 6);
      expect(screen.getByText("R3")).toBeTruthy();
    });

    // Close Lobby in Manage sends revision 7
    fireEvent.click(screen.getByRole("button", { name: "Manage" }));
    const manageDialog = screen.getByRole("dialog", { name: "Manage lobby" });
    fireEvent.click(within(manageDialog).getByRole("button", { name: "Close Lobby" }));
    await waitFor(() => {
      expect(mockCloseLobby).toHaveBeenCalledWith("1234", 7);
    });
    fireEvent.click(within(manageDialog).getByRole("button", { name: "Close manage dialog" }));

    // Confirm & Finish sends revision 7
    fireEvent.click(screen.getByRole("button", { name: "Finish Game" }));
    const finishDialog = screen.getByRole("dialog", { name: "Confirm finishing game" });
    fireEvent.click(within(finishDialog).getByRole("button", { name: "Confirm & Finish" }));
    await waitFor(() => {
      expect(mockFinishLobby).toHaveBeenCalledWith("1234", 7);
      expect(screen.getByText("Game Complete")).toBeTruthy();
    });
  });
});
