# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for the Anime Tracker Windows desktop app (onedir).

Run through scripts/build-installer.ps1, or directly from the repo root after
building the frontend:

    .venv\\Scripts\\pyinstaller.exe --noconfirm --clean packaging\\AnimeTracker.spec

Output: packaging/dist/AnimeTracker/AnimeTracker.exe (+ _internal folder).
"""

from pathlib import Path
import re

from PyInstaller.utils.hooks import collect_submodules

ROOT = Path(SPECPATH).resolve().parent
BACKEND = ROOT / "backend"
FRONTEND_DIST = ROOT / "frontend" / "dist"
ICON = ROOT / "assets" / "icon.ico"
BUILD = ROOT / "build" / "pyinstaller"
DIST = ROOT / "packaging" / "dist"

if not (FRONTEND_DIST / "index.html").is_file():
    raise SystemExit(
        "frontend/dist is missing. Run 'npm run build --prefix frontend' before building the desktop app."
    )
if not ICON.is_file():
    raise SystemExit("assets/icon.ico is missing. Run 'python scripts/make-icon.py' first.")

# Keep the Windows file-version resource in sync with backend/app/config.py.
config_text = (BACKEND / "app" / "config.py").read_text(encoding="utf-8")
match = re.search(r'APP_VERSION\s*=\s*"([0-9]+(?:\.[0-9]+){0,2})"', config_text)
if not match:
    raise SystemExit("Could not read APP_VERSION from backend/app/config.py")
version = match.group(1)
version_parts = [int(part) for part in version.split(".")]
while len(version_parts) < 4:
    version_parts.append(0)
version_tuple = tuple(version_parts[:4])

BUILD.mkdir(parents=True, exist_ok=True)
version_file = BUILD / "version_info.txt"
version_file.write_text(
    f"""# UTF-8
VSVersionInfo(
  ffi=FixedFileInfo(
    filevers={version_tuple!r},
    prodvers={version_tuple!r},
    mask=0x3f,
    flags=0x0,
    OS=0x40004,
    fileType=0x1,
    subtype=0x0,
    date=(0, 0)
  ),
  kids=[
    StringFileInfo([
      StringTable(
        '040904B0',
        [
          StringStruct('CompanyName', 'Anime Tracker'),
          StringStruct('FileDescription', 'Anime Tracker - local-first anime & manga tracker with local AI'),
          StringStruct('FileVersion', '{version}'),
          StringStruct('InternalName', 'AnimeTracker'),
          StringStruct('LegalCopyright', 'Anime Tracker contributors'),
          StringStruct('OriginalFilename', 'AnimeTracker.exe'),
          StringStruct('ProductName', 'Anime Tracker'),
          StringStruct('ProductVersion', '{version}')
        ]
      )
    ]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])
  ]
)
""",
    encoding="utf-8",
)

hiddenimports = [
    # uvicorn resolves these dynamically through import strings
    "uvicorn.logging",
    "uvicorn.loops",
    "uvicorn.loops.auto",
    "uvicorn.loops.asyncio",
    "uvicorn.protocols",
    "uvicorn.protocols.http",
    "uvicorn.protocols.http.auto",
    "uvicorn.protocols.http.h11_impl",
    "uvicorn.protocols.http.httptools_impl",
    "uvicorn.protocols.websockets",
    "uvicorn.protocols.websockets.auto",
    "uvicorn.lifespan",
    "uvicorn.lifespan.on",
    "uvicorn.lifespan.off",
    # pywebview selects its GUI backend at runtime
    "webview.platforms.winforms",
    "webview.platforms.edgechromium",
    "webview.platforms.mshtml",
    "webview.http",
    "bottle",
    # FastAPI / pydantic helpers that are imported lazily
    "app",
    "launcher",
    "tracking_browser",
    *collect_submodules("app"),
]

datas = [
    (str(FRONTEND_DIST), "frontend_dist"),
    (str(ROOT / "assets"), "assets"),
]

a = Analysis(
    [str(ROOT / "packaging" / "entry.py")],
    pathex=[str(BACKEND), str(ROOT / "packaging")],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["PIL", "pytest", "tkinter", "setuptools", "pip", "wheel", "pydoc_data"],
    noarchive=False,
    optimize=0,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="AnimeTracker",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=str(ICON),
    version=str(version_file),
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="AnimeTracker",
)
