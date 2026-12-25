#define Program "Telegram.exe"
#define Links "org.telegram.LinkHandler"
#define Data "Telegram Desktop Loom"

[Setup]
AppId={{E33FB9D9-1BD1-41DA-84A1-2FBBD8555101}
AppName=Telegram
AppVersion={#Version}
AppVerName=Telegram {#Version}
AppPublisher=Telegram FZ-LLC
AppCopyright=Telegram FZ-LLC 2014-{#GetDateTimeString('yyyy', '', '')}
AppPublisherURL=https://telegram.org
VersionInfoVersion={#Version}
DefaultDirName={autopf}\Telegram
DefaultGroupName=Telegram
AllowNoIcons=yes
PrivilegesRequired=lowest
ArchitecturesAllowed={#Architecture}
ArchitecturesInstallIn64BitMode={#Architecture}
MinVersion=10.0.17763
OutputDir={#Folder}
OutputBaseFilename={#Name}
SetupIconFile={#Icon}
UninstallDisplayIcon={app}\{#Program}
UninstallDisplayName=Telegram
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
DisableDirPage=no
DisableProgramGroupPage=no
CloseApplications=force
RestartApplications=no

[Languages]
Name: "en"; MessagesFile: "compiler:Default.isl"
Name: "de"; MessagesFile: "compiler:Languages\German.isl"
Name: "es"; MessagesFile: "compiler:Languages\Spanish.isl"
Name: "fr"; MessagesFile: "compiler:Languages\French.isl"
Name: "it"; MessagesFile: "compiler:Languages\Italian.isl"
Name: "nl"; MessagesFile: "compiler:Languages\Dutch.isl"
Name: "pl"; MessagesFile: "compiler:Languages\Polish.isl"
Name: "ptbr"; MessagesFile: "compiler:Languages\BrazilianPortuguese.isl"
Name: "ru"; MessagesFile: "compiler:Languages\Russian.isl"
Name: "tr"; MessagesFile: "compiler:Languages\Turkish.isl"
Name: "uk"; MessagesFile: "compiler:Languages\Ukrainian.isl"

[CustomMessages]
OtherFiles=%1 holds other files. Choose an empty folder.

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[InstallDelete]
Type: filesandordirs; Name: "{app}\.telegram-update"

[Files]
Source: "{#Package}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\Telegram"; Filename: "{app}\{#Program}"
Name: "{group}\{cm:UninstallProgram,Telegram}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\Telegram"; Filename: "{app}\{#Program}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#Program}"; Description: "{cm:LaunchProgram,Telegram}"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
Type: filesandordirs; Name: "{app}"
Type: filesandordirs; Name: "{localappdata}\{#Data}"

[Code]
function HoldsOtherFiles(Folder: String): Boolean;
var
  Entry: TFindRec;
begin
  Result := False;
  if FileExists(Folder + '\{#Program}') or not FindFirst(Folder + '\*', Entry) then
    Exit;
  repeat
    Result := (Entry.Name <> '.') and (Entry.Name <> '..');
  until Result or not FindNext(Entry);
  FindClose(Entry);
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  if (CompareText(ExpandConstant('{app}'), ExpandConstant('{autopf}\Telegram')) <> 0) and HoldsOtherFiles(ExpandConstant('{app}')) then
    Result := FmtMessage(CustomMessage('OtherFiles'), [ExpandConstant('{app}')]);
end;

function OpensThisCopy(Name: String): Boolean;
var
  Command: String;
begin
  Result := RegQueryStringValue(HKCU, 'Software\Classes\' + Name + '\shell\open\command', '', Command)
    and (Pos(Lowercase('"' + ExpandConstant('{app}\{#Program}') + '"'), Lowercase(Command)) = 1);
end;

function IsRunning: Boolean;
var
  Attempt: Integer;
  Stream: TFileStream;
begin
  Result := FileExists(ExpandConstant('{app}\{#Program}'));
  for Attempt := 1 to 10 do
    if Result then
      try
        Stream := TFileStream.Create(ExpandConstant('{app}\{#Program}'), fmOpenReadWrite or fmShareExclusive);
        Stream.Free;
        Result := False;
      except
        Sleep(200);
      end;
end;

procedure WaitUntilClosed;
begin
  while IsRunning do
    if SuppressibleMsgBox(FmtMessage(SetupMessage(msgUninstallAppRunningError), ['Telegram']), mbError, MB_OKCANCEL, IDCANCEL) <> IDOK then
      Abort;
end;

procedure CurUninstallStepChanged(Step: TUninstallStep);
var
  Code: Integer;
begin
  if Step = usAppMutexCheck then
    WaitUntilClosed;
  if Step <> usUninstall then
    Exit;
  Exec(ExpandConstant('{app}\{#Program}'), '--remove-data', '', SW_HIDE, ewWaitUntilTerminated, Code);
  if OpensThisCopy('tg') then
    RegDeleteKeyIncludingSubkeys(HKCU, 'Software\Classes\tg');
  if OpensThisCopy('{#Links}.tg') then begin
    RegDeleteKeyIncludingSubkeys(HKCU, 'Software\Classes\{#Links}.tg');
    RegDeleteKeyIncludingSubkeys(HKCU, 'Software\{#Links}');
    RegDeleteValue(HKCU, 'Software\RegisteredApplications', 'Telegram');
  end;
end;
