<#
.SYNOPSIS
  Builds the Windows installer for Anime Tracker.

.DESCRIPTION
  Full pipeline:
    1. Builds the React frontend (frontend/dist).
    2. Packages the backend + UI into a PyInstaller onedir bundle
       (packaging/dist/AnimeTracker/AnimeTracker.exe).
    3. Makes sure Inno Setup 6.7+ and the Microsoft Edge WebView2 bootstrapper
       are cached under .tools/ (downloaded automatically if missing).
    4. Compiles installer/AnimeTracker.iss into
       packaging/release/AnimeTracker-Setup.exe.
    5. Writes packaging/release/SHA256SUMS.txt.

  Requirements: Node.js (npm) and the project virtualenv (.venv) with the
  requirements-dev.txt packages installed.

.PARAMETER Version
  Optional override for the app version (default: APP_VERSION in
  backend/app/config.py).

.PARAMETER SkipFrontend
  Reuse the existing frontend/dist build.

.PARAMETER SkipPyInstaller
  Reuse the existing packaging/dist/AnimeTracker bundle.

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File scripts\build-installer.ps1
#>
param(
  [string]$Version = "",
  [switch]$SkipFrontend,
  [switch]$SkipPyInstaller
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

function Write-Step([string]$Message) {
  Write-Host ""
  Write-Host "==> $Message" -ForegroundColor Cyan
}

function Invoke-Native([string]$FilePath, [string[]]$Arguments) {
  & $FilePath @Arguments
  if ($LASTEXITCODE -ne 0) {
    throw "$FilePath $($Arguments -join ' ') failed with exit code $LASTEXITCODE"
  }
}

$Py = Join-Path $Root ".venv\Scripts\python.exe"
if (-not (Test-Path $Py)) {
  throw "Virtualenv not found at .venv. Create it and install requirements + requirements-dev.txt first."
}

if (-not $Version) {
  $configText = Get-Content (Join-Path $Root "backend\app\config.py") -Raw
  $m = [regex]::Match($configText, 'APP_VERSION\s*=\s*"([0-9]+(?:\.[0-9]+){0,2})"')
  if (-not $m.Success) { throw "Could not read APP_VERSION from backend/app/config.py" }
  $Version = $m.Groups[1].Value
}
if ($Version -notmatch '^[0-9]+(\.[0-9]+){1,2}$') {
  throw "Invalid version '$Version' (expected e.g. 1.1.0)"
}
Write-Host "Anime Tracker installer build - version $Version"

# ---------------------------------------------------------------------------
# 1. Frontend
# ---------------------------------------------------------------------------
if (-not $SkipFrontend) {
  Write-Step "Building the React frontend"
  if (-not (Get-Command npm.cmd -ErrorAction SilentlyContinue) -and -not (Get-Command npm -ErrorAction SilentlyContinue)) {
    throw "npm was not found on PATH. Install Node.js 20+ or pass -SkipFrontend with an existing frontend/dist."
  }
  $env:npm_config_fund = "false"
  $env:npm_config_audit = "false"
  if (Get-Command npm.cmd -ErrorAction SilentlyContinue) {
    Invoke-Native "npm.cmd" @("run", "build", "--prefix", "frontend")
  } else {
    Invoke-Native "npm" @("run", "build", "--prefix", "frontend")
  }
}
if (-not (Test-Path (Join-Path $Root "frontend\dist\index.html"))) {
  throw "frontend/dist/index.html is missing. Build the frontend first."
}

# Make sure the icon exists.
if (-not (Test-Path (Join-Path $Root "assets\icon.ico"))) {
  Write-Step "Generating app icons"
  Invoke-Native $Py @("scripts\make-icon.py")
}

# ---------------------------------------------------------------------------
# 2. PyInstaller
# ---------------------------------------------------------------------------
if (-not $SkipPyInstaller) {
  Write-Step "Packaging the desktop app with PyInstaller"
  $pyinstaller = Join-Path $Root ".venv\Scripts\pyinstaller.exe"
  if (-not (Test-Path $pyinstaller)) {
    throw "PyInstaller is not installed in .venv. Run: .venv\Scripts\python.exe -m pip install -r requirements-dev.txt"
  }
  Invoke-Native $pyinstaller @("--noconfirm", "--clean", "--distpath", "packaging\dist", "--workpath", "build\pyinstaller", "packaging\AnimeTracker.spec")
}
$appExe = Join-Path $Root "packaging\dist\AnimeTracker\AnimeTracker.exe"
if (-not (Test-Path $appExe)) {
  throw "packaging\dist\AnimeTracker\AnimeTracker.exe was not produced."
}

# ---------------------------------------------------------------------------
# 3. Tools: WebView2 bootstrapper + Inno Setup
# ---------------------------------------------------------------------------
$cache = Join-Path $Root ".tools\cache"
New-Item -ItemType Directory -Force -Path $cache | Out-Null

$webview2 = Join-Path $cache "MicrosoftEdgeWebView2Setup.exe"
if (-not (Test-Path $webview2) -or (Get-Item $webview2).Length -lt 500KB) {
  Write-Step "Downloading the Microsoft Edge WebView2 bootstrapper"
  $tmp = "$webview2.download"
  Remove-Item -Force $tmp -ErrorAction SilentlyContinue
  Invoke-Native "curl.exe" @("-L", "--fail", "--retry", "3", "--retry-delay", "2", "-sS", "-o", $tmp, "https://go.microsoft.com/fwlink/p/?LinkId=2124703")
  if (-not (Test-Path $tmp) -or (Get-Item $tmp).Length -lt 500KB) {
    throw "The WebView2 bootstrapper download failed or looks invalid."
  }
  Move-Item -Force $tmp $webview2
}
Write-Host "WebView2 bootstrapper: $([math]::Round((Get-Item $webview2).Length / 1MB, 2)) MB"

function Find-Iscc {
  $candidates = @()
  if ($env:ISCC_PATH) { $candidates += $env:ISCC_PATH }
  $cmd = Get-Command ISCC.exe -ErrorAction SilentlyContinue
  if ($cmd) { $candidates += $cmd.Source }
  $candidates += @(
    (Join-Path $Root ".tools\innosetup\ISCC.exe"),
    (Join-Path $env:LOCALAPPDATA "Programs\Inno Setup 6\ISCC.exe"),
    "C:\Program Files (x86)\Inno Setup 6\ISCC.exe",
    "C:\Program Files\Inno Setup 6\ISCC.exe"
  )
  foreach ($c in $candidates) {
    if ($c -and (Test-Path $c)) { return $c }
  }
  return $null
}

$iscc = Find-Iscc
if (-not $iscc) {
  Write-Step "Installing Inno Setup 6.7.4 into .tools\innosetup"
  $innoInstaller = Join-Path $cache "innosetup-6.7.4.exe"
  if (-not (Test-Path $innoInstaller) -or (Get-Item $innoInstaller).Length -lt 5MB) {
    $tmp = "$innoInstaller.download"
    Remove-Item -Force $tmp -ErrorAction SilentlyContinue
    Invoke-Native "curl.exe" @("-L", "--fail", "--retry", "3", "--retry-delay", "2", "-sS", "-o", $tmp, "https://github.com/jrsoftware/issrc/releases/download/is-6_7_4/innosetup-6.7.4.exe")
    Move-Item -Force $tmp $innoInstaller
  }
  $innoDir = Join-Path $Root ".tools\innosetup"
  New-Item -ItemType Directory -Force -Path $innoDir | Out-Null
  $proc = Start-Process -FilePath $innoInstaller -ArgumentList "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/CURRENTUSER", "/NOICONS", "/DIR=`"$innoDir`"" -Wait -PassThru -WindowStyle Hidden
  if ($proc.ExitCode -ne 0) { throw "Inno Setup installer exited with code $($proc.ExitCode)" }
  $iscc = Join-Path $innoDir "ISCC.exe"
  if (-not (Test-Path $iscc)) { throw "ISCC.exe not found after installing Inno Setup into .tools\innosetup." }
}
Write-Host "Using Inno Setup compiler: $iscc"

# ---------------------------------------------------------------------------
# 4. Compile the installer
# ---------------------------------------------------------------------------
Write-Step "Compiling AnimeTracker-Setup.exe"
$outDir = Join-Path $Root "packaging\release"
New-Item -ItemType Directory -Force -Path $outDir | Out-Null
Remove-Item -Force (Join-Path $outDir "AnimeTracker-Setup.exe") -ErrorAction SilentlyContinue
Remove-Item -Force (Join-Path $outDir "SHA256SUMS.txt") -ErrorAction SilentlyContinue

Invoke-Native $iscc @("/Qp", "/DAppVersion=$Version", "installer\AnimeTracker.iss")

$setup = Join-Path $outDir "AnimeTracker-Setup.exe"
if (-not (Test-Path $setup)) { throw "The installer was not produced at $setup" }

# ---------------------------------------------------------------------------
# 5. Checksums
# ---------------------------------------------------------------------------
Write-Step "Writing SHA256SUMS.txt"
$hash = (Get-FileHash -Algorithm SHA256 -Path $setup).Hash.ToLowerInvariant()
$sumsPath = Join-Path $outDir "SHA256SUMS.txt"
[System.IO.File]::WriteAllText($sumsPath, "$hash  AnimeTracker-Setup.exe`n", (New-Object System.Text.UTF8Encoding($false)))

$setupSize = (Get-Item $setup).Length
Write-Host ""
Write-Host "Done." -ForegroundColor Green
Write-Host ("  Installer : {0} ({1:N1} MB)" -f $setup, ($setupSize / 1MB))
Write-Host ("  Checksum  : {0}  AnimeTracker-Setup.exe" -f $hash)
Write-Host ("  Version   : {0}" -f $Version)
Write-Host ""
Write-Host "Upload both files to the GitHub Release for tag v$Version."
