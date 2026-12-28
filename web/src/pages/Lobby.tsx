import React, { useCallback, useEffect, useRef, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { io, type Socket } from "socket.io-client";
import { ProfileIcon } from "../components/ProfileIcon";
import { ScoreEntryModal } from "../components/ScoreEntryModal";
import { useAccount } from "../context/AccountContext";
import {
  ApiError,
  addOfflinePlayer,
  addRound,
  addTeam,
  adjustScore,
  assignMemberTeam,
  closeLobby,
  deleteLastRound,
  fetchLobby,
  finishLobby,
  joinLobby,
  leaveLobby,
  removeColumn,
  renameColumn,
  setRoundScore,
  shootMoon,
  updateLobbySettings,
} from "../lib/api";
import { getSavedDisplayName, saveDisplayName } from "../lib/guest";
import type { ColumnView, LobbyView, RoundScoreEntry } from "../types";

type ViewMode = "grid" | "cards";

function rankBadge(rank: number): string {
  if (rank === 1) return "1st";
  if (rank === 2) return "2nd";
  if (rank === 3) return "3rd";
  return `${rank}th`;
}

export function Lobby() {
  const { code = "" } = useParams<{ code: string }>();
  const navigate = useNavigate();
  const { user, loading: accountLoading } = useAccount();

  const [lobby, setLobby] = useState<LobbyView | null>(null);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const [viewMode, setViewMode] = useState<ViewMode>("grid");
  const [copiedCode, setCopiedCode] = useState(false);
  const [connected, setConnected] = useState(false);

  // Join prompt state
  const [joinName, setJoinName] = useState(() => getSavedDisplayName());
  const [selectedTeamId, setSelectedTeamId] = useState<string>("");
  const [claimSeatId, setClaimSeatId] = useState<string>("");

  // Active score entry modal
  const [editingCell, setEditingCell] = useState<{
    roundNumber: number;
    column: ColumnView;
    existing?: RoundScoreEntry;
  } | null>(null);

  // Manage drawer & confirm dialogs
  const [manageOpen, setManageOpen] = useState(false);
  const [finishConfirmOpen, setFinishConfirmOpen] = useState(false);
  const [newOfflineName, setNewOfflineName] = useState("");
  const [newOfflineTeamId, setNewOfflineTeamId] = useState("");
  const [newTeamName, setNewTeamName] = useState("");
  const [renamingColId, setRenamingColId] = useState<string | null>(null);
  const [renameDraft, setRenameDraft] = useState("");

  const codeRef = useRef<string>(code);
  codeRef.current = code;
  const lobbyIdRef = useRef<string | null>(null);
  const loadedCodeRef = useRef<string | null>(null);
  const loadSeqRef = useRef<number>(0);
  const nonSilentSeqRef = useRef<number>(0);
  const appliedLoadSeqRef = useRef<number>(0);
  const revisionRef = useRef<number>(0);
  const sheetScrollRef = useRef<HTMLDivElement | null>(null);
  const prevRoundCountRef = useRef<number>(0);

  const load = useCallback(
    async (silent = false) => {
      if (!code) return;
      const requestCode = code;
      const seq = ++loadSeqRef.current;
      const nonSilentSeq = silent ? nonSilentSeqRef.current : ++nonSilentSeqRef.current;
      if (!silent) setLoading(true);
      try {
        const data = await fetchLobby(requestCode);
        if (codeRef.current !== requestCode) return;
        if (seq < appliedLoadSeqRef.current) return;
        if (lobbyIdRef.current === data.id && data.revision < revisionRef.current) {
          return;
        }
        appliedLoadSeqRef.current = seq;
        lobbyIdRef.current = data.id;
        loadedCodeRef.current = requestCode;
        revisionRef.current = data.revision;
        setLobby(data);
        setLoadError(null);
        setLoading(false);
      } catch (err) {
        if (codeRef.current !== requestCode) return;
        if (seq < appliedLoadSeqRef.current) return;
        if (!silent && nonSilentSeq === nonSilentSeqRef.current) {
          setLoadError(
            err instanceof ApiError ? err.message : "Could not load this scoresheet.",
          );
        }
      } finally {
        if (!silent && nonSilentSeq === nonSilentSeqRef.current) {
          setLoading(false);
        }
      }
    },
    [code],
  );

  useEffect(() => {
    if (loadedCodeRef.current === code) {
      void load(true);
    } else {
      lobbyIdRef.current = null;
      revisionRef.current = 0;
      appliedLoadSeqRef.current = 0;
      void load(false);
    }
  }, [code, load, user]);

  // Clear stale claimable seat selection if another player claims or removes it concurrently
  useEffect(() => {
    if (
      claimSeatId &&
      (!lobby || !lobby.claimableSeats.some((seat) => seat.memberId === claimSeatId))
    ) {
      setClaimSeatId("");
    }
  }, [claimSeatId, lobby]);

  // Auto-close active edit/manage/finish modals if lobby transitions to finished or closed
  useEffect(() => {
    if (lobby && lobby.status !== "active") {
      setEditingCell(null);
      setManageOpen(false);
      setFinishConfirmOpen(false);
    } else if (lobby && lobby.settings.selfOnlyLock && !lobby.me?.isHost) {
      setFinishConfirmOpen(false);
    }
  }, [lobby?.status, lobby?.settings.selfOnlyLock, lobby?.me?.isHost]);

  // Keep newest round scrolled into view when rounds are added
  useEffect(() => {
    const count = lobby?.rounds.length ?? 0;
    if (count > prevRoundCountRef.current && sheetScrollRef.current) {
      sheetScrollRef.current.scrollLeft = sheetScrollRef.current.scrollWidth;
    }
    prevRoundCountRef.current = count;
  }, [lobby?.rounds.length]);

  // Real-time Socket.IO subscription
  useEffect(() => {
    if (!code) return;
    let socket: Socket | null = null;
    try {
      socket = io("/score", {
        path: "/score/socket.io",
        transports: ["websocket", "polling"],
        withCredentials: true,
      });
      socket.on("connect", () => {
        setConnected(true);
        socket?.emit("subscribe", { code }, (ack?: { ok?: boolean; revision?: number }) => {
          if (ack?.revision && ack.revision > revisionRef.current) {
            void load(true);
          }
        });
      });
      socket.on("disconnect", () => {
        setConnected(false);
      });
      socket.on("lobby_updated", (payload: { revision?: number }) => {
        if (!payload?.revision || payload.revision > revisionRef.current) {
          void load(true);
        }
      });
    } catch {
      // Fallback gracefully if Socket.IO isn't available in test environment
    }
    const handleVisible = () => {
      if (document.visibilityState === "visible") {
        void load(true);
      }
    };
    document.addEventListener("visibilitychange", handleVisible);
    return () => {
      document.removeEventListener("visibilitychange", handleVisible);
      if (socket) {
        socket.disconnect();
      }
    };
  }, [code, load]);

  async function runMutation(
    fn: () => Promise<LobbyView>,
    onDone?: (next: LobbyView) => void,
  ): Promise<string | null> {
    setActionError(null);
    setBusy(true);
    try {
      const next = await fn();
      if (lobbyIdRef.current !== next.id || next.revision >= revisionRef.current) {
        lobbyIdRef.current = next.id;
        revisionRef.current = next.revision;
        setLobby(next);
      }
      onDone?.(next);
      return null;
    } catch (err) {
      if (err instanceof ApiError && err.lobby) {
        if (lobbyIdRef.current !== err.lobby.id || err.lobby.revision >= revisionRef.current) {
          lobbyIdRef.current = err.lobby.id;
          revisionRef.current = err.lobby.revision;
          setLobby(err.lobby);
        }
      }
      const message =
        err instanceof ApiError ? err.message : "Action failed. Please try again.";
      setActionError(message);
      return message;
    } finally {
      setBusy(false);
    }
  }

  async function handleJoin(e: React.FormEvent) {
    e.preventDefault();
    if (!lobby) return;
    const effectiveName = user ? user.name || user.username || "" : joinName.trim();
    if (!user && !effectiveName) {
      setActionError("Enter your name to join this scoresheet.");
      return;
    }
    if (!user) saveDisplayName(effectiveName);

    const activeClaimSeatId =
      claimSeatId && lobby.claimableSeats.some((seat) => seat.memberId === claimSeatId)
        ? claimSeatId
        : "";
    const effectiveTeamId = lobby.columns.some((col) => col.id === selectedTeamId)
      ? selectedTeamId
      : lobby.columns[0]?.id || "";

    const body: Record<string, unknown> = {
      ...(user ? {} : { displayName: effectiveName }),
    };
    if (activeClaimSeatId) {
      body.claimMemberId = activeClaimSeatId;
    } else if (lobby.settings.scoringMode === "teams" && effectiveTeamId) {
      body.teamId = effectiveTeamId;
    }
    await runMutation(() => joinLobby(lobby.code, body), () => {
      setClaimSeatId("");
    });
  }

  async function handleCopyCode() {
    if (!lobby) return;
    try {
      await navigator.clipboard.writeText(lobby.code);
      setCopiedCode(true);
      window.setTimeout(() => setCopiedCode(false), 1800);
    } catch {
      // Ignore clipboard failures
    }
  }

  if (loading) {
    return (
      <div className="state-card">
        <p className="muted-text">Loading scoresheet…</p>
      </div>
    );
  }

  if (loadError || !lobby) {
    return (
      <div className="state-card">
        <h1>Scoresheet not found</h1>
        <p className="muted-text">{loadError || "Check the 4-digit code and try again."}</p>
        <Link className="btn btn-primary" to="/">
          Back to Home
        </Link>
      </div>
    );
  }

  const isActive = lobby.status === "active";
  const isFinished = lobby.status === "finished";
  const isClosed = lobby.status === "closed";
  const isHost = Boolean(lobby.me?.isHost);
  const canAddRound =
    isActive &&
    Boolean(lobby.me) &&
    (lobby.settings.roundLimit === null || lobby.rounds.length < lobby.settings.roundLimit);

  const activeRound = lobby.rounds[lobby.rounds.length - 1];
  const sortedColumns = [...lobby.columns].sort((a, b) => a.rank - b.rank);
  const winnerColumns = lobby.columns.filter((c) => lobby.winners.includes(c.id));
  const activeClaimSeatId =
    claimSeatId && lobby.claimableSeats.some((seat) => seat.memberId === claimSeatId)
      ? claimSeatId
      : "";
  const effectiveTeamId = lobby.columns.some((col) => col.id === selectedTeamId)
    ? selectedTeamId
    : lobby.columns[0]?.id || "";
  const effectiveOfflineTeamId = lobby.columns.some((c) => c.id === newOfflineTeamId)
    ? newOfflineTeamId
    : lobby.columns[0]?.id || "";
  const hasOpenModal = Boolean(editingCell || manageOpen || finishConfirmOpen);

  return (
    <div className="lobby-page">
      <div className="lobby-header-bar">
        <div className="lobby-title-group">
          <div className="lobby-badges">
            <span className="preset-tag">{lobby.presetLabel}</span>
            {lobby.settings.targetScore !== null ? (
              <span className="meta-pill">
                Target {lobby.settings.targetScore.toLocaleString()}
              </span>
            ) : null}
            {lobby.settings.roundLimit !== null ? (
              <span className="meta-pill">
                {lobby.rounds.length} / {lobby.settings.roundLimit} {lobby.settings.roundLabel}s
              </span>
            ) : null}
            <span className="meta-pill">
              {lobby.settings.winDirection === "lowest" ? "Lowest wins" : "Highest wins"}
            </span>
          </div>
          <h1>{lobby.title}</h1>
        </div>

        <div className="lobby-header-actions">
          <button
            type="button"
            className="code-copy-pill"
            onClick={handleCopyCode}
            title="Copy 4-digit join code"
          >
            <span className={`live-dot${connected ? " is-live" : ""}`} aria-hidden="true" />
            <span className="code-label">Code</span>
            <strong>{lobby.code}</strong>
            <span className="copy-hint">{copiedCode ? "Copied" : "Copy"}</span>
          </button>

          {!isClosed ? (
            <div className="segmented view-toggle" role="group" aria-label="Scoresheet layout">
              <button
                type="button"
                className={viewMode === "grid" ? "is-active" : ""}
                onClick={() => setViewMode("grid")}
              >
                Grid
              </button>
              <button
                type="button"
                className={viewMode === "cards" ? "is-active" : ""}
                onClick={() => setViewMode("cards")}
              >
                Cards
              </button>
            </div>
          ) : null}

          {isActive && lobby.me ? (
            <button
              type="button"
              className="btn btn-ghost btn-sm"
              onClick={() => {
                setActionError(null);
                setManageOpen(true);
              }}
            >
              Manage
            </button>
          ) : null}
        </div>
      </div>

      {actionError && !hasOpenModal ? (
        <div className="alert-banner alert-error" role="alert">
          <span>{actionError}</span>
          <button type="button" onClick={() => setActionError(null)} aria-label="Dismiss error">
            ✕
          </button>
        </div>
      ) : null}

      {isClosed ? (
        <div className="state-card">
          <h2>Scoresheet Closed</h2>
          <p className="muted-text">
            {lobby.closedReason === "all_left"
              ? "Everyone has left this lobby."
              : "This lobby was closed by the host."}
          </p>
          <Link className="btn btn-primary" to="/">
            Back to Home
          </Link>
        </div>
      ) : null}

      {/* Join prompt for visitors entering via 4-digit code */}
      {isActive && !lobby.me && !accountLoading ? (
        <form className="join-banner-card" onSubmit={handleJoin}>
          <div className="join-banner-head">
            <h2>Join this scoresheet</h2>
            <p className="muted-text">
              {lobby.claimableSeats.length > 0
                ? "Claim your name below or join as a new player to start entering scores."
                : "Enter your name to join the table and enter scores."}
            </p>
          </div>

          {lobby.claimableSeats.length > 0 ? (
            <div className="claim-seats-block">
              <span className="field-label">Claim an existing table seat</span>
              <div className="claim-chips">
                <button
                  type="button"
                  className={`claim-chip${claimSeatId === "" ? " is-selected" : ""}`}
                  onClick={() => setClaimSeatId("")}
                >
                  + Join as new player
                </button>
                {lobby.claimableSeats.map((seat) => (
                  <button
                    key={seat.memberId}
                    type="button"
                    className={`claim-chip${claimSeatId === seat.memberId ? " is-selected" : ""}`}
                    onClick={() => {
                      setClaimSeatId(seat.memberId);
                      if (!user && !joinName.trim()) setJoinName(seat.name);
                    }}
                  >
                    {seat.name}
                    {lobby.settings.scoringMode === "teams" ? ` (${seat.columnName})` : ""}
                  </button>
                ))}
              </div>
            </div>
          ) : null}

          <div className="join-banner-fields">
            {!user ? (
              <label className="field">
                <span>Your name</span>
                <input
                  type="text"
                  maxLength={32}
                  value={joinName}
                  onChange={(e) => setJoinName(e.target.value)}
                  placeholder="Enter your name"
                  required
                />
              </label>
            ) : (
              <div className="signed-in-join-pill">
                <ProfileIcon icon={user.profile_icon} size={18} />
                <span>
                  Joining as <strong>{user.name || user.username}</strong>
                </span>
              </div>
            )}

            {lobby.settings.scoringMode === "teams" && !activeClaimSeatId ? (
              <label className="field">
                <span>Team</span>
                <select
                  value={effectiveTeamId}
                  onChange={(e) => setSelectedTeamId(e.target.value)}
                >
                  {lobby.columns.map((col) => (
                    <option key={col.id} value={col.id}>
                      {col.name}
                    </option>
                  ))}
                </select>
              </label>
            ) : null}

            <button type="submit" className="btn btn-primary" disabled={busy}>
              {busy ? "Joining…" : activeClaimSeatId ? "Claim Seat & Join" : "Join Table"}
            </button>
          </div>
        </form>
      ) : null}

      {/* Finished Podium */}
      {isFinished ? (
        <section className="podium-card" aria-label="Game results">
          <span className="podium-kicker">Game Complete</span>
          <h2>
            {winnerColumns.length > 1
              ? `Tie: ${winnerColumns.map((w) => w.name).join(" & ")}`
              : `${winnerColumns[0]?.name || "Winner"} Wins!`}
          </h2>
          <div className="podium-standings">
            {sortedColumns.map((col) => (
              <div
                key={col.id}
                className={`podium-row${col.rank === 1 ? " is-winner" : ""}`}
              >
                <span className="rank-pill">{rankBadge(col.rank)}</span>
                <span className="color-dot" style={{ background: col.color }} />
                <strong className="podium-name">{col.name}</strong>
                <span className="podium-score">{col.total.toLocaleString()}</span>
              </div>
            ))}
          </div>
          <div className="podium-actions">
            <Link className="btn btn-primary" to="/">
              New Scoresheet
            </Link>
            {user ? (
              <Link className="btn btn-ghost" to="/user">
                View My Stats
              </Link>
            ) : null}
          </div>
        </section>
      ) : null}

      {/* Confirm-to-finish banner when target or round limit is met */}
      {isActive && lobby.endCondition.met && lobby.me ? (
        <div className="alert-banner alert-finish" role="status">
          <div>
            <strong>{lobby.endCondition.reason}</strong>
            <span>
              {!lobby.settings.selfOnlyLock || isHost
                ? " Review the final scores for any typos, then finish to record stats."
                : " Waiting for the host to review final scores and finish the game."}
            </span>
          </div>
          {!lobby.settings.selfOnlyLock || isHost ? (
            <button
              type="button"
              className="btn btn-primary btn-sm"
              onClick={() => {
                setActionError(null);
                setFinishConfirmOpen(true);
              }}
            >
              Finish Game
            </button>
          ) : null}
        </div>
      ) : null}

      {/* Smart context strip for Hearts */}
      {!isClosed && lobby.preset === "hearts" && activeRound?.passDirection ? (
        <div className="context-strip">
          <span>
            Hand {activeRound.number} pass: <strong>{activeRound.passDirection}</strong>
          </span>
          {lobby.settings.selfOnlyLock ? (
            <span className="lock-note">Host locked editing to own column</span>
          ) : null}
        </div>
      ) : !isClosed && lobby.settings.selfOnlyLock ? (
        <div className="context-strip">
          <span className="lock-note">Host locked score editing to your own column</span>
        </div>
      ) : null}

      {/* Main Scoresheet: Grid View (Design 1 — Transposed Ledger with Sticky Left Column) */}
      {!isClosed && viewMode === "grid" ? (
        <section className="sheet-card" aria-label="Round-by-round scoresheet">
          <div className="sheet-scroll" ref={sheetScrollRef}>
            <table className="ledger-table">
              <thead>
                <tr>
                  <th scope="col" className="ledger-sticky-col ledger-corner">
                    <span>{lobby.settings.scoringMode === "teams" ? "Team" : "Player"}</span>
                    <span>Total</span>
                  </th>
                  {lobby.rounds.map((round, idx) => {
                    const isLatest = idx === lobby.rounds.length - 1;
                    return (
                      <th
                        key={round.number}
                        scope="col"
                        className={`ledger-round-head${isLatest ? " is-latest" : ""}`}
                      >
                        <span className="round-num">
                          {lobby.settings.roundLabel === "Hole"
                            ? `H${round.number}`
                            : lobby.settings.roundLabel === "Hand"
                              ? `H${round.number}`
                              : `R${round.number}`}
                        </span>
                        {round.passDirection ? (
                          <span className="round-sub">{round.passDirection}</span>
                        ) : null}
                        {round.warning ? (
                          <span className="round-warn-dot" title={round.warning} aria-label={round.warning}>
                            ⚠
                          </span>
                        ) : null}
                      </th>
                    );
                  })}
                </tr>
              </thead>
              <tbody>
                {lobby.columns.map((col) => (
                  <tr key={col.id}>
                    <th
                      scope="row"
                      className="ledger-sticky-col ledger-player-cell"
                      style={{ borderLeftColor: col.color }}
                    >
                      <div className="ledger-player-inner">
                        <div className="ledger-player-meta">
                          <div className="ledger-player-name-row">
                            <span className="col-name" title={col.name}>
                              {col.name}
                            </span>
                            {col.members.length === 1 && col.members[0].signedIn ? (
                              <span className="col-avatar">
                                <ProfileIcon icon={col.members[0].profileIcon} size={13} />
                              </span>
                            ) : null}
                          </div>
                          {lobby.settings.scoringMode === "teams" && col.members.length > 0 ? (
                            <div className="col-submembers" title={col.members.map((m) => m.name).join(" · ")}>
                              {col.members.map((m) => m.name).join(" · ")}
                            </div>
                          ) : null}
                          <div className="ledger-player-tags">
                            <span className={`ledger-rank${col.rank === 1 ? " is-first" : ""}`}>
                              {col.rank === 1 ? `★ ${rankBadge(col.rank)}` : `#${col.rank}`}
                            </span>
                            {lobby.preset === "hand_and_foot" ? (
                              <>
                                <span className="meld-pill">Meld {col.openingMeld ?? 50}</span>
                                {col.catchUpDraw ? (
                                  <span className="catchup-pill">+1 draw</span>
                                ) : null}
                              </>
                            ) : null}
                          </div>
                        </div>
                        <div className="ledger-total">{col.total.toLocaleString()}</div>
                      </div>
                    </th>
                    {lobby.rounds.map((round, idx) => {
                      const entry = round.scores[col.id];
                      const editable = isActive && col.canEdit;
                      const isLatest = idx === lobby.rounds.length - 1;
                      return (
                        <td
                          key={round.number}
                          className={`score-cell${isLatest ? " is-latest" : ""}`}
                        >
                          <button
                            type="button"
                            className={`score-cell-btn${entry ? " has-value" : ""}${
                              entry?.golfSetPenalty ? " is-penalized" : ""
                            }${entry?.shotMoon ? " is-moon" : ""}`}
                            disabled={!editable}
                            onClick={() => {
                              setActionError(null);
                              setEditingCell({
                                roundNumber: round.number,
                                column: col,
                                existing: entry,
                              });
                            }}
                            aria-label={`${col.name}, ${lobby.settings.roundLabel} ${round.number}: ${
                              entry ? entry.value : "empty"
                            }`}
                          >
                            <span className="cell-val">
                              {entry ? entry.value.toLocaleString() : "—"}
                            </span>
                            {lobby.preset === "golf" && entry?.wentOut ? (
                              <span
                                className={`cell-tag${
                                  entry.golfSetPenalty ? " tag-penalty" : " tag-out"
                                }`}
                              >
                                {entry.golfSetPenalty ? "Out +10" : "Out"}
                              </span>
                            ) : null}
                            {lobby.preset === "hand_and_foot" && entry ? (
                              <span className="cell-sub">
                                {(entry.baseScore ?? 0).toLocaleString()}+
                                {(entry.cardScore ?? 0).toLocaleString()}
                                {entry.wentOut ? "+100" : ""}
                              </span>
                            ) : null}
                            {lobby.preset === "hearts" && entry?.shotMoon ? (
                              <span className="cell-tag tag-moon">Moon</span>
                            ) : null}
                          </button>
                        </td>
                      );
                    })}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          {lobby.rounds.some((r) => r.warning) ? (
            <div className="ledger-warnings">
              {lobby.rounds
                .filter((r) => r.warning)
                .map((r) => (
                  <div key={r.number} className="round-warning-text">
                    ⚠ {lobby.settings.roundLabel} {r.number}: {r.warning}
                  </div>
                ))}
            </div>
          ) : null}

          {isActive && lobby.me ? (
            <div className="sheet-footer">
              <div className="sheet-footer-left">
                {canAddRound ? (
                  <button
                    type="button"
                    className="btn btn-secondary"
                    disabled={busy}
                    onClick={() => void runMutation(() => addRound(lobby.code, lobby.revision))}
                  >
                    + Add {lobby.settings.roundLabel}
                  </button>
                ) : null}
                {lobby.rounds.length > 1 && (!lobby.settings.selfOnlyLock || isHost) ? (
                  <button
                    type="button"
                    className="btn btn-ghost btn-sm"
                    disabled={busy}
                    onClick={() => {
                      const lastHasScores =
                        activeRound && Object.keys(activeRound.scores).length > 0;
                      if (
                        lastHasScores &&
                        !window.confirm(
                          `Remove ${lobby.settings.roundLabel} ${activeRound.number} and its entered scores?`,
                        )
                      ) {
                        return;
                      }
                      void runMutation(() => deleteLastRound(lobby.code, lobby.revision));
                    }}
                  >
                    Remove last {lobby.settings.roundLabel.toLowerCase()}
                  </button>
                ) : null}
              </div>

              {!lobby.settings.selfOnlyLock || isHost ? (
                <button
                  type="button"
                  className="btn btn-primary"
                  disabled={busy}
                  onClick={() => {
                    setActionError(null);
                    setFinishConfirmOpen(true);
                  }}
                >
                  Finish Game
                </button>
              ) : null}
            </div>
          ) : null}
        </section>
      ) : null}

      {/* Main Scoresheet: Martin Vana Player Cards View */}
      {!isClosed && viewMode === "cards" ? (
        <section className="cards-view-section" aria-label="Player score cards">
          <div className="cards-round-bar">
            <span>
              Active {lobby.settings.roundLabel}: <strong>#{activeRound?.number ?? 1}</strong>
              {lobby.preset === "hearts" && activeRound?.passDirection
                ? ` · Pass ${activeRound.passDirection}`
                : ""}
            </span>
            {canAddRound ? (
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                disabled={busy}
                onClick={() => void runMutation(() => addRound(lobby.code, lobby.revision))}
              >
                + Next {lobby.settings.roundLabel}
              </button>
            ) : null}
          </div>

          <div className="player-cards-grid">
            {sortedColumns.map((col) => {
              const latestEntry = activeRound?.scores[col.id];
              const editable = isActive && col.canEdit;
              const steps = lobby.preset === "hand_and_foot" ? [-100, -50, 50, 100] : [-5, -1, 1, 5];
              return (
                <div
                  key={col.id}
                  className="player-score-card"
                  style={{ borderTopColor: col.color }}
                >
                  <div className="psc-top">
                    <span className={`rank-pill${col.rank === 1 ? " is-first" : ""}`}>
                      {rankBadge(col.rank)}
                    </span>
                    {lobby.preset === "hand_and_foot" ? (
                      <span className="meld-pill">Meld {col.openingMeld ?? 50}</span>
                    ) : null}
                  </div>

                  <div className="psc-identity">
                    <h3>{col.name}</h3>
                    {lobby.settings.scoringMode === "teams" && col.members.length > 0 ? (
                      <span className="psc-members">
                        {col.members.map((m) => m.name).join(" & ")}
                      </span>
                    ) : null}
                  </div>

                  <button
                    type="button"
                    className="psc-total-btn"
                    disabled={!editable}
                    onClick={() => {
                      if (!activeRound) return;
                      setActionError(null);
                      setEditingCell({
                        roundNumber: activeRound.number,
                        column: col,
                        existing: latestEntry,
                      });
                    }}
                    title={editable ? "Tap to enter round score" : undefined}
                  >
                    <span className="psc-total">{col.total.toLocaleString()}</span>
                    <span className="psc-round-pill">
                      {lobby.settings.roundLabel} {activeRound?.number}:{" "}
                      {latestEntry ? latestEntry.value.toLocaleString() : "tap to score"}
                      {lobby.preset === "golf" && latestEntry?.golfSetPenalty ? " (Out +10)" : ""}
                    </span>
                  </button>

                  {editable ? (
                    <div className="psc-steppers">
                      {steps.map((delta) => (
                        <button
                          key={delta}
                          type="button"
                          className="stepper-btn"
                          disabled={busy}
                          onClick={() =>
                            void runMutation(() =>
                              adjustScore(lobby.code, col.id, delta, activeRound?.number),
                            )
                          }
                        >
                          {delta > 0 ? `+${delta}` : delta}
                        </button>
                      ))}
                    </div>
                  ) : null}
                </div>
              );
            })}
          </div>

          {isActive && lobby.me && (!lobby.settings.selfOnlyLock || isHost) ? (
            <div className="cards-view-footer">
              <button
                type="button"
                className="btn btn-primary"
                disabled={busy}
                onClick={() => {
                  setActionError(null);
                  setFinishConfirmOpen(true);
                }}
              >
                Finish Game
              </button>
            </div>
          ) : null}
        </section>
      ) : null}

      {/* Score Entry Modal */}
      {editingCell && lobby ? (
        <ScoreEntryModal
          preset={lobby.preset}
          roundLabel={lobby.settings.roundLabel}
          roundNumber={editingCell.roundNumber}
          column={editingCell.column}
          existing={editingCell.existing}
          canShootMoon={
            lobby.preset === "hearts" &&
            lobby.columns.length >= 2 &&
            (!lobby.settings.selfOnlyLock || isHost)
          }
          busy={busy}
          onClose={() => {
            setActionError(null);
            setEditingCell(null);
          }}
          onSave={async (payload) => {
            const errMsg = await runMutation(
              () => setRoundScore(lobby.code, payload),
              () => setEditingCell(null),
            );
            if (errMsg) {
              throw new Error(errMsg);
            }
          }}
          onShootMoon={async () => {
            const errMsg = await runMutation(
              () => shootMoon(lobby.code, editingCell.roundNumber, editingCell.column.id),
              () => setEditingCell(null),
            );
            if (errMsg) {
              throw new Error(errMsg);
            }
          }}
        />
      ) : null}

      {/* Confirm Finish Modal */}
      {finishConfirmOpen && lobby ? (
        <div
          className="modal-backdrop"
          role="dialog"
          aria-modal="true"
          aria-label="Confirm finishing game"
          onClick={(e) => {
            if (e.target === e.currentTarget) {
              setActionError(null);
              setFinishConfirmOpen(false);
            }
          }}
        >
          <div className="modal-card confirm-modal">
            <h2>Finish {lobby.title}?</h2>
            <p className="muted-text">
              This locks the scoresheet, declares the winner, and saves stats for all signed-in
              players.
            </p>
            {actionError ? (
              <div className="alert-banner alert-error" role="alert">
                <span>{actionError}</span>
                <button
                  type="button"
                  onClick={() => setActionError(null)}
                  aria-label="Dismiss error"
                >
                  ✕
                </button>
              </div>
            ) : null}
            <div className="podium-standings compact">
              {sortedColumns.map((col) => (
                <div key={col.id} className="podium-row">
                  <span className="rank-pill">{rankBadge(col.rank)}</span>
                  <strong className="podium-name">{col.name}</strong>
                  <span className="podium-score">{col.total.toLocaleString()}</span>
                </div>
              ))}
            </div>
            <div className="modal-actions">
              <button
                type="button"
                className="btn btn-ghost"
                onClick={() => {
                  setActionError(null);
                  setFinishConfirmOpen(false);
                }}
              >
                Keep Playing
              </button>
              <button
                type="button"
                className="btn btn-primary"
                disabled={busy}
                onClick={() =>
                  void runMutation(
                    () => finishLobby(lobby.code, lobby.revision),
                    () => setFinishConfirmOpen(false),
                  )
                }
              >
                {busy ? "Finishing…" : "Confirm & Finish"}
              </button>
            </div>
          </div>
        </div>
      ) : null}

      {/* Manage Lobby Modal */}
      {manageOpen && lobby ? (
        <div
          className="modal-backdrop"
          role="dialog"
          aria-modal="true"
          aria-label="Manage lobby"
          onClick={(e) => {
            if (e.target === e.currentTarget) {
              setActionError(null);
              setManageOpen(false);
            }
          }}
        >
          <div className="modal-card manage-modal">
            <div className="modal-header">
              <h2>Manage Lobby</h2>
              <button
                type="button"
                className="icon-close-btn"
                onClick={() => {
                  setActionError(null);
                  setManageOpen(false);
                }}
                aria-label="Close manage dialog"
              >
                ✕
              </button>
            </div>

            {actionError ? (
              <div className="alert-banner alert-error" role="alert">
                <span>{actionError}</span>
                <button
                  type="button"
                  onClick={() => setActionError(null)}
                  aria-label="Dismiss error"
                >
                  ✕
                </button>
              </div>
            ) : null}

            {isHost ? (
              <div className="manage-section">
                <label className="smart-checkbox">
                  <input
                    type="checkbox"
                    checked={lobby.settings.selfOnlyLock}
                    disabled={busy}
                    onChange={(e) =>
                      void runMutation(() =>
                        updateLobbySettings(lobby.code, { selfOnlyLock: e.target.checked }),
                      )
                    }
                  />
                  <span>
                    <strong>Lock editing to own column</strong>
                    <small>When enabled, players can only edit their own score (host can always edit all)</small>
                  </span>
                </label>
              </div>
            ) : null}

            {isHost ? (
              <div className="manage-section">
                <h3>Add offline / table player</h3>
                <form
                  className="inline-add-row"
                  onSubmit={(e) => {
                    e.preventDefault();
                    if (!newOfflineName.trim()) return;
                    void runMutation(
                      () =>
                        addOfflinePlayer(
                          lobby.code,
                          newOfflineName.trim(),
                          lobby.settings.scoringMode === "teams"
                            ? effectiveOfflineTeamId || undefined
                            : undefined,
                        ),
                      () => setNewOfflineName(""),
                    );
                  }}
                >
                  <input
                    type="text"
                    maxLength={32}
                    placeholder="Player name"
                    value={newOfflineName}
                    onChange={(e) => setNewOfflineName(e.target.value)}
                  />
                  {lobby.settings.scoringMode === "teams" ? (
                    <select
                      value={effectiveOfflineTeamId}
                      onChange={(e) => setNewOfflineTeamId(e.target.value)}
                      aria-label="Select team for offline player"
                    >
                      {lobby.columns.map((c) => (
                        <option key={c.id} value={c.id}>
                          {c.name}
                        </option>
                      ))}
                    </select>
                  ) : null}
                  <button type="submit" className="btn btn-secondary btn-sm" disabled={busy}>
                    Add
                  </button>
                </form>
              </div>
            ) : null}

            {isHost && lobby.settings.scoringMode === "teams" ? (
              <div className="manage-section">
                <h3>Add team</h3>
                <form
                  className="inline-add-row"
                  onSubmit={(e) => {
                    e.preventDefault();
                    if (!newTeamName.trim()) return;
                    void runMutation(
                      () => addTeam(lobby.code, newTeamName.trim()),
                      () => setNewTeamName(""),
                    );
                  }}
                >
                  <input
                    type="text"
                    maxLength={32}
                    placeholder="Team name"
                    value={newTeamName}
                    onChange={(e) => setNewTeamName(e.target.value)}
                  />
                  <button type="submit" className="btn btn-secondary btn-sm" disabled={busy}>
                    Add Team
                  </button>
                </form>
              </div>
            ) : null}

            <div className="manage-section">
              <h3>{lobby.settings.scoringMode === "teams" ? "Teams & Players" : "Players"}</h3>
              <div className="manage-list">
                {lobby.columns.map((col) => (
                  <div key={col.id} className="manage-col-item">
                    {renamingColId === col.id ? (
                      <form
                        className="inline-add-row"
                        onSubmit={(e) => {
                          e.preventDefault();
                          if (!renameDraft.trim()) return;
                          void runMutation(
                            () => renameColumn(lobby.code, col.id, renameDraft.trim()),
                            () => setRenamingColId(null),
                          );
                        }}
                      >
                        <input
                          type="text"
                          maxLength={32}
                          value={renameDraft}
                          onChange={(e) => setRenameDraft(e.target.value)}
                          autoFocus
                        />
                        <button type="submit" className="btn btn-primary btn-sm" disabled={busy}>
                          Save
                        </button>
                      </form>
                    ) : (
                      <div className="manage-col-row">
                        <div>
                          <span className="color-dot" style={{ background: col.color }} />
                          <strong>{col.name}</strong>
                          {col.members.some((m) => m.offline) &&
                          lobby.settings.scoringMode === "individual" ? (
                            <span className="tiny-tag">Offline</span>
                          ) : null}
                        </div>
                        <div className="manage-col-btns">
                          {col.canEdit ? (
                            <button
                              type="button"
                              className="btn btn-ghost btn-xs"
                              onClick={() => {
                                setRenamingColId(col.id);
                                setRenameDraft(col.name);
                              }}
                            >
                              Rename
                            </button>
                          ) : null}
                          {isHost &&
                          lobby.columns.length > 1 &&
                          !col.members.some((m) => m.isHost) ? (
                            <button
                              type="button"
                              className="btn btn-ghost-danger btn-xs"
                              disabled={busy}
                              onClick={() =>
                                void runMutation(() =>
                                  removeColumn(lobby.code, col.id, lobby.revision),
                                )
                              }
                            >
                              Remove
                            </button>
                          ) : null}
                        </div>
                      </div>
                    )}

                    {lobby.settings.scoringMode === "teams" && col.members.length > 0 ? (
                      <div className="manage-team-members">
                        {col.members.map((m) => (
                          <div key={m.id} className="manage-member-row">
                            <span>
                              {m.name} {m.offline ? "(offline)" : m.isHost ? "(host)" : ""}
                            </span>
                            {isHost || (m.isYou && !lobby.settings.selfOnlyLock) ? (
                              <select
                                value={col.id}
                                disabled={busy}
                                onChange={(e) =>
                                  void runMutation(() =>
                                    assignMemberTeam(lobby.code, m.id, e.target.value),
                                  )
                                }
                                aria-label={`Move ${m.name} to team`}
                              >
                                {lobby.columns.map((t) => (
                                  <option key={t.id} value={t.id}>
                                    {t.name}
                                  </option>
                                ))}
                              </select>
                            ) : null}
                          </div>
                        ))}
                      </div>
                    ) : null}
                  </div>
                ))}
              </div>
            </div>

            <div className="manage-danger-zone">
              <button
                type="button"
                className="btn btn-ghost"
                disabled={busy}
                onClick={() =>
                  void runMutation(
                    () => leaveLobby(lobby.code),
                    () => {
                      setManageOpen(false);
                      navigate("/");
                    },
                  )
                }
              >
                Leave Lobby
              </button>
              {isHost ? (
                <button
                  type="button"
                  className="btn btn-ghost-danger"
                  disabled={busy}
                  onClick={() =>
                    void runMutation(
                      () => closeLobby(lobby.code, lobby.revision),
                      () => {
                        setManageOpen(false);
                        navigate("/");
                      },
                    )
                  }
                >
                  Close Lobby
                </button>
              ) : null}
            </div>
          </div>
        </div>
      ) : null}
    </div>
  );
}
