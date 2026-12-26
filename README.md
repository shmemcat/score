# Score (`score.shmem.dev`)

Family scoresheet web app for card and tabletop games, sharing accounts and visual styling with the `cards.shmem.dev` ecosystem.

## Features

- **4-digit numeric lobby codes** (e.g., `4829`) for instant joining across phones and tablets.
- **Hybrid table trust**: anyone joined to a lobby can edit scores (with an optional host self-only lock), and the host can add offline/phone-less players.
- **Locked family presets** for consistent stats:
  - **Hearts**: lowest wins, 100-point target, non-blocking 26-point round sum check, Shot the Moon shortcut, pass direction indicator.
  - **Golf**: lowest wins, 9 holes, **"Went out"** checkmark that automatically adds `+10` if another player ties or beats the player who went out on that hole.
  - **Hand & Foot**: highest wins, 10,000-point target, individual or partnership teams, **Base score + Card score + Went out (`+100`)** entry, plus live 50/90/120 opening-meld and catch-up indicators.
  - **Clear the Deck**: lowest wins, open-ended rounds with optional round or point limit at creation.
- **Bespoke scoresheets**: custom game name, highest/lowest wins, optional target score or round limit, starting score, and individual or team columns.
- **Toggleable Round Grid & Player Cards** views with built-in math/numpad entry.
- **Persistent lobbies**: lobbies remain open across tab closes and device sleep until everyone explicitly leaves or the game is confirmed finished.
- **Shared Cards SSO**: signs in with existing `cards.shmem.dev` accounts, displays cross-device open lobbies, and tracks summary game stats on `/user/`.

## Local Development

Install dependencies:

```bash
npm install
uv sync --directory api
```

Standalone mode (SQLite in `api/.local/score.sqlite`, no accounts service required):

```bash
npm run dev:game
```

Open `http://localhost:3006/` (API listens on `http://127.0.0.1:5106`).

Shared Cards split-dev stack (with shared accounts at `http://localhost:5100`):

```bash
npm run dev
```

## Verification

```bash
npm test
npm run test:web
npm run build
```
