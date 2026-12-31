# Anime Tracker

A free, local-first anime and manga tracker. Rank your favorites, track episodes and chapters, and get recommendations from a local Ollama model. Your list, notes, and chat history are stored on your PC.

## Install on Windows

1. Download `AnimeTracker-Setup.exe` from [GitHub Releases](https://github.com/Kerveros156/anime-tracker/releases/latest).
2. Run the installer and open Anime Tracker from the Start menu. Setup can install Ollama and WebView2 if needed.
3. To use chat and recommendations, pick a model in the app. You can also choose **Decide later**.

Check for app updates under **Settings → Updates**. Your saved data stays in place during updates.

## Using the app

- **My List** lets you add titles from AniList or enter them manually. Drag rows to reorder them or click a rank to enter a number. Anime use English titles when available.
- **Status** shows titles you’re watching or reading and lets you update progress. Linked seasons (including short TV), story-continuation movies, and main-story specials share one checklist. OVAs stay separate.
- **Home** lets you ask about your list or update it through local AI chat. **Recommendations** suggests titles from AniList based on your rankings and notes.

For ongoing manga, Tracker checks linked publisher listings and falls back to MangaDex chapter metadata for verified catalog matches. Dates appear when a publisher supplies them. **Settings → Refresh AniList Data** updates saved titles and rechecks ongoing manga chapter counts.

### Romance rankings

Turn on **Treat romance as a separate category** in **Settings → Rankings** for **General** and **Romance** rankings. Romance includes both anime and manga. Set a title’s **Romance placement** in its details to override its genre.

To give **Anime**, **Manga**, and **Romance** their own numbered lists, turn on **Rank Anime and Manga separately**. Each list starts at #1.

## Your data

The Windows app stores its database at `%LOCALAPPDATA%\AnimeTracker\tracker.db`. When running from source, the database defaults to `tracker.db` in the project folder. Use **Settings → Export JSON backup** to save a copy of your list and settings.

## Run from source

Install Python 3.10+ and Node.js 18+. For chat and recommendations, run [Ollama](https://ollama.com/download) locally and install a model through the app.

```bash
git clone https://github.com/Kerveros156/anime-tracker.git
cd anime-tracker
```

- **Windows:** run `start.bat`.
- **macOS or Linux:** run `bash start.sh`.

The launcher installs dependencies and opens the app at [http://127.0.0.1:5173](http://127.0.0.1:5173). To configure ports or the database location, copy [`.env.example`](.env.example) to `.env`. Set `AUTO_BACKUP=0` to skip the launcher’s automatic Git commit and push.

### Tests and installer builds

With the project’s virtual environment active, install the development dependencies and run the offline backend tests.

```sh
python -m pip install -r backend/requirements-dev.txt
python -m pytest backend/tests
```

On Windows, install [`backend/requirements-build.txt`](backend/requirements-build.txt) into `.venv` and run [`scripts/build-installer.ps1`](scripts/build-installer.ps1) to build the installer in `packaging/release/`. GitHub Actions also builds and publishes the installer when a `v*` tag is pushed.
