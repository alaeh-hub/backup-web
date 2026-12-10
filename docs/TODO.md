# Not done yet

Findings from the 2026-12-10 review that were left open. Items 2, 3, 4, 10, 12, 16, 18 and 24 are done (version 1.10.3).

## Needs something from the owner
- **Code signing (1):** sign `AlaEhBackup.exe` and `AlaEhBackup-Setup.exe` (Authenticode) in `release.yml`. Needs a certificate and a signing secret. Also protect the release workflow with branch protection and a required reviewer.
- **Pin GitHub Actions to commit SHAs (19):** `actions/checkout`, `setup-python`, `setup-node`, `upload-artifact` are on major tags only. Look up the SHAs online, do not guess them.

## Big changes (own branch, own plan)
- **Shared state and locking (7):** globals in `state.py` (`INDEX`, `JOB`, `_MEMO`, `_TOUCHED`) are guarded by one `RLock` plus a flush lock, and `flush` retries on `RuntimeError`. Snapshot under the lock, or move to a database.
- **`index.json` rewritten whole (8):** slow for hundreds of thousands of files. Move to SQLite or an append-only log, with a migration from the old file.
- **Silent exceptions (6):** about 465 `except Exception` sites. Only two silent `pass` handlers were found and both are intentional (`desktop.py` keep-alive ping, `preview.py` broken HTML). Review the rest one by one and log what is swallowed.
- **Production server (9):** use `waitress` if `BACKUP_HOST` is ever used to expose the app. Not needed while it is loopback only.

## Frontend
- **Frontend tests (11):** add Vitest and React Testing Library for restore, review and first-run flows, and run them in `ci.yml`.
- **Accessibility (13):** check keyboard focus and focus trapping in `Dialog.tsx` and `Select.tsx`, `prefers-reduced-motion`, and contrast of the black and yellow theme.
- **Bundle size (14):** two animation libraries (`motion` and `animejs`) plus `ripple.ts`. Keep one. The main JS chunk is about 500 kB; lazy-load `Preview`, `DocView` and `Organize`.
- **`styles.css` (15):** 1,000+ lines in one file. Split per component or use CSS modules.
- **ESLint and Prettier (12, frontend part):** only `ruff` (backend) and `tsc` run today.
- **Stricter TypeScript (16, rest):** `noUncheckedIndexedAccess` is not on yet.

## Features and checks
- **Diagnostics button (20):** a "Copy diagnostics" action with version, logs and settings, paths redacted.
- **Selftest on pull requests (17):** confirm the path filters in `release.yml` really run `--selftest` for every app change.
- **Entry points (21):** root `app.py` and `backend/app.py` both exist. Decide on one or comment why both.
- **Naming and constants (22, 23):** `frontend/package.json` is named `filebackup-ui`; the repo name in `updater.py` is hardcoded. Check `index.json*` in `.gitignore` is not too broad.
- **More tests (24, rest):** login throttling behind a proxy, a very large index flush.
