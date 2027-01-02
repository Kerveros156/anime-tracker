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

Phone tracking is optional. It uses the same matching, progress, undo, and season handling as **Watch** / **Read** on the desktop, but runs from the dedicated Android app (or the optional Firefox extension). Your phone must be able to reach your PC. The desktop app does not need to stay open in the background: pages you watch or read are saved on the phone and sync the next time the desktop app opens.

**1. Enable phone tracking on the PC**

1. Open **Settings → Watch & Read tracking** and turn on tracking.
2. In **Settings → Phone tracking**, choose **Enable phone tracking**. The app starts a separate phone API on port `8765` by default. It does not expose the desktop app API, and every phone request needs its own paired device token.
3. Allow Python through Windows Firewall for **Private** networks if prompted, or add an inbound rule for TCP `8765` on your home network.

**2. Install the Android app (recommended)**

1. Build the APK from `android/` with JDK 17 and Android SDK 35 (see [`android/README.md`](android/README.md)), or use the debug APK already built at `android/app/build/outputs/apk/debug/app-debug.apk`.
2. Copy the APK to your phone and allow installing from unknown sources when prompted. Android 7.0 or newer is required.
3. Open **Anime Tracker**, tap **Pair with desktop**, and enter the desktop URL and the one-time pairing code (valid for 10 minutes). The phone stores its device token only inside the app; web pages never receive it.
4. The home screen lists your titles with **Watch EP n** / **Read Ch n** buttons that open the correct episode or chapter in the built-in browser. Use **+ Add title** to search AnimePahe or WeebCentral and add a new series, **Tabs** to manage tabs, and the toolbar back button to navigate.

While the desktop app is closed, observations are kept in an on-phone SQLite queue. The app shows a low-priority "waiting for desktop" notification and retries automatically (with a WorkManager fallback) until the desktop app is opened and accepts the queue. Watching/reading pages can still be browsed offline; progress, chapter-end dwell, one-unit undo, season links, and AnimePahe numbering match the desktop behavior. A **Sync now** button is available on the home screen.

Once paired, the phone also checks the desktop app for newer Android builds over the same connection. The desktop serves its latest `android/app/build/outputs/apk/debug/app-debug.apk` (with its SHA-256 manifest), and the phone downloads it, verifies the checksum, and opens Android's update prompt. The first update asks once for permission to install updates from Anime Tracker; later updates need only the standard confirmation. You can also tap **Settings → App update → Check for updates**.

**3. Connect and pair**

Use one of the addresses shown under **Settings → Phone tracking**.

- **Tailscale (recommended):** install Tailscale on the PC and phone and sign in to the same tailnet. Enter the PC's Tailscale address shown in Settings (for example `http://100.x.x.x:8765`). Tailscale encrypts the traffic between your devices. For HTTPS, you can instead run `tailscale serve --bg 8765` and use the `https://<machine>.<tailnet>.ts.net` URL.
- **Plain home Wi-Fi (insecure fallback):** only on a trusted home network, enter the `http://192.168.x.x:8765` address shown in Settings. This connection is not encrypted, so do not use it on public or untrusted Wi-Fi.

Pairings can be revoked at any time under **Settings → Phone tracking**; revoking a phone invalidates its token immediately. Removing **Watch & Read tracking** also deletes phone pairings, queued-event history, and progress epochs, while keeping your list and saved progress.

**Optional: Firefox extension**

The extension lives in [`mobile-extension/`](mobile-extension/). It is an alternative for Firefox on Android. Package its files into an `.xpi` (the files must be at the zip root, next to `manifest.json`):

```powershell
Compress-Archive -Path mobile-extension\* -DestinationPath AnimeTrackerPhoneTracking.zip -Force
Rename-Item AnimeTrackerPhoneTracking.zip AnimeTrackerPhoneTracking.xpi
```

These local builds are not signed yet. Firefox for Android only installs signed extensions from AMO by default, so use **Firefox Nightly** to install this file: tap the Firefox logo five times in **Settings → About Firefox Nightly** to unlock the hidden menu, then open **Settings → Install extension from file** and pick the saved `.xpi`. (If your build exposes `xpinstall.signatures.required` in `about:config`, set it to `false` first.) After installing, open the extension's **Options** page to pair it with the same desktop URL and pairing code. Open AnimePahe or Weeb Central normally in Firefox and log in or complete Cloudflare checks yourself; the extension does not bypass either.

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
