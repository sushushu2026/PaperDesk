#ifndef AppVersion
  #error AppVersion required
#endif
[Setup]
AppId=PaperDesk.Reader.9F25DB1F
AppName=PaperDesk
AppVersion={#AppVersion}
AppPublisher=PaperDesk contributors
VersionInfoVersion={#AppVersion}.0
DefaultDirName={localappdata}\Programs\PaperDesk
DefaultGroupName=PaperDesk
UninstallDisplayIcon={app}\PaperDesk.exe
PrivilegesRequired=lowest
CreateUninstallRegKey=not WorkspaceOnly
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
DisableProgramGroupPage=yes
UsePreviousAppDir=yes
OutputDir={#OutDir}
OutputBaseFilename=PaperDesk-v{#AppVersion}-Setup
SetupIconFile=..\src\PaperDesk.ico
Compression=zip/1
SolidCompression=no
CloseApplications=yes
CloseApplicationsFilter=PaperDesk.exe,translate.exe,*.dll,*.pyd
RestartApplications=no
WizardStyle=modern
ChangesAssociations=no
[Files]
Source: "{#AppDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs; Excludes: "portable.mode,Data\*,__pycache__\*"
[Icons]
Name: "{userprograms}\PaperDesk"; Filename: "{app}\PaperDesk.exe"; WorkingDir: "{app}"; Check: not WorkspaceOnly
Name: "{userdesktop}\PaperDesk"; Filename: "{app}\PaperDesk.exe"; WorkingDir: "{app}"; Check: not WorkspaceOnly
[Run]
Filename: "{app}\PaperDesk.exe"; Description: "Launch PaperDesk"; Flags: nowait postinstall skipifsilent
[Code]
function WorkspaceOnly: Boolean;
begin
  Result := ExpandConstant('{param:WORKSPACEONLY|0}') = '1';
end;
function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  Result := '';
  if FileExists(ExpandConstant('{app}\portable.mode')) then
    Result := 'Choose a separate directory. This location is a portable installation.';
end;
