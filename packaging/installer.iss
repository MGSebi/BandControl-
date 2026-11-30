; Inno Setup script for BandControl. Built by packaging\build.ps1 (passes /DAppVersion=x.y.z).
; Installs per user (no admin rights), so the in-app updater can run it silently.

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif

[Setup]
AppId={{8C5E1F0A-5B7D-4C1E-9F3A-2B6D7E8F9A10}
AppName=BandControl
AppVersion={#AppVersion}
AppVerName=BandControl {#AppVersion}
AppPublisher=BandControl
AppComments=Meta Neural Band als Maus, Tastatur und Fernbedienung für Windows
DefaultDirName={localappdata}\Programs\BandControl
DefaultGroupName=BandControl
DisableProgramGroupPage=yes
DisableDirPage=yes
DisableReadyPage=yes
PrivilegesRequired=lowest
OutputDir=..\dist
OutputBaseFilename=BandControl-Setup-{#AppVersion}
SetupIconFile=..\build\BandControl.ico
UninstallDisplayIcon={app}\BandControl.exe
UninstallDisplayName=BandControl
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
CloseApplications=yes
RestartApplications=no
ShowLanguageDialog=no
VersionInfoVersion={#AppVersion}
VersionInfoProductName=BandControl

[Languages]
Name: "de"; MessagesFile: "compiler:Languages\German.isl"

[Tasks]
Name: "desktopicon"; Description: "Verknüpfung auf dem Desktop"; GroupDescription: "Zusätzlich:"
Name: "autostart"; Description: "BandControl mit Windows starten (empfohlen)"; GroupDescription: "Zusätzlich:"

[InstallDelete]
; Old libraries from a previous version must not mix with the new ones.
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "..\dist\BandControl\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\BandControl"; Filename: "{app}\BandControl.exe"
Name: "{autoprograms}\BandControl (Fehlersuche)"; Filename: "{app}\BandControl-Debug.exe"; Comment: "Startet BandControl mit Konsole und ausführlichem Protokoll"
Name: "{autoprograms}\BandControl USB-Prüfung"; Filename: "{app}\BandControl-Debug.exe"; Parameters: "usb"; Comment: "Zeigt alle USB-Bluetooth-Geräte, die BandControl sieht"
Name: "{autodesktop}\BandControl"; Filename: "{app}\BandControl.exe"; Tasks: desktopicon

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "BandControl"; ValueData: """{app}\BandControl.exe"" --minimized"; Tasks: autostart

[Run]
Filename: "{app}\BandControl.exe"; Description: "BandControl jetzt starten"; Flags: nowait postinstall

[UninstallRun]
Filename: "{sys}\taskkill.exe"; Parameters: "/IM BandControl.exe /F"; Flags: runhidden; RunOnceId: "StopBandControl"
Filename: "{sys}\taskkill.exe"; Parameters: "/IM BandControl-Debug.exe /F"; Flags: runhidden; RunOnceId: "StopBandControlDebug"

[Code]
const
  RunningMutex = 'BandControlRunningMutex';

procedure StopRunningApp();
var
  Code: Integer;
begin
  Exec(ExpandConstant('{sys}\taskkill.exe'), '/IM BandControl.exe /F', '', SW_HIDE, ewWaitUntilTerminated, Code);
  Exec(ExpandConstant('{sys}\taskkill.exe'), '/IM BandControl-Debug.exe /F', '', SW_HIDE, ewWaitUntilTerminated, Code);
  Sleep(500);
end;

function InitializeSetup(): Boolean;
var
  Tries: Integer;
begin
  Result := True;
  if WizardSilent() then
  begin
    { The in-app updater quits BandControl right after starting this setup: give it time to close. }
    Tries := 0;
    while CheckForMutexes(RunningMutex) and (Tries < 60) do
    begin
      Sleep(250);
      Tries := Tries + 1;
    end;
    if CheckForMutexes(RunningMutex) then
      StopRunningApp();
  end
  else if CheckForMutexes(RunningMutex) then
  begin
    if MsgBox('BandControl läuft gerade und wird für die Installation beendet. Deine Einstellungen bleiben erhalten.',
              mbInformation, MB_OKCANCEL) = IDOK then
      StopRunningApp()
    else
      Result := False;
  end;
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if CurUninstallStep = usPostUninstall then
  begin
    RegDeleteValue(HKCU, 'Software\Microsoft\Windows\CurrentVersion\Run', 'BandControl');
    if not UninstallSilent() then
      if MsgBox('Auch deine Einstellungen, eigenen Befehle und die Kopplung mit dem Band löschen?' + #13#10#13#10 +
                '(Ordner ' + ExpandConstant('{userappdata}\BandControl') + ')',
                mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES then
        DelTree(ExpandConstant('{userappdata}\BandControl'), True, True, True);
  end;
end;
