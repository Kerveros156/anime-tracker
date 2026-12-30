# Anime Tracker

A 100% free, local-first anime & manga tracker for your PC. Your list, notes, chat
history and AI models stay on your machine — no accounts, no subscriptions, no API keys.

- **Home (AI chat)** — talk to a local Ollama model that can read your list, search AniList,
  update progress/notes and change ranks through real tool calls.
- **My List** — numbered rankings with drag-and-drop reordering, direct rank editing,
  category filters, and a detail view for progress and notes.
- **Status** — only active / unfinished titles, with `−` / `+` progress, direct episode or
  chapter input, and **Mark Completed**.
- **Recommendations** — the model reads your rankings and notes, plans searches, pulls real
  unseen titles from AniList, then ranks them and explains why each one fits you.
- **Settings & Sync** — context window (`num_ctx`) and `keep_alive`, AI model manager,
  update checks, AniList refresh, and a one-click JSON export of everything.
- **Model control** — install, switch and manage local Ollama models from the app, watch
  live VRAM usage and unload a model with one click.

## Install on Windows

1. Download **`AnimeTracker-Setup.exe`** from
   [GitHub Releases](https://github.com/Kerveros156/anime-tracker/releases/latest).
   (`SHA256SUMS.txt` on the same release page lets you verify the download.)
2. Run the setup. Windows SmartScreen may warn that the app is unrecognized because it
   isn't signed with a paid code-signing certificate — click **More info → Run anyway**.
3. The installer does **not** need administrator rights and does **not** ask for Python,
   Node.js or any other runtime. It installs the app for your user in
   `%LOCALAPPDATA%\Programs\AnimeTracker` and adds a Start Menu shortcut.
4. If **Ollama** (the local AI engine) isn't installed yet, the setup downloads it
   automatically during installation (about 2 GB, internet required once) and installs it
   silently. If the download fails or you're offline, the app is still installed — install
   Ollama later from [ollama.com/download](https://ollama.com/download).
5. If the **Microsoft Edge WebView2 Runtime** is missing, the setup installs it silently
   too (needed for the native app window). Without it the app falls back to your browser.
6. On first launch, pick an AI model in the built-in picker:

   | Tier | Model | Download | Best for |
   | --- | --- | --- | --- |
   | Small | `qwen3.5:4b` | ~3.3 GB | 8 GB RAM / 6 GB VRAM laptops |
   | Medium | `qwen3.5:9b` | ~6.6 GB | 16 GB RAM / 8 GB VRAM PCs |
   | Large | `gemma4:12b` | ~7.7 GB | 32 GB RAM / 12 GB+ VRAM gaming PCs |

   The app checks your hardware and marks the recommended tier. Click **Install** and the
   model downloads right in the window with a progress bar. You can also choose
   **Decide later** and pick a model from the header or *Settings → AI models*.

> Already have Ollama and a model installed? The picker detects them and skips onboarding
> automatically.

### Updates

Anime Tracker checks GitHub Releases in the background (no account, no personal data sent)
and shows a banner when a newer version is published. Press **Update now** and the app
downloads the new installer, verifies its SHA-256 checksum, closes itself, runs the setup
silently and relaunches the updated version — your list, notes and chat history are kept.
You can also check manually from *Settings → Updates*.

### Your data

The installed app stores everything in **`%LOCALAPPDATA%\AnimeTracker`**:

- `tracker.db` — your list, notes, chat history, settings and caches (SQLite).
- `logs\anime-tracker.log` — diagnostic log if you ever need to troubleshoot.

This folder is never touched by installs, updates or uninstalling the app, so your data
survives upgrades and reinstalls. Use *Settings → Export JSON backup* for a portable copy.
Saved models live in Ollama's own models folder and are shared with other Ollama apps.

## What's new in v1.1.0

- **One-file Windows installer** (`AnimeTracker-Setup.exe`) with automatic, silent Ollama
  and WebView2 setup — no Python, Node.js or admin rights needed.
- **Native desktop window** powered by WebView2, with single-instance focus, rotating logs
  and a browser fallback when WebView2 is unavailable.
- **First-run model picker** with hardware detection, one-click model downloads and live
  progress (Small / Medium / Large tiers), plus an AI model manager in Settings.
- **In-app update banner and one-click self-update** from GitHub Releases with SHA-256
  verification.

## Using it

- **Pick a model** from the dropdown in the header. Clicking a model unloads the previously
  loaded one so only one sits in VRAM. **Set as Default** remembers it in SQLite; the header
  pill shows what is currently loaded and **Unload** frees the VRAM immediately.
- **Add titles** in *My List*: search AniList and hit **Add**, or use **Add manually**.
  Click a row to edit progress, completion, liked/disliked notes, or remove it.
  Anime use AniList's English title when available. If a category search finds nothing,
  search shows results from all categories.
  Linked seasons, story-continuation movies, and main-story specials share one entry
  and progress checklist. OVAs remain separate.
- **Rank** by dragging rows or clicking the rank number; every add lands at the bottom and
  drops into the strict 1..N order.
- **Separate Romance** in *Settings → Rankings*. All shows your whole
  collection under two independent rankings, **General** and **Romance**. The Romance
  filter groups romance anime and manga, while Anime and Manga show their General titles.
  The same category filters are available in Status and when searching to add titles.
  Open a title and set **Romance placement** to **General** or **Romance** to override its
  genre, or choose **Automatic** to follow its genre again.
- **Split the General ranking** with **Rank Anime and Manga separately**. This option is
  off by default. When enabled with the Romance category, Anime, Manga, and Romance each
  have their own numbered ranking starting at #1.
- **Track progress** in *Status*: `−` / `+`, type a number and press Enter, or
  **Mark Completed**. Titles marked completed that are still releasing stay visible in Status
  with a Completed badge until you unmark them.
- **Get recommendations** in *For You*: choose Anime / Manga / Both, optionally describe a
  mood, and press **Generate** (about 30–60 seconds on a 12B local model). Each pick comes
  from a real AniList search and is filtered against your list; **Add to Status** adds it.
- **Tune the model** in *Settings*: `num_ctx` from 2K up to 64K tokens and `keep_alive`
  (e.g. `5m`, `30m`, `1h`, `-1`). Both are sent on every Ollama chat call.
- **Back up your data** any time with *Settings → Export JSON backup*.

### AI tool functions

The chat model can call exactly these functions (implemented in `backend/app/tools.py`):

| Tool | Purpose |
| --- | --- |
| `get_my_watching_list(media_type=None)` | Active / unfinished entries with progress. |
| `get_my_rankings(media_type=None, limit=50)` | Ranked list with positions and notes. |
| `get_upcoming_releases(days=30)` | Next airing episodes for active entries. |
| `search_anilist(query, media_type=None)` | Cached AniList metadata search. |
| `add_or_update_entry(title, media_type=None, progress=None, user_completed=None, liked_notes=None, disliked_notes=None)` | Add from AniList or update an entry. |
| `set_rank(title, rank_position)` | Move an entry to an exact numbered rank. |

## Run from source (development)

Requirements:

| Tool | Version | Notes |
| --- | --- | --- |
| [Python](https://www.python.org/downloads/) | 3.10+ (tested on 3.12) | Tick **"Add python.exe to PATH"** during install. |
| [Node.js](https://nodejs.org/) | 18+ (tested on 26) | Includes `npm`. |
| [Ollama](https://ollama.com/download) | current | Must be running locally (`ollama serve`). |

The default model is `gemma4:12b` (tool calling). Any tool-capable Ollama model works —
`qwen3.5:9b` is tested too.

1. Clone the repo and install Ollama + at least one model:
   ```bash
   git clone https://github.com/Kerveros156/anime-tracker.git
   cd anime-tracker
   ollama pull gemma4:12b
   ```
2. **Windows:** double-click **`start.bat`** (or run the desktop window directly with
   `.venv\Scripts\python.exe backend\launcher.py` after the first launch has created the
   virtualenv). **macOS / Linux:** `chmod +x start.sh backup.sh && ./start.sh`.

The first `start.bat` launch creates a private Python environment (`.venv`), installs the
backend and frontend dependencies, starts both servers and opens
**http://127.0.0.1:5173** in your browser. Later launches skip the install step and start in
a few seconds. Keep the console window open while using the source launcher; press `Ctrl+C`
there to stop everything. Source-mode data lives in `./tracker.db` in the project folder.

### Configuration (optional, source mode)

Copy `.env.example` to `.env` and edit any value:

| Variable | Default | Meaning |
| --- | --- | --- |
| `API_PORT` | `8000` | Local FastAPI port (the frontend proxies `/api` to it). |
| `WEB_PORT` | `5173` | Local Vite dev-server port — the URL you open. |
| `OLLAMA_URL` | `http://localhost:11434` | Ollama endpoint. |
| `TRACKER_DB_PATH` | `./tracker.db` | SQLite database location. |
| `NO_OPEN` | `0` | Set to `1` to stop `start.bat` / `start.sh` opening the browser. |
| `AUTO_BACKUP` | `1` | Set to `0` to skip the automatic GitHub backup on startup. |
| `ANIME_TRACKER_DATA_DIR` | `%LOCALAPPDATA%\AnimeTracker` (installed app) | Override the data folder (used for testing). |
| `ANIME_TRACKER_ALLOW_SELF_UPDATE` | `0` | Set to `1` in source mode to test the self-update flow. |
| `ANIME_TRACKER_REPO` | `Kerveros156/anime-tracker` | GitHub repo (`owner/name`) used for update checks. |

### Building the Windows installer

On Windows with Python 3.12 and Node.js installed:

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r backend\requirements-build.txt
powershell -ExecutionPolicy Bypass -File scripts\build-installer.ps1
```

The script builds the frontend, packages the app with PyInstaller (onedir), fetches the
WebView2 bootstrapper and compiles `installer\AnimeTracker.iss` with Inno Setup 6.7
installed into `.tools\innosetup` automatically. Output:

- `packaging\release\AnimeTracker-Setup.exe` — the installer (Ollama is downloaded at
  install time, so the setup itself stays small).
- `packaging\release\SHA256SUMS.txt` — `<sha256>  AnimeTracker-Setup.exe`.

Pushing a `v*` tag (for example `v1.1.2`) runs `.github/workflows/release.yml`, which builds
the installer on a clean `windows-latest` runner, generates the changelog from commits since
the previous tag and publishes both to GitHub Releases. The changelog is shown directly in
the app's update dialog, so users don't need to open GitHub to read it. If a release for the
tag already has an `AnimeTracker-Setup.exe` asset, the workflow leaves it untouched.

### Tests

The backend has an offline test suite (no Ollama or AniList calls, temporary database):

```bat
.venv\Scripts\python.exe -m pytest backend\tests
```

On macOS/Linux use `.venv/bin/python -m pytest backend/tests`.

### Development backup

Source checkouts on the development machine can back up the project to the public repository
`https://github.com/Kerveros156/anime-tracker` with `backup.bat` / `./backup.sh` (or
`node scripts/github-backup.mjs`); `start.bat` also runs it in the background unless
`AUTO_BACKUP=0`. It never uploads `tracker.db*`, `.env`, `.venv/`, `node_modules/`,
`frontend/dist/` or build outputs, and it uses your normal Git credential manager — the
scripts never store or print passwords.

## Project structure

```
backend/
  app/
    main.py            FastAPI routes (/api/...) + bundled UI serving
    entries.py         ranked list, progress, Status rules
    tools.py           the six Ollama tool functions
    chat.py            streaming chat + tool loop
    recommendations.py two-stage recommendation pipeline
    anilist.py         cached AniList GraphQL client
    ollama_client.py   Ollama transport, VRAM unload/switch
    ollama_service.py  engine status/warmup/start helpers
    models.py          model catalog, hardware detection, pull streaming
    updates.py         GitHub release checks + self-update helper
    db.py, settings.py, schemas.py, prompts.py, config.py, errors.py
  launcher.py          native desktop window launcher (PyInstaller entry logic)
  tests/               offline pytest suite
  requirements.txt / requirements-dev.txt / requirements-build.txt
frontend/
  src/                 React 18 + Vite + Tailwind UI
    App.jsx            state wiring, onboarding, updates, model switching
    components/        ChatView, MyListView, StatusView, ..., ModelPickerModal, UpdateBanner
  dist/                production build (generated, ignored by git)
packaging/
  AnimeTracker.spec    PyInstaller onedir spec (exe icon + version resource)
  entry.py             tiny PyInstaller entry point
installer/
  AnimeTracker.iss     Inno Setup per-user installer script
scripts/
  build-installer.ps1  one-command installer build + checksums
  make-icon.py         generates assets/icon.png + assets/icon.ico
  start.mjs            source launcher (also runs the GitHub backup)
  github-backup.mjs    auto-commit + push backup
assets/                app icons
start.bat / start.sh   source launcher
backup.bat / backup.sh development backup on demand
.github/workflows/release.yml  tag-triggered installer release
```

## Troubleshooting

- **SmartScreen says "Windows protected your PC"** — click **More info → Run anyway**.
  The app is free and unsigned; you can verify the download with `SHA256SUMS.txt` from the
  release page.
- **"Ollama is offline" banner** — start Ollama (the desktop app or `ollama serve`), or press
  **Start Ollama** in the banner; the page also reconnects automatically. If Ollama isn't
  installed, run `AnimeTracker-Setup.exe` again or install it from
  [ollama.com/download](https://ollama.com/download).
- **"Model … isn't installed" / no models listed** — open the model picker (*Install a
  model* or *Settings → AI models*) and download one; or run `ollama pull <model>`.
- **A model download fails** — check the internet connection and free disk space, then press
  **Install** again. Already-downloaded layers are reused.
- **Window is blank or falls back to the browser** — the WebView2 Runtime is missing or
  broken; re-run `AnimeTracker-Setup.exe` (it installs WebView2 silently) or install
  [WebView2 Runtime](https://developer.microsoft.com/microsoft-edge/webview2/). You can
  force the browser with `AnimeTracker.exe --browser`.
- **Port already in use (source mode)** — an older instance may still be running, or change
  `API_PORT` / `WEB_PORT` in `.env`. The installed app picks a free port automatically.
- **Chat says the model doesn't support tools** — use a tool-capable model such as
  `gemma4:12b`, `qwen3.5:9b` or `qwen3.5:4b`.
- **Out of memory / very slow generation** — pick a smaller model, lower `num_ctx` in
  *Settings & Sync* (8K or 16K), or unload other models.
- **Vite fails to start after `npm install` blocked esbuild's postinstall script (source
  mode)** — run `npm install-scripts approve esbuild` in `frontend/` (or `npm rebuild
  esbuild`), then start again.
- **An update says it failed** — the app keeps running on the current version and shows the
  error; download `AnimeTracker-Setup.exe` from the release page and run it manually. Your
  data is kept.
- **Developer backup failed** — files are still saved locally. Run `backup.bat` /
  `./backup.sh` to see the error; it is usually a login or remote issue (`git push` from a
  terminal).
