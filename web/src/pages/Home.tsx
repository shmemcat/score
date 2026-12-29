import React, { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { useAccount } from "../context/AccountContext";
import {
  ApiError,
  createLobby,
  fetchLobby,
  fetchOpenLobbies,
  fetchPresets,
} from "../lib/api";
import { getSavedDisplayName, saveDisplayName } from "../lib/guest";
import type { OpenLobbySummary, PresetId, PresetInfo, ScoringMode, WinDirection } from "../types";

const FALLBACK_PRESETS: PresetInfo[] = [
  {
    id: "hearts",
    label: "Hearts",
    description: "Lowest score wins · Plays to 100 · Pass tracker & Shot the Moon",
    locked: true,
    winDirection: "lowest",
    targetScore: 100,
    roundLimit: null,
    startingScore: 0,
    allowTeams: false,
    defaultScoringMode: "individual",
    roundLabel: "Hand",
  },
  {
    id: "hand_and_foot",
    label: "Hand & Foot",
    description: "Highest score wins · Plays to 10,000 · Base + Card + Went out (+100)",
    locked: true,
    winDirection: "highest",
    targetScore: 10000,
    roundLimit: null,
    startingScore: 0,
    allowTeams: true,
    defaultScoringMode: "teams",
    roundLabel: "Round",
  },
  {
    id: "golf",
    label: "Golf",
    description: "Lowest score wins · 9 holes · Auto +10 when set after going out",
    locked: true,
    winDirection: "lowest",
    targetScore: null,
    roundLimit: 9,
    startingScore: 0,
    allowTeams: false,
    defaultScoringMode: "individual",
    roundLabel: "Hole",
  },
  {
    id: "clear_the_deck",
    label: "Clear the Deck",
    description: "Lowest score wins · Open-ended or custom round/point limit",
    locked: false,
    winDirection: "lowest",
    targetScore: null,
    roundLimit: null,
    startingScore: 0,
    allowTeams: false,
    defaultScoringMode: "individual",
    roundLabel: "Round",
  },
  {
    id: "bespoke",
    label: "Custom",
    description: "Build your own scoresheet with custom rules, target, or teams",
    locked: false,
    winDirection: "highest",
    targetScore: null,
    roundLimit: null,
    startingScore: 0,
    allowTeams: true,
    defaultScoringMode: "individual",
    roundLabel: "Round",
  },
];

function presetShortRule(preset: PresetInfo): string {
  if (preset.id === "bespoke") return "Build your own";
  const dir = preset.winDirection === "lowest" ? "Lowest" : "Highest";
  if (preset.targetScore) {
    return `${dir} · to ${preset.targetScore.toLocaleString()}`;
  }
  if (preset.roundLimit) {
    return `${dir} · ${preset.roundLimit} ${preset.roundLabel.toLowerCase()}s`;
  }
  return `${dir} · flexible`;
}

export function Home() {
  const navigate = useNavigate();
  const { user } = useAccount();

  const [joinCode, setJoinCode] = useState("");
  const [joinError, setJoinError] = useState<string | null>(null);
  const [joining, setJoining] = useState(false);

  const [openLobbies, setOpenLobbies] = useState<OpenLobbySummary[]>([]);
  const [presets, setPresets] = useState<PresetInfo[]>(FALLBACK_PRESETS);

  // Create form state
  const [selectedPreset, setSelectedPreset] = useState<PresetId>("hearts");
  const [presetMenuOpen, setPresetMenuOpen] = useState(false);
  const presetMenuRef = useRef<HTMLDivElement | null>(null);
  const [displayName, setDisplayName] = useState(() => getSavedDisplayName());
  const [customTitle, setCustomTitle] = useState("");
  const [winDirection, setWinDirection] = useState<WinDirection>("highest");
  const [scoringMode, setScoringMode] = useState<ScoringMode>("individual");
  const [targetScore, setTargetScore] = useState("");
  const [roundLimit, setRoundLimit] = useState("");
  const [startingScore, setStartingScore] = useState("0");
  const [extraPlayerInput, setExtraPlayerInput] = useState("");
  const [offlinePlayers, setOfflinePlayers] = useState<string[]>([]);
  const [teamNames, setTeamNames] = useState<string[]>(["Team 1", "Team 2"]);
  const [createError, setCreateError] = useState<string | null>(null);
  const [creating, setCreating] = useState(false);

  useEffect(() => {
    void fetchPresets()
      .then((list) => {
        if (list.length) setPresets(list);
      })
      .catch(() => {});
  }, []);

  useEffect(() => {
    void fetchOpenLobbies()
      .then(setOpenLobbies)
      .catch(() => {});
  }, [user]);

  useEffect(() => {
    if (!presetMenuOpen) return;
    function handlePointerDown(event: MouseEvent) {
      if (presetMenuRef.current && !presetMenuRef.current.contains(event.target as Node)) {
        setPresetMenuOpen(false);
      }
    }
    function handleKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape") {
        setPresetMenuOpen(false);
      }
    }
    document.addEventListener("mousedown", handlePointerDown);
    document.addEventListener("keydown", handleKeyDown);
    return () => {
      document.removeEventListener("mousedown", handlePointerDown);
      document.removeEventListener("keydown", handleKeyDown);
    };
  }, [presetMenuOpen]);

  function selectPreset(id: PresetId) {
    setSelectedPreset(id);
    setPresetMenuOpen(false);
    setCreateError(null);
    const spec = presets.find((p) => p.id === id);
    if (spec) {
      setScoringMode(spec.defaultScoringMode);
      setWinDirection(spec.winDirection);
    }
    setTargetScore("");
    setRoundLimit("");
    setStartingScore("0");
  }

  async function handleJoinSubmit(e: React.FormEvent) {
    e.preventDefault();
    const cleaned = joinCode.replace(/\D/g, "");
    if (cleaned.length !== 4) {
      setJoinError("Enter the 4-digit lobby code.");
      return;
    }
    setJoinError(null);
    setJoining(true);
    try {
      await fetchLobby(cleaned);
      navigate(`/lobby/${cleaned}`);
    } catch (err) {
      setJoinError(
        err instanceof ApiError ? err.message : "Could not find a scoresheet with that code.",
      );
    } finally {
      setJoining(false);
    }
  }

  function addOfflineDraft() {
    const cleaned = extraPlayerInput.trim();
    if (!cleaned) return;
    if (offlinePlayers.length >= 15) return;
    setOfflinePlayers((prev) => [...prev, cleaned]);
    setExtraPlayerInput("");
  }

  async function handleCreateSubmit(e: React.FormEvent) {
    e.preventDefault();
    setCreateError(null);

    const effectiveName = user ? user.name || user.username || "" : displayName.trim();
    if (!user && !effectiveName) {
      setCreateError("Enter your display name to create a lobby.");
      return;
    }
    if (!user) {
      saveDisplayName(effectiveName);
    }

    const body: Record<string, unknown> = {
      preset: selectedPreset,
      ...(user ? {} : { displayName: effectiveName }),
    };

    const spec = presets.find((p) => p.id === selectedPreset);
    const isTeams = Boolean(spec?.allowTeams && scoringMode === "teams");

    if (selectedPreset === "hand_and_foot") {
      body.scoringMode = scoringMode;
    }

    const parseWhole = (raw: string, label: string): number | null | "invalid" => {
      const trimmed = raw.trim();
      if (!trimmed) return null;
      if (!/^-?\d+$/.test(trimmed)) {
        setCreateError(`${label} must be a whole number.`);
        return "invalid";
      }
      return Number.parseInt(trimmed, 10);
    };

    if (selectedPreset === "clear_the_deck") {
      const parsedTarget = parseWhole(targetScore, "Target score");
      if (parsedTarget === "invalid") return;
      const parsedLimit = parseWhole(roundLimit, "Round limit");
      if (parsedLimit === "invalid") return;
      if (parsedTarget !== null) body.targetScore = parsedTarget;
      if (parsedLimit !== null) body.roundLimit = parsedLimit;
    }

    if (selectedPreset === "bespoke") {
      if (!customTitle.trim()) {
        setCreateError("Enter a name for your custom game.");
        return;
      }
      const parsedTarget = parseWhole(targetScore, "Target score");
      if (parsedTarget === "invalid") return;
      const parsedLimit = parseWhole(roundLimit, "Round limit");
      if (parsedLimit === "invalid") return;
      const parsedStart = parseWhole(startingScore, "Starting score");
      if (parsedStart === "invalid") return;
      body.title = customTitle.trim();
      body.winDirection = winDirection;
      body.scoringMode = scoringMode;
      if (parsedTarget !== null) body.targetScore = parsedTarget;
      if (parsedLimit !== null) body.roundLimit = parsedLimit;
      if (parsedStart !== null) body.startingScore = parsedStart;
    }

    if (isTeams) {
      const validTeams = teamNames.map((t) => t.trim()).filter(Boolean);
      body.teams = validTeams.length ? validTeams : ["Team 1", "Team 2"];
    } else if (offlinePlayers.length) {
      body.players = offlinePlayers;
    }

    setCreating(true);
    try {
      const lobby = await createLobby(body);
      navigate(`/lobby/${lobby.code}`);
    } catch (err) {
      setCreateError(err instanceof ApiError ? err.message : "Could not create scoresheet.");
    } finally {
      setCreating(false);
    }
  }

  const activePreset = presets.find((p) => p.id === selectedPreset) || FALLBACK_PRESETS[0];

  return (
    <div className="home-page">
      <section className="hero-join-card">
        <div className="hero-copy">
          <h1>Scoresheet</h1>
          <p>Join a table with its 4-digit code.</p>
        </div>

        <form className="join-code-form" onSubmit={handleJoinSubmit}>
          <label className="sr-only" htmlFor="join-code-input">
            4-digit lobby code
          </label>
          <input
            id="join-code-input"
            className="code-input"
            type="text"
            inputMode="numeric"
            pattern="\d*"
            maxLength={4}
            placeholder="0000"
            value={joinCode}
            onChange={(e) => {
              setJoinError(null);
              setJoinCode(e.target.value.replace(/\D/g, "").slice(0, 4));
            }}
            aria-label="4-digit lobby code"
          />
          <button type="submit" className="btn btn-primary" disabled={joining}>
            {joining ? "Joining…" : "Join Lobby"}
          </button>
        </form>
        {joinError ? <p className="form-error">{joinError}</p> : null}
      </section>

      {openLobbies.length > 0 ? (
        <section className="section-block" aria-labelledby="open-lobbies-heading">
          <div className="section-head">
            <h2 id="open-lobbies-heading">Your Open Lobbies</h2>
            <span className="section-meta">{openLobbies.length} active</span>
          </div>
          <div className="open-lobbies-grid">
            {openLobbies.map((item) => (
              <button
                key={item.id}
                type="button"
                className="open-lobby-card"
                onClick={() => navigate(`/lobby/${item.code}`)}
              >
                <div className="open-lobby-top">
                  <span className="lobby-code-pill">{item.code}</span>
                  <span className="preset-tag">{item.presetLabel}</span>
                </div>
                <strong className="open-lobby-title">{item.title}</strong>
                <span className="open-lobby-meta">
                  {item.playerCount} {item.scoringMode === "teams" ? "teams" : "players"} ·{" "}
                  {item.roundLabel} {item.roundCount}
                  {item.isHost ? " · Host" : ""}
                </span>
              </button>
            ))}
          </div>
        </section>
      ) : null}

      <section className="section-block" aria-labelledby="create-heading">
        <div className="section-head">
          <h2 id="create-heading">Create Scoresheet</h2>
        </div>

        <form className="create-panel" onSubmit={handleCreateSubmit}>
          <div className="preset-picker" ref={presetMenuRef}>
            <span className="field-label" id="game-picker-label">
              Game
            </span>
            <div className="preset-picker-anchor">
              <button
                type="button"
                className={`preset-picker-trigger${presetMenuOpen ? " is-open" : ""}`}
                aria-haspopup="listbox"
                aria-expanded={presetMenuOpen}
                aria-labelledby="game-picker-label"
                onClick={() => setPresetMenuOpen((prev) => !prev)}
              >
                <strong className="preset-picker-value">{activePreset.label}</strong>
                <svg
                  className={`preset-picker-chevron${presetMenuOpen ? " is-open" : ""}`}
                  viewBox="0 0 24 24"
                  width="18"
                  height="18"
                  fill="none"
                  stroke="currentColor"
                  strokeWidth="2.2"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                  aria-hidden="true"
                >
                  <polyline points="6 9 12 15 18 9" />
                </svg>
              </button>

              {presetMenuOpen ? (
                <div
                  className="preset-picker-menu"
                  role="listbox"
                  aria-labelledby="game-picker-label"
                >
                  {presets.map((preset) => (
                    <button
                      key={preset.id}
                      type="button"
                      role="option"
                      aria-selected={selectedPreset === preset.id}
                      className={`preset-picker-option${selectedPreset === preset.id ? " is-selected" : ""}`}
                      onClick={() => selectPreset(preset.id)}
                    >
                      <strong>{preset.label}</strong>
                      <span className="preset-picker-rule">{presetShortRule(preset)}</span>
                    </button>
                  ))}
                </div>
              ) : null}
            </div>

            <p className="preset-picker-desc">{activePreset.description}</p>
          </div>

          <div className="form-grid">
            {!user ? (
              <label className="field">
                <span>Your display name</span>
                <input
                  type="text"
                  maxLength={64}
                  value={displayName}
                  onChange={(e) => setDisplayName(e.target.value)}
                  placeholder="e.g. Emily"
                  required
                />
              </label>
            ) : null}

            {selectedPreset === "bespoke" ? (
              <>
                <label className="field">
                  <span>Game name</span>
                  <input
                    type="text"
                    maxLength={48}
                    value={customTitle}
                    onChange={(e) => setCustomTitle(e.target.value)}
                    placeholder="e.g. Phase 10, Scrabble, Farkle"
                    required
                  />
                </label>

                <div className="field">
                  <span>Win condition</span>
                  <div className="segmented">
                    <button
                      type="button"
                      className={winDirection === "highest" ? "is-active" : ""}
                      onClick={() => setWinDirection("highest")}
                    >
                      Highest wins
                    </button>
                    <button
                      type="button"
                      className={winDirection === "lowest" ? "is-active" : ""}
                      onClick={() => setWinDirection("lowest")}
                    >
                      Lowest wins
                    </button>
                  </div>
                </div>
              </>
            ) : null}

            {activePreset.allowTeams ? (
              <div className="field">
                <span>Scoring mode</span>
                <div className="segmented">
                  <button
                    type="button"
                    className={scoringMode === "individual" ? "is-active" : ""}
                    onClick={() => setScoringMode("individual")}
                  >
                    Individual
                  </button>
                  <button
                    type="button"
                    className={scoringMode === "teams" ? "is-active" : ""}
                    onClick={() => setScoringMode("teams")}
                  >
                    Teams
                  </button>
                </div>
              </div>
            ) : null}

            {selectedPreset === "clear_the_deck" || selectedPreset === "bespoke" ? (
              <>
                <label className="field">
                  <span>Target score (optional)</span>
                  <input
                    type="number"
                    value={targetScore}
                    onChange={(e) => setTargetScore(e.target.value)}
                    placeholder="Open-ended"
                  />
                </label>
                <label className="field">
                  <span>Round limit (optional)</span>
                  <input
                    type="number"
                    min={1}
                    max={100}
                    value={roundLimit}
                    onChange={(e) => setRoundLimit(e.target.value)}
                    placeholder="Unlimited"
                  />
                </label>
              </>
            ) : null}

            {selectedPreset === "bespoke" ? (
              <label className="field">
                <span>Starting score</span>
                <input
                  type="number"
                  value={startingScore}
                  onChange={(e) => setStartingScore(e.target.value)}
                />
              </label>
            ) : null}
          </div>

          {activePreset.allowTeams && scoringMode === "teams" ? (
            <div className="draft-list-block">
              <span className="field-label">Teams</span>
              <div className="team-draft-grid">
                {teamNames.map((tName, idx) => (
                  <div key={idx} className="team-draft-row">
                    <input
                      type="text"
                      maxLength={64}
                      value={tName}
                      onChange={(e) => {
                        const next = [...teamNames];
                        next[idx] = e.target.value;
                        setTeamNames(next);
                      }}
                      aria-label={`Team ${idx + 1} name`}
                    />
                    {teamNames.length > 2 ? (
                      <button
                        type="button"
                        className="chip-remove"
                        onClick={() => setTeamNames(teamNames.filter((_, i) => i !== idx))}
                        aria-label={`Remove Team ${idx + 1}`}
                      >
                        ✕
                      </button>
                    ) : null}
                  </div>
                ))}
                {teamNames.length < 8 ? (
                  <button
                    type="button"
                    className="btn btn-ghost btn-sm"
                    onClick={() => setTeamNames([...teamNames, `Team ${teamNames.length + 1}`])}
                  >
                    + Add Team
                  </button>
                ) : null}
              </div>
            </div>
          ) : (
            <div className="draft-list-block">
              <span className="field-label">
                Add table players now (optional — others can join via code or claim these seats)
              </span>
              <div className="inline-add-row">
                <input
                  type="text"
                  maxLength={64}
                  value={extraPlayerInput}
                  onChange={(e) => setExtraPlayerInput(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter") {
                      e.preventDefault();
                      addOfflineDraft();
                    }
                  }}
                  placeholder="Player name (e.g. Mom)"
                />
                <button type="button" className="btn btn-ghost" onClick={addOfflineDraft}>
                  Add
                </button>
              </div>
              {offlinePlayers.length > 0 ? (
                <div className="draft-chips">
                  {offlinePlayers.map((p, idx) => (
                    <span key={`${p}-${idx}`} className="draft-chip">
                      {p}
                      <button
                        type="button"
                        onClick={() =>
                          setOfflinePlayers(offlinePlayers.filter((_, i) => i !== idx))
                        }
                        aria-label={`Remove ${p}`}
                      >
                        ✕
                      </button>
                    </span>
                  ))}
                </div>
              ) : null}
            </div>
          )}

          {createError ? <p className="form-error">{createError}</p> : null}

          <div className="create-actions">
            <button type="submit" className="btn btn-primary" disabled={creating}>
              {creating ? "Creating…" : `Start ${activePreset.label} Lobby`}
            </button>
          </div>
        </form>
      </section>
    </div>
  );
}
