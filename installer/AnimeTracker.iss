; Anime Tracker - Windows installer (Inno Setup 6.7+)
;
; Built by scripts/build-installer.ps1 (and .github/workflows/release.yml).
; The app payload (PyInstaller onedir build + bundled React UI) is packaged
; into a small single-file setup. At install time it:
;   1. installs the Microsoft Edge WebView2 Runtime if it is missing
;      (bundled bootstrapper, ~2 MB, runs silently);
;   2. downloads OllamaSetup.exe from ollama.com if Ollama is not installed,
;      with a progress page, then runs it silently (no admin prompt);
;   3. installs Anime Tracker per-user into %LOCALAPPDATA%\Programs\AnimeTracker.
; User data lives in %LOCALAPPDATA%\AnimeTracker and is never touched by
; installs, updates or uninstalls.
;
; Command-line switches: standard Inno Setup switches, plus /launch=0 to skip
; starting the app after installation (updates pass /launch=1 explicitly).

#ifndef AppVersion
  #define AppVersion "1.1.0"
#endif

#define ProjectRoot AddBackslash(SourcePath) + ".."
#define AppSourceDir ProjectRoot + "\packaging\dist\AnimeTracker"
#define WebView2Bootstrapper ProjectRoot + "\.tools\cache\MicrosoftEdgeWebView2Setup.exe"
#define AppIcon ProjectRoot + "\assets\icon.ico"

#if !FileExists(AddBackslash(SourcePath) + "..\packaging\dist\AnimeTracker\AnimeTracker.exe")
  #error The packaged app was not found. Run scripts/build-installer.ps1 instead of compiling this file directly.
#endif
#if !FileExists(AddBackslash(SourcePath) + "..\.tools\cache\MicrosoftEdgeWebView2Setup.exe")
  #error The WebView2 bootstrapper is missing. Run scripts/build-installer.ps1 (it downloads it automatically).
#endif

[Setup]
AppId={{8F3C2A71-4D5E-4B6C-9A0D-7E1B5C3F2A64}
AppName=Anime Tracker
AppVersion={#AppVersion}
AppVerName=Anime Tracker {#AppVersion}
AppPublisher=Anime Tracker
AppPublisherURL=https://github.com/Kerveros156/anime-tracker
AppSupportURL=https://github.com/Kerveros156/anime-tracker/issues
AppUpdatesURL=https://github.com/Kerveros156/anime-tracker/releases
DefaultDirName={localappdata}\Programs\AnimeTracker
DefaultGroupName=Anime Tracker
DisableProgramGroupPage=yes
DisableDirPage=yes
DisableWelcomePage=no
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.17763
OutputDir={#ProjectRoot}\packaging\release
OutputBaseFilename=AnimeTracker-Setup
SetupIconFile={#AppIcon}
UninstallDisplayIcon={app}\AnimeTracker.exe
UninstallDisplayName=Anime Tracker
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes
RestartApplications=no
SetupLogging=yes
ShowLanguageDialog=no
VersionInfoVersion={#AppVersion}
VersionInfoProductVersion={#AppVersion}
VersionInfoProductName=Anime Tracker
VersionInfoDescription=Anime Tracker Setup
VersionInfoCompany=Anime Tracker
VersionInfoCopyright=Anime Tracker contributors

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[Files]
Source: "{#AppSourceDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "{#WebView2Bootstrapper}"; Flags: dontcopy

[Icons]
Name: "{group}\Anime Tracker"; Filename: "{app}\AnimeTracker.exe"
Name: "{group}\Uninstall Anime Tracker"; Filename: "{uninstallexe}"
Name: "{autodesktop}\Anime Tracker"; Filename: "{app}\AnimeTracker.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\AnimeTracker.exe"; WorkingDir: "{app}"; Flags: nowait; Check: ShouldRelaunch

[Code]
const
  OLLAMA_URL = 'https://ollama.com/download/OllamaSetup.exe';
  WEBVIEW2_CLIENT_KEY = 'Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}';
  WEBVIEW2_CLIENT_KEY_WOW = 'WOW6432Node\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}';

var
  DownloadPage: TDownloadWizardPage;
  PrereqsDone: Boolean;
  OllamaWasMissing: Boolean;
  OllamaAutoInstallFailed: Boolean;

function ShouldRelaunch(): Boolean;
var
  LaunchParam: String;
begin
  LaunchParam := ExpandConstant('{param:launch|1}');
  Result := CompareText(LaunchParam, '0') <> 0;
end;

function RegValueLooksInstalled(const RootKey: Integer; const SubKey, ValueName: String): Boolean;
var
  Value: String;
begin
  Result := False;
  if RegQueryStringValue(RootKey, SubKey, ValueName, Value) then
    Result := (Value <> '') and (Value <> '0.0.0.0');
end;

function IsOllamaInstalled(): Boolean;
begin
  Result :=
    FileExists(ExpandConstant('{localappdata}\Programs\Ollama\ollama.exe')) or
    FileExists(ExpandConstant('{localappdata}\Programs\Ollama\ollama app.exe')) or
    FileExists(ExpandConstant('{commonpf}\Ollama\ollama.exe')) or
    FileExists(ExpandConstant('{commonpf32}\Ollama\ollama.exe'));
  if Result then
    Exit;
  Result :=
    RegKeyExists(HKCU, 'Software\Microsoft\Windows\CurrentVersion\Uninstall\Ollama') or
    RegKeyExists(HKLM, 'Software\Microsoft\Windows\CurrentVersion\Uninstall\Ollama') or
    RegKeyExists(HKLM32, 'Software\Microsoft\Windows\CurrentVersion\Uninstall\Ollama');
end;

function HasWebView2Folder(const RootDir: String): Boolean;
var
  FindRec: TFindRec;
  AppDir: String;
begin
  Result := False;
  AppDir := RootDir + '\Microsoft\EdgeWebView\Application';
  if not FindFirst(AppDir + '\*', FindRec) then
    Exit;
  try
    repeat
      if ((FindRec.Attributes and FILE_ATTRIBUTE_DIRECTORY) <> 0) and
         (FindRec.Name <> '.') and (FindRec.Name <> '..') then
      begin
        if FileExists(AppDir + '\' + FindRec.Name + '\msedgewebview2.exe') then
        begin
          Result := True;
          Exit;
        end;
      end;
    until not FindNext(FindRec);
  finally
    FindClose(FindRec);
  end;
end;

function HasWebView2(): Boolean;
begin
  Result :=
    RegValueLooksInstalled(HKLM, WEBVIEW2_CLIENT_KEY_WOW, 'pv') or
    RegValueLooksInstalled(HKLM, 'SOFTWARE\' + WEBVIEW2_CLIENT_KEY, 'pv') or
    RegValueLooksInstalled(HKLM32, 'SOFTWARE\' + WEBVIEW2_CLIENT_KEY, 'pv') or
    RegValueLooksInstalled(HKCU, 'Software\' + WEBVIEW2_CLIENT_KEY, 'pv') or
    RegValueLooksInstalled(HKCU, 'Software\' + WEBVIEW2_CLIENT_KEY_WOW, 'pv');
  if Result then
    Exit;
  Result :=
    HasWebView2Folder(ExpandConstant('{commonpf32}')) or
    HasWebView2Folder(ExpandConstant('{commonpf}')) or
    HasWebView2Folder(ExpandConstant('{localappdata}'));
end;

procedure InstallWebView2IfNeeded();
var
  ResultCode: Integer;
  Bootstrapper: String;
begin
  if HasWebView2() then
  begin
    Log('WebView2 runtime already present.');
    Exit;
  end;
  Log('WebView2 runtime not found; installing silently.');
  Bootstrapper := ExpandConstant('{tmp}\MicrosoftEdgeWebView2Setup.exe');
  try
    ExtractTemporaryFile('MicrosoftEdgeWebView2Setup.exe');
  except
    Log('Could not extract the WebView2 bootstrapper: ' + GetExceptionMessage);
    Exit;
  end;
  if not FileExists(Bootstrapper) then
  begin
    Log('The extracted WebView2 bootstrapper was not found.');
    Exit;
  end;
  if Exec(Bootstrapper, '/silent /install', '', SW_HIDE, ewWaitUntilTerminated, ResultCode) then
    Log('WebView2 bootstrapper finished with exit code ' + IntToStr(ResultCode) + '.')
  else
    Log('Could not run the WebView2 bootstrapper: ' + SysErrorMessage(ResultCode));
  DeleteFile(Bootstrapper);
end;

{ Returns False only when the user explicitly cancelled the Ollama download. }
function EnsurePrerequisites(): Boolean;
var
  ResultCode: Integer;
  OllamaSetup: String;
begin
  Result := True;
  if PrereqsDone then
    Exit;
  PrereqsDone := True;
  Log('Checking prerequisites.');

  InstallWebView2IfNeeded();

  if IsOllamaInstalled() then
  begin
    Log('Ollama is already installed.');
    Exit;
  end;

  OllamaWasMissing := True;
  Log('Ollama not found; downloading OllamaSetup.exe from ' + OLLAMA_URL);
  try
    DownloadPage.Clear;
    DownloadPage.Add(OLLAMA_URL, 'OllamaSetup.exe', '');
    DownloadPage.Show;
    try
      try
        DownloadPage.Download;
      except
        if DownloadPage.AbortedByUser then
        begin
          Log('Ollama download aborted by the user.');
          OllamaAutoInstallFailed := True;
          PrereqsDone := False;
          Result := False;
        end
        else
        begin
          OllamaAutoInstallFailed := True;
          Log('Ollama download failed: ' + GetExceptionMessage);
        end;
      end;
    finally
      DownloadPage.Hide;
    end;
  except
    OllamaAutoInstallFailed := True;
    Log('Unexpected error while downloading Ollama: ' + GetExceptionMessage);
  end;

  if not Result then
    Exit;
  if OllamaAutoInstallFailed then
    Exit;

  OllamaSetup := ExpandConstant('{tmp}\OllamaSetup.exe');
  if not FileExists(OllamaSetup) then
  begin
    OllamaAutoInstallFailed := True;
    Log('OllamaSetup.exe was not found after the download.');
    Exit;
  end;

  Log('Running OllamaSetup.exe silently (this can take a minute)...');
  if Exec(OllamaSetup, '/VERYSILENT /SUPPRESSMSGBOXES /NORESTART /SP-', '', SW_HIDE, ewWaitUntilTerminated, ResultCode) then
  begin
    Log('OllamaSetup.exe finished with exit code ' + IntToStr(ResultCode) + '.');
    if ResultCode <> 0 then
      OllamaAutoInstallFailed := True;
  end
  else
  begin
    OllamaAutoInstallFailed := True;
    Log('Could not launch OllamaSetup.exe: ' + SysErrorMessage(ResultCode));
  end;
  DeleteFile(OllamaSetup);

  if IsOllamaInstalled() then
  begin
    Log('Ollama installed successfully.');
    OllamaAutoInstallFailed := False;
  end
  else
  begin
    Log('Ollama was not detected after running its installer.');
    OllamaAutoInstallFailed := True;
  end;
end;

function NextButtonClick(CurPageID: Integer): Boolean;
begin
  if CurPageID = wpReady then
    Result := EnsurePrerequisites()
  else
    Result := True;
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  { Silent installs (/VERYSILENT) skip NextButtonClick, so make sure the
    prerequisites are still handled there (self-updates usually skip Ollama
    because it is already installed). }
  if CurStep = ssInstall then
    EnsurePrerequisites();
end;

procedure InitializeWizard();
begin
  DownloadPage := CreateDownloadPage(
    SetupMessage(msgWizardPreparing),
    'Anime Tracker needs Ollama for local AI chat and recommendations. Downloading the local AI engine (about 2 GB) - this happens only once.',
    nil);
  DownloadPage.ShowBaseNameInsteadOfUrl := True;
end;

procedure CurPageChanged(CurPageID: Integer);
begin
  if (CurPageID = wpFinished) and OllamaAutoInstallFailed then
    WizardForm.FinishedLabel.Caption := WizardForm.FinishedLabel.Caption +
      Chr(13) + Chr(10) + Chr(13) + Chr(10) +
      'Note: Ollama, the local AI engine, could not be installed automatically. ' +
      'Anime Tracker itself is installed and works without it - you can install Ollama ' +
      'later from https://ollama.com/download (or run this setup again with internet access).';
end;
