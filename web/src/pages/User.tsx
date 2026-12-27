import React, { useEffect, useState } from "react";
import { ProfileIcon } from "../components/ProfileIcon";
import { useAccount } from "../context/AccountContext";
import { ApiError, cardsUserPageUrl, fetchUserStats } from "../lib/api";
import type { UserStatsResponse } from "../types";

export function User() {
  const { user, loading, accountsAvailable, login, logout, refresh } = useAccount();

  const [identifier, setIdentifier] = useState("");
  const [password, setPassword] = useState("");
  const [loginError, setLoginError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  const [stats, setStats] = useState<UserStatsResponse | null>(null);
  const [statsLoading, setStatsLoading] = useState(false);
  const [statsError, setStatsError] = useState<string | null>(null);

  useEffect(() => {
    if (!user) {
      setStats(null);
      setStatsError(null);
      setStatsLoading(false);
      return;
    }
    setStatsLoading(true);
    setStatsError(null);
    void fetchUserStats()
      .then((data) => setStats(data))
      .catch((err) => {
        if (err instanceof ApiError && err.status === 401) {
          void refresh();
          return;
        }
        setStatsError(
          err instanceof ApiError ? err.message : "Could not load your game stats.",
        );
      })
      .finally(() => setStatsLoading(false));
  }, [user, refresh]);

  async function handleLogin(e: React.FormEvent) {
    e.preventDefault();
    setLoginError(null);
    setSubmitting(true);
    try {
      await login(identifier.trim(), password);
      setPassword("");
    } catch (err) {
      setLoginError(
        err instanceof ApiError ? err.message : "Unable to sign in. Please check your credentials.",
      );
    } finally {
      setSubmitting(false);
    }
  }

  async function handleLogout() {
    try {
      await logout();
    } catch (err) {
      setStatsError(err instanceof ApiError ? err.message : "Unable to sign out.");
    }
  }

  if (loading) {
    return (
      <div className="state-card">
        <p className="muted-text">Checking your account…</p>
      </div>
    );
  }

  // Guest view: Cards Login page
  if (!user) {
    return (
      <div className="user-page">
        <section className="auth-card">
          <h1>Sign in with Cards</h1>
          <p className="muted-text">
            Use your existing <strong>cards.shmem.dev</strong> account to track game stats and sync
            open lobbies across devices.
          </p>

          {!accountsAvailable ? (
            <div className="alert-banner alert-info">
              <span>
                The shared Cards account service isn&apos;t running in standalone local mode. Start
                the shared stack (<code>npm run dev</code>) to test sign-in locally.
              </span>
            </div>
          ) : null}

          <form className="auth-form" onSubmit={handleLogin}>
            <label className="field">
              <span>Username or email</span>
              <input
                type="text"
                autoComplete="username"
                value={identifier}
                onChange={(e) => setIdentifier(e.target.value)}
                required
              />
            </label>
            <label className="field">
              <span>Password</span>
              <input
                type="password"
                autoComplete="current-password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                required
              />
            </label>

            {loginError ? <p className="form-error">{loginError}</p> : null}

            <button
              type="submit"
              className="btn btn-primary btn-full"
              disabled={submitting || !accountsAvailable}
            >
              {submitting ? "Signing in…" : "Sign In"}
            </button>
          </form>

          <div className="auth-links">
            <a href={cardsUserPageUrl()} target="_blank" rel="noreferrer">
              Create an account or reset password on Cards ↗
            </a>
          </div>
        </section>
      </div>
    );
  }

  // Signed-in view: Minimal summary game stats
  return (
    <div className="user-page">
      <section className="user-profile-bar">
        <div className="user-identity">
          <span className="user-avatar-lg">
            <ProfileIcon icon={user.profile_icon} size={28} />
          </span>
          <div>
            <h1>{user.name || user.username}</h1>
            <a
              className="settings-link"
              href={cardsUserPageUrl()}
              target="_blank"
              rel="noreferrer"
            >
              Manage account on cards.shmem.dev ↗
            </a>
          </div>
        </div>

        <button type="button" className="btn btn-ghost" onClick={() => void handleLogout()}>
          Sign Out
        </button>
      </section>

      {statsError ? (
        <div className="alert-banner alert-error" role="alert">
          <span>{statsError}</span>
        </div>
      ) : null}

      {statsLoading ? (
        <div className="state-card">
          <p className="muted-text">Loading stats…</p>
        </div>
      ) : stats ? (
        <>
          <section className="section-block" aria-labelledby="overall-stats-heading">
            <h2 id="overall-stats-heading">Overall Stats</h2>
            <div className="stats-summary-grid">
              <div className="stat-tile">
                <span className="stat-label">Games Played</span>
                <strong className="stat-value">{stats.overall.gamesPlayed}</strong>
              </div>
              <div className="stat-tile">
                <span className="stat-label">Wins</span>
                <strong className="stat-value">{stats.overall.wins}</strong>
              </div>
              <div className="stat-tile">
                <span className="stat-label">Win Rate</span>
                <strong className="stat-value">{stats.overall.winRate}%</strong>
              </div>
            </div>
          </section>

          <section className="section-block" aria-labelledby="by-game-heading">
            <h2 id="by-game-heading">By Game</h2>
            <div className="preset-stats-grid">
              {stats.byPreset.map((item) => (
                <div key={item.preset} className="preset-stat-card">
                  <div className="preset-stat-head">
                    <h3>{item.label}</h3>
                    {item.winDirection ? (
                      <span className="tiny-tag">
                        {item.winDirection === "lowest" ? "Lowest wins" : "Highest wins"}
                      </span>
                    ) : null}
                  </div>
                  <dl className="preset-stat-dl">
                    <div>
                      <dt>Played</dt>
                      <dd>{item.gamesPlayed}</dd>
                    </div>
                    <div>
                      <dt>Wins</dt>
                      <dd>{item.wins}</dd>
                    </div>
                    <div>
                      <dt>Win Rate</dt>
                      <dd>{item.winRate}%</dd>
                    </div>
                    <div>
                      <dt>Best Score</dt>
                      <dd>
                        {item.bestScore !== null ? item.bestScore.toLocaleString() : "—"}
                      </dd>
                    </div>
                  </dl>
                </div>
              ))}
            </div>
          </section>
        </>
      ) : null}
    </div>
  );
}
