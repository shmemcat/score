import React, { useState } from "react";
import { Link } from "react-router-dom";
import { useAccount } from "../context/AccountContext";
import { applyTheme, readTheme, type ThemeMode } from "../lib/theme";
import { ProfileIcon } from "./ProfileIcon";

export function Layout({ children }: { children: React.ReactNode }) {
  const { user } = useAccount();
  const [theme, setTheme] = useState<ThemeMode>(() => readTheme());
  const [bouncing, setBouncing] = useState(false);

  function toggleTheme() {
    const next: ThemeMode = theme === "dark" ? "light" : "dark";
    applyTheme(next);
    setTheme(next);
    setBouncing(true);
    window.setTimeout(() => setBouncing(false), 420);
  }

  const displayName = user?.name || user?.username || "Sign in";

  return (
    <div className="site-shell">
      <header className="site-header">
        <Link className="site-name" to="/">
          <span className="site-emblem" aria-hidden="true">
            <svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" strokeWidth="2.1" strokeLinecap="round">
              <line x1="4" y1="5" x2="4" y2="19" />
              <line x1="9" y1="5" x2="9" y2="19" />
              <line x1="14" y1="5" x2="14" y2="19" />
              <line x1="19" y1="5" x2="19" y2="19" />
              <line x1="2" y1="16" x2="21" y2="8" />
            </svg>
          </span>
          <span>SCORE</span>
        </Link>

        <nav className="nav-actions" aria-label="Site navigation">
          <button
            type="button"
            className="theme-toggle"
            onClick={toggleTheme}
            aria-label={theme === "dark" ? "Switch to light theme" : "Switch to dark theme"}
            title={theme === "dark" ? "Light theme" : "Dark theme"}
          >
            <span
              className={`theme-svg-wrap${bouncing ? " is-bouncing" : ""}`}
              aria-hidden="true"
            >
              {theme === "light" ? (
                <svg viewBox="0 0 576 512" width="20" height="20" fill="currentColor">
                  <path d="M288 432c13.3 0 24 10.7 24 24l0 64c0 13.3-10.7 24-24 24s-24-10.7-24-24l0-64c0-13.3 10.7-24 24-24zM129.6 380.4c9.4-9.4 24.6-9.4 34 0s9.4 24.6 0 34l-45.3 45.3c-9.4 9.4-24.6 9.4-33.9 0s-9.4-24.6 0-33.9l45.2-45.3zm282.8 0c9.4-9.4 24.6-9.4 34 0l45.3 45.3c9.4 9.4 9.4 24.6 0 33.9s-24.6 9.4-33.9 0l-45.3-45.3c-9.4-9.4-9.4-24.6 0-34zM288 384a128 128 0 1 1 0-256 128 128 0 1 1 0 256zM88 232c13.3 0 24 10.7 24 24s-10.7 24-24 24l-64 0c-13.3 0-24-10.7-24-24s10.7-24 24-24l64 0zm464 0c13.3 0 24 10.7 24 24s-10.7 24-24 24l-64 0c-13.3 0-24-10.7-24-24s10.7-24 24-24l64 0zM84.3 52.3c9.4-9.4 24.6-9.4 33.9 0l45.3 45.2c9.4 9.4 9.4 24.6 0 34s-24.6 9.4-34 0L84.3 86.3c-9.4-9.4-9.4-24.6 0-33.9zm373.4 0c9.4-9.4 24.6-9.4 33.9 0s9.4 24.6 0 33.9l-45.3 45.3c-9.4 9.4-24.6 9.4-34 0s-9.4-24.6 0-34l45.3-45.2zM288-32c13.3 0 24 10.7 24 24l0 64c0 13.3-10.7 24-24 24s-24-10.7-24-24l0-64c0-13.3 10.7-24 24-24z" />
                </svg>
              ) : (
                <svg viewBox="0 0 512 512" width="19" height="19" fill="currentColor">
                  <path d="M256 0C114.6 0 0 114.6 0 256S114.6 512 256 512c68.8 0 131.3-27.2 177.3-71.4 7.3-7 9.4-17.9 5.3-27.1s-13.7-14.9-23.8-14.1c-4.9 .4-9.8 .6-14.8 .6-101.6 0-184-82.4-184-184 0-72.1 41.5-134.6 102.1-164.8 9.1-4.5 14.3-14.3 13.1-24.4S322.6 8.5 312.7 6.3C294.4 2.2 275.4 0 256 0z" />
                </svg>
              )}
            </span>
          </button>

          <Link
            className="nav-account"
            to="/user"
            aria-label={user ? "Your game stats" : "Sign in to your Cards account"}
          >
            <span className="nav-account-icon">
              <ProfileIcon icon={user?.profile_icon} size={18} />
            </span>
            <span>{displayName}</span>
          </Link>
        </nav>
      </header>

      <main className="site-main">{children}</main>
    </div>
  );
}
