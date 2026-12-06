; Eumbra — Windows installer (Inno Setup 6)
;
; Compiled by packaging/build.py after PyInstaller has produced dist\Eumbra:
;   ISCC.exe /DMyAppVersion=0.3.4 /DMyOutputBase=Eumbra-v0.3.4-win64-setup packaging\eumbra.iss
;
; Standard users install per-user to %LOCALAPPDATA%\Programs\Eumbra (no admin rights needed);
; administrators may choose an all-users install under Program Files. The install directory is
; treated as read-only at runtime: all user data lives in %LOCALAPPDATA%\Eumbra and is preserved
; on uninstall.

#ifndef MyAppVersion
  #define MyAppVersion "0.0.0"
#endif
#ifndef MyOutputBase
  #define MyOutputBase "Eumbra-v" + MyAppVersion + "-win64-setup"
#endif
#ifndef MySourceDir
  #define MySourceDir "..\dist\Eumbra"
#endif
#ifndef MyOutputDir
  #define MyOutputDir "..\release"
#endif

#define MyAppName "Eumbra"
#define MyAppPublisher "Okan Logan Van Nieuwenhove"
#define MyAppURL "https://github.com/okanlogan/Eumbra"
#define MyAppExeName "Eumbra.exe"
#define MyProgId "Eumbra.Session"

[Setup]
; Never change AppId: it is what lets every future version upgrade this install in place
; (one entry in Apps & Features, same install directory).
AppId={{348922AE-6874-4D88-AEA4-B7F9255499E2}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} {#MyAppVersion}
AppPublisher={#MyAppPublisher}
AppPublisherURL={#MyAppURL}
AppSupportURL={#MyAppURL}/issues
AppUpdatesURL={#MyAppURL}/releases
AppCopyright=Copyright (C) {#MyAppPublisher}
VersionInfoVersion={#MyAppVersion}
VersionInfoProductName={#MyAppName}
VersionInfoDescription={#MyAppName} {#MyAppVersion} Setup

; Per-user by default; the dialog lets administrators switch to an all-users install.
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
; {autopf} = %LOCALAPPDATA%\Programs (per-user) or C:\Program Files (all users).
DefaultDirName={autopf}\{#MyAppName}
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
UsePreviousAppDir=yes
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0

SourceDir=.
OutputDir={#MyOutputDir}
OutputBaseFilename={#MyOutputBase}
SetupIconFile=assets\eumbra.ico
UninstallDisplayIcon={app}\{#MyAppExeName}
UninstallDisplayName={#MyAppName} {#MyAppVersion}
WizardStyle=modern
Compression=lzma2/max
SolidCompression=yes
LZMANumBlockThreads=4

; Close a running Eumbra (Restart Manager) before replacing its files; never relaunch it silently.
CloseApplications=yes
CloseApplicationsFilter=*.exe,*.dll,*.pyd
RestartApplications=no
ChangesAssociations=yes
ShowLanguageDialog=auto

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"
Name: "turkish"; MessagesFile: "compiler:Languages\Turkish.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked
Name: "assoc"; Description: "Open .eumbra session files with {#MyAppName}"; GroupDescription: "File associations:"

[InstallDelete]
; Upgrades replace the PyInstaller bundle wholesale, so files dropped by newer versions never linger.
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "{#MySourceDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; WorkingDir: "{userdocs}"; Comment: "Structural bioinformatics desktop workbench"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; WorkingDir: "{userdocs}"; Tasks: desktopicon

[Registry]
; HKA = HKCU for per-user installs, HKLM for all-users installs, so this never fails for standard users.
; uninsdeletekeyifempty: drop `.eumbra` (and its OpenWithProgids) only if no other app added values to it.
Root: HKA; Subkey: "Software\Classes\.eumbra"; ValueType: string; ValueName: ""; ValueData: "{#MyProgId}"; Flags: uninsdeletevalue uninsdeletekeyifempty; Tasks: assoc
Root: HKA; Subkey: "Software\Classes\.eumbra\OpenWithProgids"; ValueType: string; ValueName: "{#MyProgId}"; ValueData: ""; Flags: uninsdeletevalue uninsdeletekeyifempty; Tasks: assoc
Root: HKA; Subkey: "Software\Classes\{#MyProgId}"; ValueType: string; ValueName: ""; ValueData: "Eumbra Session"; Flags: uninsdeletekey; Tasks: assoc
Root: HKA; Subkey: "Software\Classes\{#MyProgId}\DefaultIcon"; ValueType: string; ValueName: ""; ValueData: "{app}\{#MyAppExeName},0"; Tasks: assoc
Root: HKA; Subkey: "Software\Classes\{#MyProgId}\shell\open\command"; ValueType: string; ValueName: ""; ValueData: """{app}\{#MyAppExeName}"" ""%1"""; Tasks: assoc
Root: HKA; Subkey: "Software\Classes\Applications\{#MyAppExeName}"; Flags: uninsdeletekeyifempty; Tasks: assoc
Root: HKA; Subkey: "Software\Classes\Applications\{#MyAppExeName}\SupportedTypes"; ValueType: string; ValueName: ".eumbra"; ValueData: ""; Flags: uninsdeletekey; Tasks: assoc

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "{cm:LaunchProgram,{#MyAppName}}"; WorkingDir: "{userdocs}"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
; Only caches that could ever appear inside the install directory (older portable layouts,
; WebView2 default folder). User data in %LOCALAPPDATA%\Eumbra is intentionally preserved.
Type: filesandordirs; Name: "{app}\_internal"
Type: filesandordirs; Name: "{app}\{#MyAppExeName}.WebView2"
Type: filesandordirs; Name: "{app}\jobs"
Type: files; Name: "{app}\config.json"
Type: files; Name: "{app}\smoke_result.json"
Type: dirifempty; Name: "{app}"

[Code]
// Setup closes a running Eumbra through the Restart Manager (CloseApplications=yes). The
// uninstaller has no Restart Manager support, so close instances started from {app} here:
// first a normal window close, then a forced stop after 8 s. Without this, locked files stay behind.
procedure CloseRunningEumbra();
var
  AppDir, Cmd: String;
  ResultCode: Integer;
begin
  AppDir := ExpandConstant('{app}');
  StringChangeEx(AppDir, '''', '''''', True);
  Cmd := '-NoProfile -NonInteractive -ExecutionPolicy Bypass -Command "' +
    '$d = ''' + AppDir + '\''; ' +
    '$p = @(Get-Process -Name Eumbra -ErrorAction SilentlyContinue | Where-Object { $_.Path -and $_.Path.StartsWith($d, [StringComparison]::OrdinalIgnoreCase) }); ' +
    'foreach ($x in $p) { [void]$x.CloseMainWindow() }; ' +
    'if ($p.Count) { $p | Wait-Process -Timeout 8 -ErrorAction SilentlyContinue }; ' +
    '$p | Where-Object { -not $_.HasExited } | Stop-Process -Force -ErrorAction SilentlyContinue"';
  if not Exec(ExpandConstant('{sys}\WindowsPowerShell\v1.0\powershell.exe'), Cmd, '', SW_HIDE,
              ewWaitUntilTerminated, ResultCode) then
    Log('Could not run PowerShell to close running Eumbra instances.');
end;

function InitializeUninstall(): Boolean;
begin
  CloseRunningEumbra();
  Result := True;
end;
