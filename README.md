# Anime Tracker

A 100% free, local-first anime & manga tracker for your PC. Your list, notes, chat
history and AI models stay on your machine — no accounts, no subscriptions, no API keys.

- **Home (AI chat)** — talk to a local Ollama model that can read your list, search AniList,
  update progress/notes and change ranks through real tool calls.
- **My List** — strict numbered ranking with drag-and-drop reordering, direct rank editing,
  All / Anime / Manga filters, and a detail view for progress and notes.
- **Status** — only active / unfinished titles, with `−` / `+` progress, direct episode or
  chapter input, and **Mark Completed**.
- **Recommendations** — the model reads your rankings and notes, plans searches, pulls real
  unseen titles from AniList, then ranks them and explains why each one fits you.
- **Settings & Sync** — context window (`num_ctx`) and `keep_alive`, AniList refresh, and a
  one-click JSON export of everything.
- **Model control** — switch installed Ollama models from the header, pin a default, watch
  live VRAM usage and unload a model with one click (switching automatically unloads the
  previous model).

## Requirements

| Tool | Version | Notes |
| --- | --- | --- |
| [Python](https://www.python.org/downloads/) | 3.10+ (tested on 3.12) | Tick **"Add python.exe to PATH"** during install. |
| [Node.js](https://nodejs.org/) | 18+ (tested on 26) | Includes `npm`. |
| [Ollama](https://ollama.com/download) | current | Must be running locally (`ollama serve`). |

The default model is `gemma4:12b` (tool calling). Any tool-capable Ollama model works —
`qwen3.5:9b` is tested too.

## Setup (Windows)

1. Install Python, Node.js and Ollama (links above).
2. Download at least one tool-capable model (once, in a terminal):
   ```bat
   ollama pull gemma4:12b
   ```
   Make sure Ollama is running — the Ollama desktop app does this for you, or run
   `ollama serve` in its own terminal.
3. Double-click **`start.bat`** in this folder (or run it from a terminal).

The first launch creates a private Python environment (`.venv`), installs the backend and
frontend dependencies, starts both servers, and opens **http://127.0.0.1:5173** in your
browser. Later launches skip the install step and start in a few seconds. Keep the console
window open while you use the app; press `Ctrl+C` there to stop everything.

### macOS / Linux

The same launcher works from a terminal:

```bash
chmod +x start.sh backup.sh
./start.sh
```

### Opening the app again later

- **Windows:** double-click `start.bat`.
- **macOS / Linux:** run `./start.sh`.
- Ollama must be running for chat, recommendations and VRAM controls. The app still works
  for browsing/editing your list when Ollama is offline, and shows a banner with the exact
  `ollama serve` / `ollama pull <model>` command it needs.

## Using it

- **Pick a model** from the dropdown in the header. Clicking a model unloads the previously
  loaded one so only one sits in VRAM. **Set as Default** remembers it in SQLite; the header
  pill shows what is currently loaded and **Unload** frees the VRAM immediately.
- **Add titles** in *My List*: search AniList and hit **Add**, or use **Add manually**.
  Click a row to edit progress, completion, liked/disliked notes, or remove it.
- **Rank** by dragging rows or clicking the rank number; every add lands at the bottom and
  drops into the strict 1..N order.
- **Track progress** in *Status*: `−` / `+`, type a number and press Enter, or
  **Mark Completed**. Titles marked completed that are still releasing stay visible in Status
  with a Completed badge until you unmark them.
- **Get recommendations** in *For You*: choose Anime / Manga / Both, optionally describe a
  mood, and press **Generate** (about 30–60 seconds on a 12B local model). Each pick comes
  from a real AniList search and is filtered against your list; **Add to Status** adds it.
- **Tune the model** in *Settings*: `num_ctx` from 2K up to 64K tokens and `keep_alive`
  (e.g. `5m`, `30m`, `1h`, `-1`). Both are sent on every Ollama chat call.
- **Back up your data** any time with *Settings → Export JSON backup* (also available at
  `http://127.0.0.1:8000/api/export`).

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

## Configuration (optional)

Copy `.env.example` to `.env` and edit any value:

| Variable | Default | Meaning |
| --- | --- | --- |
| `API_PORT` | `8000` | Local FastAPI port (the frontend proxies `/api` to it). |
| `WEB_PORT` | `5173` | Local Vite dev-server port — the URL you open. |
| `OLLAMA_URL` | `http://localhost:11434` | Ollama endpoint. |
| `TRACKER_DB_PATH` | `./tracker.db` | SQLite database location. |
| `NO_OPEN` | `0` | Set to `1` to stop `start.bat` / `start.sh` opening the browser. |
| `AUTO_BACKUP` | `1` | Set to `0` to skip the automatic GitHub backup on startup. |

## Data & backups

- **Local database:** everything you track lives in `tracker.db` in this folder (WAL mode;
  `tracker.db-wal` / `tracker.db-shm` may appear next to it). It is git-ignored.
- **JSON export:** *Settings → Export JSON backup* downloads your entries, notes, chat
  history, cached recommendations and settings as one portable JSON file.
- **GitHub backup (automatic):** this project is backed up to the private repository
  **https://github.com/Kerveros156/anime-tracker**. Each time the app starts, `start.bat` /
  `start.sh` runs `scripts/github-backup.mjs --quiet` in the background, which commits any
  changed project files and pushes them (a failed backup never blocks the app). You can run
  the same backup manually at any time by double-clicking **`backup.bat`** — or `./backup.sh`
  on macOS/Linux — or with `node scripts/github-backup.mjs`.

To check that your latest changes reached GitHub, open the repository in a browser or run
`git log --oneline -3` / `git status` in this folder.

### What is (and isn't) uploaded

| Backed up to GitHub | Never uploaded |
| --- | --- |
| App code (`backend/`, `frontend/src/`, `scripts/`, start & backup scripts) | `tracker.db*` (your list, notes, chat history) |
| `README.md`, `.env.example`, `.gitignore` | `.env` and any secrets |
| Dependency manifests (`requirements*.txt`, `package.json`, `package-lock.json`) | `.venv/`, `frontend/node_modules/`, `frontend/dist/` |
| | Local JSON exports / backups |

Your personal tracker data stays on this PC by design. To move it to another computer, use
**Export JSON backup** (or copy `tracker.db` manually).

### Setting the GitHub repo up on another machine (or after re-cloning)

```bash
git clone https://github.com/Kerveros156/anime-tracker.git
cd anime-tracker
# install Python, Node.js and Ollama as described above, then:
./start.sh        # or start.bat on Windows
```

If the folder ever loses its git remote, re-attach it from inside the project folder:

```bash
git init -b main
git remote add origin https://github.com/Kerveros156/anime-tracker.git
git add -A && git commit -m "Initial backup"
git push -u origin main
```

Credentials come from your normal Git credential manager (`git credential`); the backup
scripts never store or print passwords.

## Tests

The backend has a small offline test suite (no Ollama or AniList calls, temporary database):

```bat
.venv\Scripts\python.exe -m pytest backend\tests
```

On macOS/Linux use `.venv/bin/python -m pytest backend/tests` (run it once from the
`backend` folder if you prefer `pytest.ini` defaults).

## Project structure

```
backend/
  app/
    main.py            FastAPI routes (/api/...)
    entries.py         ranked list, progress, Status rules
    tools.py           the six Ollama tool functions
    chat.py            streaming chat + tool loop
    recommendations.py two-stage recommendation pipeline
    anilist.py         cached AniList GraphQL client
    ollama_client.py   Ollama transport, VRAM unload/switch
    db.py, settings.py, schemas.py, prompts.py, config.py, errors.py
  tests/               offline pytest suite
  requirements.txt
frontend/
  src/                 React 18 + Vite + Tailwind UI
    App.jsx            state wiring, polling, model switching
    components/        ChatView, MyListView, StatusView, RecommendationsView, ...
frontend/dist/         optional production build (`npm run build --prefix frontend`)
scripts/
  start.mjs            one-command launcher (also runs the GitHub backup)
  github-backup.mjs    auto-commit + push backup
start.bat / start.sh   launch the app
backup.bat / backup.sh run a backup on demand
tracker.db             your local data (created on first launch, ignored by git)
```

## Troubleshooting

- **"Ollama is offline" banner** — start Ollama (`ollama serve` or the desktop app), then
  press **Retry**. The page also reconnects automatically.
- **"Model … isn't installed" banner** — run `ollama pull <model>` or pick an installed
  model from the header dropdown. A missing model can be set as default; the app will simply
  wait until it is installed.
- **Port already in use** — an older instance may still be running (open
  http://127.0.0.1:5173), or change `API_PORT` / `WEB_PORT` in `.env`.
- **Chat says the model doesn't support tools** — use a tool-capable model such as
  `gemma4:12b` or `qwen3.5:9b`.
- **Out of memory / very slow generation** — lower `num_ctx` in *Settings & Sync* (8K or
  16K), unload other models, or use a smaller model.
- **Vite fails to start after `npm install` blocked esbuild's postinstall script** — run
  `npm install-scripts approve esbuild` in `frontend/` (or `npm rebuild esbuild`), then start
  again.
- **Backup failed** — your files are still saved locally. Run `backup.bat` / `./backup.sh`
  to see the error; it is usually a login or remote issue (`git push` from a terminal).
