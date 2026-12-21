; Inno Setup script. Build: iscc /DVersion=1.0.0 packaging\windows\installer.iss
#ifndef Version
  #define Version "1.0.0"
#endif

[Setup]
AppId={{8B7C1E52-3F4A-4D7B-9C1E-6A2F0D5E9B41}
AppName=Flight Overlay
AppVersion={#Version}
AppPublisher=eldrago4
AppPublisherURL=https://github.com/eldrago4/tuntungsahur
AppSupportURL=https://github.com/eldrago4/tuntungsahur/issues
DefaultDirName={autopf}\Flight Overlay
DefaultGroupName=Flight Overlay
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
LicenseFile=..\..\LICENSE
SetupIconFile=..\..\flight_overlay\data\icons\icon.ico
UninstallDisplayIcon={app}\flight-overlay.exe
OutputDir=..\..\dist
OutputBaseFilename=FlightOverlay-Setup-x64
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; Flags: unchecked
Name: "autostart"; Description: "Start at login (shows the bar when Infinite Flight is found)"

[Files]
Source: "..\..\build\pyi\flight-overlay\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\Flight Overlay"; Filename: "{app}\flight-overlay.exe"
Name: "{autodesktop}\Flight Overlay"; Filename: "{app}\flight-overlay.exe"; Tasks: desktopicon

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "Flight Overlay"; ValueData: """{app}\flight-overlay.exe"" --background"; Flags: uninsdeletevalue; Tasks: autostart

[Run]
Filename: "{app}\flight-overlay.exe"; Description: "Start Flight Overlay"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
Type: dirifempty; Name: "{app}"

[Code]
procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  { the app can add this value itself from its menu }
  if CurUninstallStep = usPostUninstall then
    RegDeleteValue(HKEY_CURRENT_USER, 'Software\Microsoft\Windows\CurrentVersion\Run', 'Flight Overlay');
end;
