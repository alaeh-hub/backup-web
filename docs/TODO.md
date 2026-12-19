# Not done yet

Findings from the 2026-12-10 review that were left open. Items 2, 3, 4, 10, 12, 16, 18 and 24 are done (version 1.10.3). Item 6 (counted wrongly, see below), the saving part of 7, 11 (started) and 14 (partly) were handled in 1.10.4.

## Needs something from the owner
(GitHub Actions are pinned to commit SHAs since 1.10.4; when bumping one, look the new SHA up with `git ls-remote`.)
- **Code signing (1):** sign `AlaEhBackup.exe` and `AlaEhBackup-Setup.exe` (Authenticode) in `release.yml`. Needs a certificate and a signing secret. Also protect the release workflow with branch protection and a required reviewer.

## Big changes (own branch, own plan)
- **Shared state and locking (7):** 1.10.4 fixed saving: `flush` and `write_json` now take a consistent snapshot (`persistence.dumps_stable`), writes are atomic and fsynced, `mark()` takes the lock, and the saver thread no longer dies on an unexpected error. Still open: records are changed in place by several threads; move to a database together with item 8.
- **`index.json` rewritten whole (8):** measured on 2026-12-19: 300,000 files is a 107 MB file and about 2 s per save (saves run in the background, at most every few seconds while changes happen). That is acceptable, so SQLite is not planned. Revisit only if a PC has over 1 million files.
- **Silent exceptions (6):** the earlier count of 465 included `backend/.venv`; the app has 19 `except Exception` sites. Two silent `pass` handlers are intentional (`desktop.py` keep-alive ping, `preview.py` broken HTML). 1.10.4 added a JSON handler for unexpected API errors that logs them. Review the remaining 19 when touching those files.
- **Production server (9):** use `waitress` if `BACKUP_HOST` is ever used to expose the app. Not needed while it is loopback only.

## Frontend
- **Frontend tests (11):** Vitest runs in `ci.yml` since 1.10.4 with tests for `api.ts` and `smart.ts` (`src/logic.test.ts`). Still open: React Testing Library tests for the restore, review and first-run screens.
- **Accessibility (13):** check keyboard focus and focus trapping in `Dialog.tsx` and `Select.tsx`, `prefers-reduced-motion`, and contrast of the black and yellow theme.
- **Bundle size (14):** two animation libraries (`motion` and `animejs`) plus `ripple.ts`. Keep one. 1.10.4 lazy-loads the Restore, Devices, Organize, Logs, Network and Settings screens (main chunk 500 kB to 453 kB). Still open: `Preview`/`DocView` and picking one animation library.
- **`styles.css` (15):** 1,000+ lines in one file. Split per component or use CSS modules.
- **ESLint and Prettier (12, frontend part):** only `ruff` (backend) and `tsc` run today.
- **Stricter TypeScript (16, rest):** `noUncheckedIndexedAccess` is not on yet.

## Features and checks
- **Diagnostics button (20):** a "Copy diagnostics" action with version, logs and settings, paths redacted.
- **Selftest on pull requests (17):** confirm the path filters in `release.yml` really run `--selftest` for every app change.
- **Entry points (21):** root `app.py` and `backend/app.py` both exist. Decide on one or comment why both.
- **Naming and constants (22, 23):** `frontend/package.json` is named `filebackup-ui`; the repo name in `updater.py` is hardcoded. Check `index.json*` in `.gitignore` is not too broad.
- **More tests (24, rest):** login throttling behind a proxy, a very large index flush.
