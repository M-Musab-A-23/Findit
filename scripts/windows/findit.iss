; Makes Findit-Setup.exe from release\Findit. Run it through scripts/build.ps1.
#define Root "..\.."

[Setup]
AppId={{6F0B7C52-2D0E-4C53-9C58-0E3C7A4C1F26}
AppName=Findit
AppVersion=0.1.0
AppPublisher=Muhammad Musab Abdullah
AppPublisherURL=https://github.com/M-Musab-A-23/Findit
VersionInfoVersion=0.1.0
; Installs for the current user, so Windows doesn't ask for an administrator.
PrivilegesRequired=lowest
DefaultDirName={localappdata}\Programs\Findit
DisableWelcomePage=no
DisableDirPage=no
DisableProgramGroupPage=yes
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
CloseApplications=no
OutputDir={#Root}\release
OutputBaseFilename=Findit-Setup
SetupIconFile=findit.ico
UninstallDisplayIcon={app}\findit.ico
UninstallDisplayName=Findit
WizardStyle=modern
WizardSmallImageFile=wizard.bmp
Compression=lzma2
SolidCompression=yes

[Messages]
WelcomeLabel2=Findit finds files on this computer by name, by a word inside them, or by what they are about.%n%nEverything Findit reads stays on this computer.

[Tasks]
Name: "desktopicon"; Description: "Add Findit to the desktop"

[InstallDelete]
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "{#Root}\release\Findit\*"; DestDir: "{app}"; Excludes: "\data-folder.txt,\.findit"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "findit.ico"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{autoprograms}\Findit"; Filename: "{app}\Findit.exe"; WorkingDir: "{app}"; IconFilename: "{app}\findit.ico"; Comment: "Find a file on this computer"
Name: "{autodesktop}\Findit"; Filename: "{app}\Findit.exe"; WorkingDir: "{app}"; IconFilename: "{app}\findit.ico"; Comment: "Find a file on this computer"; Tasks: desktopicon

[Run]
Filename: "{app}\Findit.exe"; Description: "Open Findit"; Flags: nowait postinstall skipifsilent

[Code]
const
  Running = 'Findit is open. Close it with "Close Findit" at the end of its Settings page, then try again.';

{ Windows doesn't let a running program's file be opened for writing. }
function IsRunning(const Folder: String): Boolean;
var
  Stream: TFileStream;
begin
  Result := False;
  if not FileExists(Folder + '\Findit.exe') then Exit;
  try
    Stream := TFileStream.Create(Folder + '\Findit.exe', $42);  { read and write, shared }
    Stream.Free;
  except
    Result := True;
  end;
end;

function NextButtonClick(Page: Integer): Boolean;
begin
  Result := True;
  if (Page = wpSelectDir) and (Pos('\onedrive', Lowercase(WizardDirValue)) > 0) then
  begin
    MsgBox('Findit can''t run from a OneDrive folder. Choose another folder, such as D:\Findit.', mbError, MB_OK);
    Result := False;
  end;
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  Result := '';
  if IsRunning(ExpandConstant('{app}')) then Result := Running;
end;

{ Findit-Setup.exe /DATA="D:\folder" keeps using a data folder that already exists. }
procedure CurStepChanged(Step: TSetupStep);
var
  Data: String;
begin
  if Step <> ssPostInstall then Exit;
  Data := ExpandConstant('{param:DATA|}');
  if Data <> '' then SaveStringToFile(ExpandConstant('{app}\data-folder.txt'), Data, False);
end;

function InitializeUninstall: Boolean;
begin
  Result := not IsRunning(ExpandConstant('{app}'));
  if not Result then SuppressibleMsgBox(Running, mbError, MB_OK, IDOK);
end;

{ Only the data beside the program is offered for deletion, never a folder that data-folder.txt names. }
procedure CurUninstallStepChanged(Step: TUninstallStep);
var
  Data: String;
begin
  if Step <> usUninstall then Exit;
  DeleteFile(ExpandConstant('{app}\data-folder.txt'));
  Data := ExpandConstant('{app}\.findit');
  if DirExists(Data) then
    if SuppressibleMsgBox('Also delete what Findit kept about your files? Your own files are not touched.',
        mbConfirmation, MB_YESNO, IDNO) = IDYES then
      DelTree(Data, True, True, True);
end;
