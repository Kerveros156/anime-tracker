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

### Phone tracking (Android)

Phone tracking is optional. It uses the same matching, progress, undo, and season handling as **Watch** / **Read** on the desktop, but runs from a Firefox on Android extension that sends observations to your PC. Your phone must be able to reach your PC.

**1. Enable phone tracking on the PC**

1. Open **Settings → Watch & Read tracking** and turn on tracking.
2. In **Settings → Phone tracking**, choose **Enable phone tracking**. The app starts a separate phone API on port `8765` by default. It does not expose the desktop app API, and every phone request needs its own paired device token.
3. Allow Python through Windows Firewall for **Private** networks if prompted, or add an inbound rule for TCP `8765` on your home network.

**2. Install the extension on Android**

The extension lives in [`mobile-extension/`](mobile-extension/). Package its files into an `.xpi` (the files must be at the zip root, next to `manifest.json`):

```powershell
Compress-Archive -Path mobile-extension\* -DestinationPath AnimeTrackerPhoneTracking.zip -Force
Rename-Item AnimeTrackerPhoneTracking.zip AnimeTrackerPhoneTracking.xpi
```

These local builds are not signed yet. Firefox for Android only installs signed extensions from AMO by default, so use **Firefox Nightly** to install this file: tap the Firefox logo five times in **Settings → About Firefox Nightly** to unlock the hidden menu, then open **Settings → Install extension from file** and pick the saved `.xpi`. (If your build exposes `xpinstall.signatures.required` in `about:config`, set it to `false` first.) After installing, open the extension's **Options** page to pair it.

**3. Connect and pair**

Use one of the addresses shown under **Settings → Phone tracking**.

- **Tailscale (recommended):** install Tailscale on the PC and phone and sign in to the same tailnet. Enter the PC's Tailscale address shown in Settings (for example `http://100.x.x.x:8765`). Tailscale encrypts the traffic between your devices. For HTTPS, you can instead run `tailscale serve --bg 8765` and use the `https://<machine>.<tailnet>.ts.net` URL in the extension.
- **Plain home Wi-Fi (insecure fallback):** only on a trusted home network, enter the `http://192.168.x.x:8765` address shown in Settings. This connection is not encrypted, so do not use it on public or untrusted Wi-Fi.

In **Settings → Phone tracking**, choose **Generate pairing code**, then enter the desktop URL, that one-time code (valid for 10 minutes), and an optional phone name in the extension's Options page and press **Pair**. The extension stores the device token in its own extension storage; pages never receive it.

**Using it**

Open AnimePahe or Weeb Central normally in Firefox and log in or complete Cloudflare checks yourself; the extension does not bypass either. It detects episodes/chapters, tracks video completion on AnimePahe, and marks a manga chapter only after you reach the end. A small **AT** chip on the page lets you mark the current episode/chapter manually or review progress. If the phone is offline, observations wait in the extension's queue and retry later. Pairings can be revoked at any time under **Settings → Phone tracking**; revoking a phone invalidates its token immediately. Removing **Watch & Read tracking** also deletes phone pairings, queued-event history, and progress epochs, while keeping your list and saved progress.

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
