# Score agent runbook

## Working in this repository

- Start with `git status --short --branch`. Preserve existing changes and stage only files related to the task.
- Use the configured Git identity. Omit AI attribution from commits, pull requests, tags, and release notes.

## Local development

- Use Node.js 22.12+, Python 3.11+, and `uv`. From the repository root, run `npm install` (or `npm ci`) and `uv sync --directory api`.
- Run `npm run dev:game` for standalone local development on `http://localhost:3006/` (API on `http://127.0.0.1:5106`, SQLite at `api/.local/score.sqlite`).
- Run `npm run dev` for the shared Cards split-dev stack with `../cards` accounts on port `5100`. Use `localhost` consistently so cookies work across ports.

## Where to make changes

- `api/score_server/presets.py` and `engine.py` own preset rules, Golf went-out `+10` set-penalty calculations, Hand & Foot base/card/went-out scoring, Hearts helpers, lobby lifecycle, and stats recording.
- `api/score_server/application.py` serves `/api/score/*` HTTP routes and `/score/socket.io` (namespace `/score`).
- `api/score_server/models.py`, `schema.py`, and `deploy/grants.sql` own persistence (`score_*` tables with zero cross-service foreign keys).
- `api/score_server/account_remote.py` and `account_cleanup.py` implement the Cards Private v1 account boundary and `POST /_internal/games/v1/score/delete-user`.
- `web/src/pages/` (`Home.tsx`, `Lobby.tsx`, `User.tsx`) and `web/src/components/` own the React/TypeScript scoresheet UI, numpad/smart entry sheets, and summary stats page.

## Verification

- `npm test` runs the Python pytest suite against disposable SQLite databases.
- `npm run test:web` runs Vitest frontend tests.
- `npm run build` runs TypeScript typechecking and builds `web/dist/`.
