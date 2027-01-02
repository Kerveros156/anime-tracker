# Anime Tracker for Android

A small companion app that tracks AnimePahe and WeebCentral pages on your phone
and syncs them to your desktop Anime Tracker when it is next opened. It does
not need the desktop app to run in the background, and it does not use any
cloud service or relay.

## What it includes

- Native tracker UI matching the desktop app's Editorial design (warm paper,
  ink borders, Bricolage Grotesque / DM Sans / JetBrains Mono, vermilion wax
  seal) without the desktop's AI features.
- **My List** tab with ranked cards, covers, search/filter controls, progress
  and season chips, and **Watch Ep n** / **Read Ch n** actions that open the
  matching page. **Status** tab shows active, unfinished titles with behind
  counts and progress bars. Pairing, settings, add-title and browser menus use
  matching bottom sheets, and a dark bottom navigation bar switches between
  My List, Status, Browse, and Settings.
- Built-in GeckoView browser with a paper toolbar, loading progress bar, tabs,
  fullscreen video, ad/popup hiding, and a page overlay for confirmations,
  manual marks, and undo.
- Automatic app updates from the paired desktop: every build gets a new
  version code and an `app-debug.json` manifest (size + SHA-256). While the
  phone is paired, the app checks the desktop for a newer APK, downloads it
  over the same LAN/Tailscale connection, verifies the checksum, and opens
  Android's update installer. Interrupted downloads resume with HTTP Range
  requests, a verified download is remembered across app restarts, and a
  previous version is not offered again after you choose Later or cancel the
  installer (new builds still prompt). **Settings -> App update** also has a
  manual **Check for updates** button.
- Shared tracking content script from `../mobile-extension/` (copied into
  `app/src/main/assets/extension/`).
- Durable SQLite outbox and response cache with offline coalescing.
- Background retry via a low-priority foreground service while the outbox is
  non-empty, plus periodic WorkManager sync as a fallback.
- Same pairing security as the extension: the desktop's separate mobile
  listener requires a per-device bearer token; the token stays in native code
  and is never exposed to pages.

## Build

Requirements:

- JDK 17
- Android SDK with platform 35 and build-tools
- Gradle 8.9 (or open `android/` in Android Studio)

Set `ANDROID_HOME` (or create `local.properties` with `sdk.dir=...`) and run:

```powershell
gradle assembleDebug
```

The debug APK is written to:

```text
app/build/outputs/apk/debug/app-debug.apk
```

Install it on an Android 7.0+ phone with `adb install -r app/build/outputs/apk/debug/app-debug.apk`
or by copying the APK to the phone and allowing installs from unknown sources.

GeckoView is pinned to `142.0.20250827004350` because newer GeckoView releases
require a newer compile SDK than 35. The APK includes only the ARM ABIs used
by real phones (`arm64-v8a` and `armeabi-v7a`), which cuts the APK roughly in
half compared with bundling emulator x86 libraries; use an ARM emulator image
or add the x86 filters back temporarily if you need to test on an x86
emulator.

## Use

1. On the desktop, open **Settings -> Phone tracking** and enable it.
2. Generate a pairing code and note one of the shown URLs (Tailscale is
   recommended; plain home Wi-Fi works only on a trusted network).
3. In the Android app, tap **Pair with desktop** and enter the URL and code.
4. Tap a title's action button to open the next episode/chapter, or use
   **Add title** to find and add a new series in the built-in browser.
5. Use the bottom navigation for **My List**, **Status**, **Browse** (opens
   the tracked sites), and **Settings** (server address, connection test,
   pairing, or unpairing). The sync icon in the top bar flushes the queue
   immediately.

Anything viewed while the desktop app is closed stays in the phone's queue.
The phone retries in the background and syncs automatically when the desktop
app opens again. Android may delay background retries under battery
optimization; opening the app and tapping the sync icon always flushes the
queue immediately.
