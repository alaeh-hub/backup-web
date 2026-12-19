# Ala Eh! File Backup

A local backup tool for Windows PCs (Flask + React + TypeScript). It scans a PC, lets you choose what to
back up, and copies the chosen files to an external drive. Several PCs can share one drive: each PC gets its
own folder. Your files never leave your machines (the fonts are bundled, and the only internet request is the optional update check) and there is no database; settings and the file list are JSON files
in `~/.ala-eh-backup` (change with `BACKUP_DATA_DIR`).

## Install (Windows)

Download `AlaEhBackup-Setup.exe` from the [latest release](https://github.com/alaeh-hub/backup-web/releases/latest)
(or use the **Download for Windows** button on the hosted site, which is only a download page) and run it. No admin rights are needed. Open
**Ala Eh! File Backup** from the Start Menu: it opens maximized in its own desktop window, with no browser and no console.
Closing the window stops the app, and scheduled scans only run while it is open.

- **Updates:** when the app opens it checks the latest GitHub release. If there is a newer version, a banner shows
  **Update now**: the app downloads the installer (only from GitHub, checked against its size and SHA-256), installs
  it silently and reopens by itself. Nothing is installed without that click. Turn the check off in Settings, under
  Updates, or with no internet it is simply skipped. The update runs without any console window (from 1.10.0 on;
  updating from an older version still shows one once, because the old version starts the update). You can also run a newer installer over the old one by hand.
  Settings and history are kept in `~/.ala-eh-backup`. It always goes to the highest released version, even if you
  skipped some. The installer closes any copy still running (including leftover background processes) and reopens the
  app when it finishes. The installed app uses port 5100 (so it never clashes with a dev copy on 5001) and has its own
  Ala Eh logo (`installer/app.ico`) in the window, taskbar and exe.
- The installer is not code-signed, so Windows SmartScreen may warn: choose **More info**, then **Run anyway**.
- The app always runs on the PC it backs up. The Vercel deployment contains only the download page (`vercel.json` has just the
  frontend service, no `/api` route), and the backend also refuses every `/api` call there unless `BACKUP_PASSWORD` is set. A deployed site (for example Vercel) shows only the download page,
  because a server cannot see your files. Addresses on your own network (`192.168.x.x`, `10.x.x.x`, a PC name) get the
  full app, so `BACKUP_HOST` access from a phone or laptop works. On `localhost`/`127.0.0.1` (dev server or the installed app) you get the full app; add `?download` to the address (`http://127.0.0.1:5174/?download`) to preview the download page.

## Run from source (development)

Needs Python 3.12 or newer and Node.js 20 or newer.

    py app.py

On first run this installs the Python and npm packages, starts the backend (http://127.0.0.1:5001) and the
frontend (http://127.0.0.1:5174), and opens the browser. Ctrl+C stops both. `NO_BROWSER=1` skips opening the
browser and `FRONTEND_PORT` changes the frontend port.

In this mode the app opens in your browser. Open the app at `localhost` or `127.0.0.1`. Other host names are refused on purpose.

## How it works

1. **Scan files.** Walks every internal drive (or only the folders you choose in Settings) and records each
   file's name, size and date. System and junk folders (Windows, Program Files, `AppData`, `node_modules`,
   caches, temp files) are skipped. The backup drive is never scanned. External drives that Windows reports as
   removable are not scanned either.
2. **Decide what to back up.** Every new file waits in **New files** until you choose. Use a **Quick pick**
   (Office PC, Documents only, Everything) in **Files**, choose by folder, by type or by size, or decide in
   **New files**. **Selected** lists everything chosen. Skipped files stay skipped. Skipping a whole folder (or turning it
   off) also covers files added to it later: they do not come back to New files. Back the folder up again to lift this.
3. **Back up now.** Scans, then copies only chosen files that are new or changed to the backup drive, into a
   folder named after the PC. A changed file replaces its old copy unless Keep older versions is on. A copy is
   written beside the old one and swapped in only when complete.
4. **Next time.** Only genuinely new files appear in New files, and only changed files are copied. A scan or
   backup with nothing to do says so.

Other parts:

- **Devices** lists every PC that has a folder on the backup drive. Each PC is recognised by an ID file, so two
  PCs with the same name never share a folder. The drive itself is remembered by its serial number and is found
  again if Windows gives it another letter.
  If a *different* disk is on the remembered location (a new drive, or one that was reformatted), backups pause so nothing goes to
  the wrong disk, and Overview, Settings and the bell offer **Use this drive**: after one confirmation the new disk's serial is
  remembered, every file counts as not backed up there, and the next backup copies to it (copies already in place are kept, not written
  twice). A drive that is simply unplugged is not offered: plug it in.
- **PC name:** the first time the app opens on a PC it asks "What should we call this PC?". The name you type is shown in the app and is
  the PC's folder on the backup drive (the dialog shows the folder as you type, and warns if another PC already uses the name). A PC that
  was already in use keeps its name and is not asked. Settings > Backup > "Rename this PC" changes it later and renames the folder on the
  drive too. A drive that is unplugged, a folder Windows has open, or a running backup only delays that: backups find the folder by the ID
  file inside it, never by its name, and the rename is retried at the start of each backup. Another PC's folder is never touched.
- **Restore** puts files back in their original place or another folder, including files deleted from the PC.
- **Verify** re-checks backed up copies. **Organize** gathers documents, pictures and videos into one sorted folder.
- **Compare file contents** (Settings): normally a file counts as unchanged when its size and date match. Turn this on to also
  hash such files on every backup and catch an edit that kept the same size and date (slower).
- **Scheduled scan** (Settings) scans on chosen days and times so new files are waiting for review. It never
  copies anything by itself.
- Optional webhook message (Slack, Discord or any JSON endpoint) after scheduled scans and backups.
- **Backup health:** Overview shows when the copies on the drive were last checked (Verify finds missing or damaged
  copies and queues them to be copied again). Settings > Backup can keep older versions of a changed file (0 = off);
  Restore then lists them under "Older versions" and puts the chosen one next to the file, never over it. With versions on,
  Restore also has "Restore as it was on": pick a day and each chosen file comes back as the copy that was current at the end
  of that day (an older copy is put next to the file, never over it; a file with no copy that old is reported as failed).
  Older versions of a file deleted from the PC can be listed and restored too.
- **Rules:** Settings > Rules has ready-made groups (developer build folders, logs, installers, videos, Downloads) that add
  their lines to "Extra names to skip", and **Test a path**: paste a file or folder path and it says whether a scan would skip
  it and which rule decides, using the same matcher as the scan. Duplicate rules are kept once (500 at most).
- **Warnings:** the bell at the top shows a drive that is not plugged in, a drive that is almost full or too small for what
  is waiting, no backup for N days, a failed run, and a failed check. The thresholds are in Settings > Alerts; each new
  warning is also sent to the webhook once a day.
- **Preview:** every file row has an eye button that opens a preview window (arrow keys step through the list, Esc closes). Images, PDFs,
  video and audio play in the window; text and code show their start; CSV, Excel and OpenDocument sheets show as tables; Word, PowerPoint,
  RTF and OpenDocument files show their text (a Word .docx is drawn as a page: its formatting, headings, lists, tables and pictures); zip and tar files list what is inside; old Office files show the text
  found in them; a file that is not what its name says (an HTML table saved as .xls, RTF saved as .doc) is shown as what it really is; anything else shows its first bytes, so every file shows something. A file is read from the PC, or from a connected
  backup drive when it is gone from the PC (compressed copies are unpacked on the fly), or live from the other PC. Previews only
  read: nothing is run, HTML is shown as text, SVG is sandboxed, and every read is size-limited.
- **Keyboard and mouse:** press `?` for the full list. Everywhere: `1` to `0` or `g` then a letter go to a screen, `Alt+Left` and `Alt+Right` (or the mouse back and
  forward buttons) walk back and forward through the screens, `/` or `Ctrl+K` searches, `Ctrl+Enter` backs up now, `Ctrl+Shift+S` scans, `r` refreshes, `t` switches
  light and dark. In lists, `j` and `k` move a cursor, `Enter` opens the preview or the folder, `x` chooses or skips the row. In the preview, the arrow keys (or the mouse
  back and forward buttons) step through files, `Enter` backs a file up and moves on, `s` skips it, `f` is full screen, `i` hides the details, `c` copies the path,
  `+ - 0 r` zoom and turn a picture, `Space j k l m [ ]` and the arrows control audio and video, and `Esc` (or a middle click) closes it. Dialogs take `y`, `n` and `Esc`;
  the folder browser takes the arrow keys and `Backspace`; `[` and `]` change section in Settings and Other PCs.
- **New files per PC:** when other PCs are backed up over the network, New files and Selected show one group per PC
  (this PC first), each with its name, whether it can be reached, its count and size, its own suggestions and its own
  Back up all / Skip all. Groups fold away, and the Show drop-down narrows the list to one PC. `/api/review` and
  `/api/selected` return `pcs` and take `?pc=`; `/api/files/select` takes `pc` in its filter.
- **Restore:** overwrite is off each time Restore opens, and turning it on asks before files on this PC are replaced.
  Searching keeps the files already ticked.
- **Progress:** a scan, backup, check, restore or organize opens a progress window with the percent, the time left, the
  files done, the speed and the file being copied now (a big file shows its progress while it is copied). **Run in the
  background** hides it; the line under the screen title reopens it, and it can be cancelled from there. When it ends it
  shows what was copied, how much was written and how long it took. The time left comes from the backend (`/api/job`:
  `eta`, `phase`, `step`/`steps`, `files_done`/`files_total`, `current`, `summary`).
- **Search:** every list takes smart search (words in any order, "phrases", -exclude, .pdf, `type:spreadsheet` (or documents, images, videos, audio, archives, code...), >10mb, typo-tolerant; `level:error`
  in the log). New files and Selected search on the server, so a search also finds files inside a folder shown as
  one item. Searches can be saved as chips. Settings > App has the dark/light theme (also a button at the top) and text size.
- **One drive for many PCs:** each PC keeps its own folder on the drive. Before a backup writes a file, it looks in the other
  PCs' folders for a copy with the same content (SHA-256). If one exists it links to it (NTFS hard link) instead of writing
  it again, so the same document is stored once. Drives that cannot link (FAT, exFAT) get a normal copy. Changing a file
  later never alters the other PC's copy. The scan also recognises such files (same name, size and date as a copy another
  PC stored) and adds them to the backup list instead of showing them in New files. Settings > Backup > "Share copies with
  other PCs" turns this off.

## Back up another PC over your network

Two PCs that both run this app can work together. **B** is the PC to protect, **A** has the backup drive. The same app
does both jobs; nothing special is installed.

1. **On B:** open **Other PCs**, add the folders to share, click **Turn sharing on**, then **Show a pairing code**.
2. **On A:** open **Other PCs**, click **Find PCs on this network** (or type B's address), enter the 6-digit code and
   **Pair**. Tick the folders of B to back up.
3. **Back up as usual** on A: B's files appear in New files / Files, and **Back up now** copies them to A's drive under
   `<B's own folder>/<folder>` (every PC has exactly one folder on a drive, found by the `pc-id.json` inside it, so two PCs
   with the same name never share one). Verify and Restore work like any other file (restore asks for a folder).
4. **Use any PC to back up any PC.** Later, B can back itself up (or A, or C) to the same drive: B's files are already in
   B's folder, so they are recognised, shown as backed up, and only the new or changed files are copied. A folder that
   has a different name on the two PCs is still recognised by its content (SHA-256), so nothing is stored twice. The
   **Devices** tab shows one backup per PC and who backed it up over the network. Backups made by versions 1.3 to 1.5
   (under `Remote PCs/...` in the controller's folder) are moved into the right PC folder by the next backup.

How it stays safe:

- Sharing is **off** until the owner turns it on, **read-only**, and limited to the chosen folders. This app's own data
  (it holds the private key), `.ssh`, `.gnupg`, `.aws` and similar folders are never served, and cannot be chosen as a shared folder either.
- Pairing uses a one-time code that works once, for 5 minutes, with 5 tries (SPAKE2: the code is never sent and cannot
  be guessed offline). Afterwards each PC is recognised by its certificate (mutual TLS); a different certificate is refused
  before anything is sent. B can **Remove** a PC at any time and it loses access at once.
- Only addresses on your own network are served. The app does not use UPnP or open router ports.
- B shows who is connected and a log of every request. Sharing turns itself off after a few hours unless you choose otherwise.
- File names sent by another PC are checked before they become paths on A's drive.

Each paired PC shows its state: **Online**, **Sharing is off**, **Not reachable** (off, asleep or on another network), or **Pairing removed**. If a PC
is away when you scan, its files stay listed from the last scan, are marked as old, are not counted as waiting to back up, and
the app says so; they are scanned again as soon as the PC is back. Backups already made stay restorable.

Needs: both PCs on the same Wi-Fi or network, B on and awake, and this app running on A while it backs up. The first time,
Windows asks whether to allow the app: allow **private networks** only. `BACKUP_SHARE_HOST` limits sharing to one address.
Not covered yet: the internet (use a VPN), files other programs keep open, and system folders.

## Security

- The server binds to `127.0.0.1`. Only pages from this PC may call it: other host names and other sites are
  refused. Setting `BACKUP_HOST` to expose it on the network requires `BACKUP_PASSWORD`.
- `BACKUP_PASSWORD` turns on a sign-in (5 wrong tries a minute, then a short lock). A sign-in
  lasts 12 hours, and at most 50 are kept.
- A webhook must use `https://`, unless it points to this PC or a private network address. Link-local addresses are refused.
- Network paths (`\\server\share`) are not accepted for drives, restore or browsing.

## Development

    pip install -r backend/requirements.txt -r backend/requirements-dev.txt
    python -m pytest backend/tests
    python -m ruff check .

    cd frontend
    npm ci
    npm run dev        # http://localhost:5174, proxies /api to the backend on 5001
    npm run build      # type check and production build into frontend/dist
    npm test           # unit tests (Vitest)
    npm run lint       # ESLint
    npm run format     # Prettier (format:check only checks)

The backend entry point is `backend/app.py` (the server and the exe); the root `app.py` is only the development launcher.
Styles live in `frontend/src/styles/`, one file per area, loaded in order by `index.css`.
`backend/alaeh_backup/state.py` owns shared mutable settings and indexes. `services/` holds the focused backup, scan,
filesystem, persistence, query, network, and lifecycle modules; services import each other directly. `api/` defines Flask
blueprints by feature, while `runtime.py` only starts the server and background workers. The other top-level backend modules
hold focused components such as wireless sharing, previews, and updates.

### Building the installer

    powershell -ExecutionPolicy Bypass -File installer\build.ps1

The setup wizard is a short three-step flow (Welcome, Installing, Finish), black like the app: Inno Setup's dark style
on a pure black background with a black title bar (Inno Setup 6.7 or newer; an older compiler builds the plain light
wizard), with black and yellow artwork drawn from `installer/app.ico`. The installed app's own title bar is black in dark
mode and follows the theme (`backend/titlebar.py`). The images live in `installer/assets/`; after changing the artwork re-run
`python installer/make_images.py` (needs Pillow) and commit the generated `.bmp` files. The desktop and Start menu
shortcuts are always created and the install folder is not asked (an existing install keeps its folder).

Needs Node.js, Python 3.12+ and [Inno Setup 6](https://jrsoftware.org/isinfo.php). It builds the frontend,
packs the app with PyInstaller (`backend/desktop.py`, a native window via pywebview; desktop-only packages are
in `backend/requirements-desktop.txt`) and writes `installer/out/AlaEhBackup-Setup.exe`.

### Releasing

Work on a branch and open a pull request; do not push to `main` directly. Bump the version in
`frontend/package.json`, `installer/setup.iss` and `installer/build.ps1`. When the PR is merged,
`.github/workflows/release.yml` reads the version from `frontend/package.json`. If there is no release for it yet,
it builds the installer on Windows, tags `vX.Y.Z` and publishes `AlaEhBackup-Setup.exe` and `AlaEhBackup.exe` as a
GitHub Release. If the version was not bumped, nothing is released. You can also run it by hand from the Actions
tab to get the files as a downloadable artifact. See `docs/AGENTS.md` for the rules AI assistants follow in this repo.

### Continuous integration

Continuous integration (`.github/workflows/ci.yml`) runs the backend tests on Linux and Windows, and the
frontend lint, formatting check, unit tests, type check, build and a dependency audit, on every push to `main` and every pull request.

When a task you started finishes in the background, or you pair a PC, switch backup drives, rename this PC, apply a quick pick, test the webhook or copy diagnostics, a small **Done** dialog (`frontend/src/Done.tsx`) says it is finished. Call `done({ title, message, facts })` to add one.

In Settings, **Copy diagnostics** puts the version, counts and recent warnings on the clipboard for a bug report; paths are shortened and the webhook address is never included.

## Not included

Cloud upload, encryption, accounts, and a central view of many PCs beyond the Devices list.
