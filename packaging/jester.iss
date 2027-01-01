; The Windows installer (Inno Setup). For your own user: no administrator rights, nothing outside your profile.
;   iscc /DVersion=1.2.3 packaging\jester.iss   -> out\jester-1.2.3-windows-x64-setup.exe
#ifndef Version
  #define Version "0.0.0"
#endif

[Setup]
AppId={{6B0E3C52-6B0D-4E4C-9C46-5E0A1D7C7E21}
AppName=Jester
AppVersion={#Version}
AppPublisher=Jester contributors
AppPublisherURL=https://github.com/Projectmonetspace/Jester
DefaultDirName={localappdata}\Programs\Jester
DisableProgramGroupPage=yes
DisableDirPage=auto
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
OutputDir=..\out
OutputBaseFilename=jester-{#Version}-windows-x64-setup
SetupIconFile=..\build\icons\jester.ico
UninstallDisplayIcon={app}\Jester.exe
LicenseFile=..\LICENSE
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes
RestartApplications=no

[Tasks]
Name: desktopicon; Description: "Put an icon on the desktop"; Flags: unchecked

[InstallDelete]
; An update replaces the program whole, so no file of an older version stays behind.
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "..\dist\Jester\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\Jester"; Filename: "{app}\Jester.exe"
Name: "{autodesktop}\Jester"; Filename: "{app}\Jester.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\Jester.exe"; Description: "Start Jester"; Flags: nowait postinstall skipifsilent

[UninstallRun]
; Out of the configurations of the programs you connected (Codex, Claude Code …), only Jester's own entries. Those programs themselves go on.
Filename: "{app}\jester-cli.exe"; Parameters: "agents remove --all --leaving"; Flags: runhidden waituntilterminated; RunOnceId: "agents"

[UninstallDelete]
; What an update from inside Jester put here (updater.py), and the version before it. Your settings and memories stay.
Type: filesandordirs; Name: "{app}\_internal"
Type: filesandordirs; Name: "{localappdata}\jester\updates"

[Registry]
; "Start Jester when I sign in" (Tools → Schedule) goes with the program. Your settings and memories in your profile stay.
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: none; ValueName: "Jester"; Flags: uninsdeletevalue dontcreatekey

[Code]
// An update over this one: the connector that Codex, Claude Code and the others started runs from this folder. It ends by itself when it
// reads this file (agent_bridge.py), so no window and no program of yours has to be closed for it.
function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  Place: String;
begin
  Place := GetEnv('JESTER_HOME');
  if Place = '' then
    Place := ExpandConstant('{userappdata}\jester');
  Place := Place + '\external-agents';
  if DirExists(Place) then
  begin
    SaveStringToFile(Place + '\leaving', 'update', False);
    Sleep(2500);
  end;
  Result := '';
end;
