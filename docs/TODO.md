# Not done yet

Open items after version 1.11.0.

## Needs something from the owner
- **Code signing:** sign `AlaEhBackup.exe` and `AlaEhBackup-Setup.exe` (Authenticode) in `release.yml`. Needs a certificate and a signing secret. Also protect the release workflow with branch protection and a required reviewer.
- GitHub Actions are pinned to commit SHAs; when bumping one, look the new SHA up with `git ls-remote`.

## Maybe later
- **Shared state (7):** records in `state.INDEX` are changed in place by several threads under one `RLock`; saving takes a consistent snapshot since 1.10.4. A database would only help together with a large index.
- **Index size (8):** 300,000 files is a 107 MB `index.json` and about 2 s per background save (measured 2026-12-19). Revisit SQLite only above about 1 million files.
- **Production server (9):** use `waitress` if `BACKUP_HOST` is ever used to expose the app. Not needed while it is loopback only.
- **Frontend screen tests:** Vitest covers `api.ts` and `smart.ts`; add React Testing Library tests for the restore, review and first-run screens.
- **Hook warnings:** `npm run lint` reports 7 `react-hooks/exhaustive-deps` warnings that are deliberate; review them when touching those screens.
- **Selftest on pull requests (17):** confirm the path filters in `release.yml` run `--selftest` for every app change.

## Done in 1.10.4 and 1.11.0
Atomic saves, verified restores, security headers, JSON error handler, one animation library (`motion`), lazy-loaded screens and preview parts, `styles.css` split into `src/styles/`, ESLint and Prettier in CI, `noUncheckedIndexedAccess`, Copy diagnostics button, `scan_job` and `backup_job` split into named steps (this also fixed a crash when scanning a paired PC with 16 or more files), one-sentence comments. Contrast checked: muted text is about 6:1 on dark and 5.5:1 on light.
