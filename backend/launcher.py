"""Desktop launcher for Anime Tracker.

Starts the local FastAPI backend on an ephemeral loopback port, opens a native
pywebview (WebView2 / EdgeChromium) window, and shuts everything down cleanly
when the window closes. Falls back to the default browser if WebView2 is not
available. Used as the PyInstaller entry point for the installed desktop app;
can also be run from a source checkout with ``python backend/launcher.py``.
"""

from __future__ import annotations

import argparse
import ctypes
import hashlib
import json
import logging
import os
import socket
import sys
import threading
import time
import traceback
import urllib.request
import webbrowser
from datetime import datetime, timezone
from logging.handlers import RotatingFileHandler
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app import config  # noqa: E402

APP_TITLE = "Anime Tracker"
WEBVIEW2_CLIENT_GUID = "{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"

_mutex_handle: int | None = None


# ---------------------------------------------------------------------------
# Logging + small Win32 helpers
# ---------------------------------------------------------------------------


def setup_logging() -> Path:
    data = config.data_dir()
    logs_dir = data / "logs"
    logs_dir.mkdir(parents=True, exist_ok=True)
    log_path = logs_dir / "anime-tracker.log"

    root = logging.getLogger()
    root.setLevel(logging.INFO)
    formatter = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    already = any(isinstance(handler, RotatingFileHandler) for handler in root.handlers)
    if not already:
        file_handler = RotatingFileHandler(log_path, maxBytes=1_500_000, backupCount=2, encoding="utf-8")
        file_handler.setFormatter(formatter)
        root.addHandler(file_handler)
        if not config.is_frozen() and sys.stderr is not None:
            stream_handler = logging.StreamHandler()
            stream_handler.setFormatter(formatter)
            root.addHandler(stream_handler)
    # Send uvicorn's loggers through our root handlers too.
    for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        logger = logging.getLogger(name)
        logger.handlers = []
        logger.propagate = True
    return log_path


def show_error_box(title: str, message: str) -> None:
    if sys.platform == "win32":
        try:
            ctypes.windll.user32.MessageBoxW(None, message, title, 0x10)
            return
        except Exception:
            pass
    if sys.stderr is not None:
        print(f"{title}: {message}", file=sys.stderr)


def _acquire_single_instance() -> bool:
    """Return False when another Anime Tracker instance already owns this data dir."""

    global _mutex_handle
    if sys.platform != "win32":
        return True
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateMutexW.restype = ctypes.c_void_p
    kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_bool, ctypes.c_wchar_p]
    digest = hashlib.sha1(str(config.data_dir()).lower().encode("utf-8")).hexdigest()[:16]
    name = f"Local\\AnimeTrackerDesktop-{digest}"
    handle = kernel32.CreateMutexW(None, False, name)
    if not handle:
        return True
    if ctypes.get_last_error() == 183:  # ERROR_ALREADY_EXISTS
        try:
            kernel32.CloseHandle(ctypes.c_void_p(handle))
        except Exception:
            pass
        return False
    _mutex_handle = handle
    return True


def _focus_existing_window() -> None:
    if sys.platform != "win32":
        return
    try:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        user32.FindWindowW.restype = ctypes.c_void_p
        user32.FindWindowW.argtypes = [ctypes.c_wchar_p, ctypes.c_wchar_p]
        deadline = time.time() + 6.0
        while time.time() < deadline:
            hwnd = user32.FindWindowW(None, APP_TITLE)
            if hwnd:
                user32.ShowWindow(ctypes.c_void_p(hwnd), 9)  # SW_RESTORE
                try:
                    user32.SetForegroundWindow(ctypes.c_void_p(hwnd))
                except Exception:
                    pass
                return
            time.sleep(0.25)
    except Exception:
        pass


def _webview2_runtime_path() -> str | None:
    """Locate the Edge WebView2 Evergreen Runtime.

    Returns ``""`` when the standard registry entries are present (let
    WebView2 pick the runtime itself), the explicit runtime folder when only
    the files exist (some Windows images ship WebView2 without the EdgeUpdate
    registry keys), or ``None`` when no runtime is available.
    """

    if sys.platform != "win32":
        return ""
    try:
        import winreg
    except ImportError:
        return None

    registry_roots = [
        (winreg.HKEY_LOCAL_MACHINE, rf"SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\{WEBVIEW2_CLIENT_GUID}"),
        (winreg.HKEY_LOCAL_MACHINE, rf"SOFTWARE\Microsoft\EdgeUpdate\Clients\{WEBVIEW2_CLIENT_GUID}"),
        (winreg.HKEY_CURRENT_USER, rf"SOFTWARE\Microsoft\EdgeUpdate\Clients\{WEBVIEW2_CLIENT_GUID}"),
        (winreg.HKEY_CURRENT_USER, rf"SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\{WEBVIEW2_CLIENT_GUID}"),
    ]
    for root, subkey in registry_roots:
        try:
            with winreg.OpenKey(root, subkey) as key:
                pv, _ = winreg.QueryValueEx(key, "pv")
                if pv and str(pv) not in ("", "0.0.0.0"):
                    return ""
        except OSError:
            continue

    bases = [
        os.environ.get("ProgramFiles(x86)"),
        os.environ.get("ProgramFiles"),
        os.environ.get("LOCALAPPDATA"),
    ]
    best: tuple[tuple[int, ...], str] | None = None
    for base in bases:
        if not base:
            continue
        folder = Path(base) / "Microsoft" / "EdgeWebView" / "Application"
        try:
            if not folder.is_dir():
                continue
            for child in folder.iterdir():
                if not (child.is_dir() and (child / "msedgewebview2.exe").is_file()):
                    continue
                try:
                    version_key = tuple(int(part) for part in child.name.split("."))
                except ValueError:
                    version_key = (0,)
                if best is None or version_key > best[0]:
                    best = (version_key, str(child))
        except OSError:
            continue
    return best[1] if best else None


# ---------------------------------------------------------------------------
# Local backend
# ---------------------------------------------------------------------------


def start_server(port: int = 0):
    """Run uvicorn in a daemon thread on 127.0.0.1 and wait until it answers."""

    import uvicorn

    from app.main import app as fastapi_app

    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", int(port)))
    sock.listen(128)
    bound_port = sock.getsockname()[1]
    url = f"http://127.0.0.1:{bound_port}"

    uv_config = uvicorn.Config(
        fastapi_app,
        log_config=None,
        access_log=False,
        log_level="warning",
        lifespan="on",
    )
    server = uvicorn.Server(uv_config)
    thread = threading.Thread(
        target=server.run, kwargs={"sockets": [sock]}, name="anime-tracker-server", daemon=True
    )
    thread.start()

    deadline = time.time() + 30.0
    while time.time() < deadline:
        if getattr(server, "started", False):
            break
        if not thread.is_alive():
            raise RuntimeError("The local server stopped during startup. Check the log for details.")
        try:
            with urllib.request.urlopen(url + "/api/health", timeout=0.6) as response:
                if response.status == 200:
                    break
        except Exception:
            time.sleep(0.08)
    else:
        raise RuntimeError("Timed out waiting for the local server to start.")
    return fastapi_app, server, thread, sock, bound_port, url


def _instance_path() -> Path:
    return config.data_dir() / "instance.json"


def write_instance_file(port: int, url: str) -> None:
    path = _instance_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".json.tmp")
        payload = {
            "pid": os.getpid(),
            "port": port,
            "url": url,
            "version": config.APP_VERSION,
            "started_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        }
        tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        tmp.replace(path)
    except OSError:
        logging.getLogger("launcher").exception("Could not write instance.json")


def remove_instance_file() -> None:
    path = _instance_path()
    try:
        if path.is_file():
            data = json.loads(path.read_text(encoding="utf-8"))
            if int(data.get("pid") or 0) == os.getpid():
                path.unlink(missing_ok=True)
    except Exception:
        pass


def _warm_up_ollama() -> None:
    log = logging.getLogger("launcher")
    try:
        import asyncio

        from app import ollama_service

        result = asyncio.run(ollama_service.ensure_running())
        log.info("Ollama warmup: %s", result)
    except Exception:
        log.exception("Ollama warmup failed")


# ---------------------------------------------------------------------------
# Native window / browser fallback
# ---------------------------------------------------------------------------


def _icon_path() -> Path | None:
    for base in (config.bundle_dir(), config.ROOT_DIR):
        candidate = base / "assets" / "icon.ico"
        if candidate.is_file():
            return candidate
    return None


def _create_native_window(url: str, webview2_runtime: str | None = None):
    import webview

    # Let the React app's "Export JSON backup" trigger a normal Save dialog,
    # and open external links (AniList, GitHub release notes) in the system browser.
    webview.settings["ALLOW_DOWNLOADS"] = True
    webview.settings["OPEN_EXTERNAL_LINKS_IN_BROWSER"] = True
    # pywebview only looks at EdgeUpdate registry keys to decide whether to use
    # EdgeChromium. Point it at the runtime folder explicitly when the files
    # exist but those keys don't, so we never silently fall back to MSHTML.
    if webview2_runtime:
        webview.settings["WEBVIEW2_RUNTIME_PATH"] = webview2_runtime

    window = webview.create_window(
        APP_TITLE,
        url=url,
        width=1440,
        height=900,
        min_size=(1000, 660),
        background_color="#08090D",
        text_select=True,
        confirm_close=False,
    )

    def request_exit() -> None:
        try:
            window.destroy()
        except Exception:
            logging.getLogger("launcher").exception("Could not destroy the window")

    def run() -> None:
        icon = _icon_path()
        webview.start(
            gui="edgechromium" if sys.platform == "win32" else None,
            private_mode=False,
            storage_path=str(config.data_dir() / "webview"),
            icon=str(icon) if icon else None,
        )

    return run, request_exit


def _run_browser_fallback(url: str) -> None:
    log = logging.getLogger("launcher")
    log.info("Opening Anime Tracker in the default browser: %s", url)
    try:
        webbrowser.open(url)
    except Exception:
        log.exception("Could not open the default browser")
    if sys.platform == "win32":
        try:
            ctypes.windll.user32.MessageBoxW(
                None,
                "Anime Tracker is running in your web browser.\n\n"
                "You can keep using the app there. Click OK here to quit Anime Tracker.",
                APP_TITLE,
                0x40,
            )
            return
        except Exception:
            pass
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        return


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="AnimeTracker", add_help=True)
    parser.add_argument("--browser", action="store_true", help="Use the default browser instead of the native window")
    parser.add_argument("--port", type=int, default=0, help="Fixed loopback port (default: pick a free one)")
    parser.add_argument("--version", action="store_true", help="Print the app version and exit")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    raw_args = list(sys.argv[1:] if argv is None else argv)
    if "--tracking-browser" in raw_args:
        # The optional managed tracking browser re-enters the frozen app with
        # this flag (see app.tracking._spawn_browser).
        from tracking_browser import main as tracking_browser_main

        return tracking_browser_main([arg for arg in raw_args if arg != "--tracking-browser"])
    args = parse_args(argv)
    if args.version:
        if sys.stdout is not None:
            print(config.APP_VERSION)
        return 0

    data_dir = config.data_dir()
    try:
        data_dir.mkdir(parents=True, exist_ok=True)
    except OSError:
        pass
    log_path = setup_logging()
    log = logging.getLogger("launcher")
    log.info(
        "Starting %s %s (frozen=%s, data=%s, python=%s)",
        config.APP_NAME,
        config.APP_VERSION,
        config.is_frozen(),
        data_dir,
        sys.version.split()[0],
    )

    if not args.browser and not _acquire_single_instance():
        log.info("Another instance is already running; focusing it")
        _focus_existing_window()
        return 0

    fastapi_app = None
    server = None
    thread = None
    sock = None
    try:
        fastapi_app, server, thread, sock, port, url = start_server(args.port)
        log.info("Local server ready on %s (pid %s)", url, os.getpid())
        write_instance_file(port, url)

        threading.Thread(target=_warm_up_ollama, name="ollama-warmup", daemon=True).start()

        use_browser = bool(args.browser) or os.getenv("ANIME_TRACKER_BROWSER") == "1"
        webview2_runtime = _webview2_runtime_path() if sys.platform == "win32" else ""
        if not use_browser and sys.platform == "win32" and webview2_runtime is None:
            log.warning("WebView2 runtime was not detected; using the browser fallback")
            use_browser = True

        if not use_browser:
            try:
                run_window, request_exit = _create_native_window(url, webview2_runtime or None)
                setattr(fastapi_app.state, "request_exit", request_exit)
                run_window()
            except Exception:
                log.exception("Native window failed; falling back to the default browser")
                use_browser = True

        if use_browser:
            _run_browser_fallback(url)
    except Exception as exc:
        log.exception("Fatal startup error")
        if config.is_frozen() or os.getenv("ANIME_TRACKER_SHOW_ERRORS") == "1":
            show_error_box(
                f"{APP_TITLE} couldn't start",
                f"{exc}\n\nDetails were written to:\n{log_path}",
            )
        return 1
    finally:
        remove_instance_file()
        if server is not None:
            try:
                server.should_exit = True
            except Exception:
                pass
        if thread is not None:
            thread.join(timeout=8)
        if sock is not None:
            try:
                sock.close()
            except OSError:
                pass
        log.info("Anime Tracker exited")
    return 0


if __name__ == "__main__":
    if getattr(sys, "frozen", False):
        import multiprocessing

        multiprocessing.freeze_support()
    try:
        sys.exit(main())
    except SystemExit:
        raise
    except Exception:
        try:
            logging.getLogger("launcher").exception("Unhandled launcher error")
        except Exception:
            pass
        traceback.print_exc()
        sys.exit(1)
