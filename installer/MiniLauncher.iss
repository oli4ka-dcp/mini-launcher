#ifndef AppVersion
  #define AppVersion "3.11.0"
#endif

#define AppName "Мини-Лаунчер"
#define AppExeName "MiniLauncher.exe"

[Setup]
AppId=MiniLauncher
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher=oli4ka-dcp
AppPublisherURL=https://github.com/oli4ka-dcp/mini-launcher
AppSupportURL=https://t.me/MiniLauncher_support_bot
AppUpdatesURL=https://oli4ka-dcp.github.io/mini-launcher/
AppCopyright=© 2026 oli4ka-dcp
AppComments=Лёгкий лаунчер Minecraft для Windows
DefaultDirName={localappdata}\Programs\MiniLauncher
DefaultGroupName={#AppName}
DisableDirPage=yes
DisableProgramGroupPage=yes
DisableWelcomePage=no
AllowNoIcons=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
OutputDir=..\release
OutputBaseFilename=MiniLauncher-Setup-{#AppVersion}
SetupIconFile=..\web\assets\icon.ico
UninstallDisplayIcon={app}\{#AppExeName}
UninstallDisplayName={#AppName}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
SetupLogging=yes
SetupMutex=MiniLauncherSetupMutex
CloseApplications=yes
RestartApplications=no
VersionInfoVersion={#AppVersion}.0
VersionInfoTextVersion={#AppVersion}
VersionInfoProductVersion={#AppVersion}
VersionInfoProductName={#AppName}
VersionInfoCompany=oli4ka-dcp
VersionInfoDescription=Установщик Мини-Лаунчера
VersionInfoCopyright=© 2026 oli4ka-dcp

[Languages]
Name: "russian"; MessagesFile: "compiler:Languages\Russian.isl"

[Tasks]
Name: "desktopicon"; Description: "Создать ярлык на рабочем столе"; GroupDescription: "Дополнительно:"

[Files]
Source: "..\dist\MiniLauncher.exe"; DestDir: "{app}"; DestName: "{#AppExeName}"; Flags: ignoreversion

[Icons]
Name: "{autoprograms}\{#AppName}"; Filename: "{app}\{#AppExeName}"; WorkingDir: "{app}"; IconFilename: "{app}\{#AppExeName}"; Comment: "Мини-Лаунчер"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExeName}"; WorkingDir: "{app}"; IconFilename: "{app}\{#AppExeName}"; Tasks: desktopicon; Comment: "Мини-Лаунчер"

[Run]
Filename: "{app}\{#AppExeName}"; Description: "Запустить {#AppName}"; Flags: nowait postinstall skipifsilent

[Code]
var
  DeleteUserData: Boolean;

function GetDataDir(): String;
var
  EnvDir: String;
begin
  EnvDir := Trim(GetEnv('MINI_LAUNCHER_DATA'));
  if EnvDir <> '' then
    Result := EnvDir
  else
    Result := ExpandConstant('{userappdata}\MiniLauncher');
end;

function IsTruthyEnv(const Name: String): Boolean;
var
  Value: String;
begin
  Value := LowerCase(Trim(GetEnv(Name)));
  Result := (Value = '1') or (Value = 'true') or (Value = 'yes') or (Value = 'да');
end;

function InitializeUninstall(): Boolean;
var
  DataDir: String;
  EnvDelete: String;
begin
  Result := True;
  DeleteUserData := False;
  DataDir := GetDataDir();
  EnvDelete := Trim(GetEnv('MINI_LAUNCHER_UNINSTALL_DELETE_DATA'));
  if EnvDelete <> '' then
    DeleteUserData := IsTruthyEnv('MINI_LAUNCHER_UNINSTALL_DELETE_DATA') and DirExists(DataDir)
  else if DirExists(DataDir) then
  begin
    DeleteUserData := MsgBox(
      'Удалить также данные пользователя?' + #13#10 + #13#10 +
      'Папка данных:' + #13#10 + DataDir + #13#10 + #13#10 +
      'В ней хранятся настройки, инстансы, миры, моды и серверы. ' +
      'Нажмите «Да», чтобы удалить её вместе с программой, или «Нет», чтобы сохранить данные для повторной установки.',
      mbConfirmation,
      MB_YESNO or MB_DEFBUTTON2) = idYes;
  end;
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  DataDir: String;
begin
  if (CurUninstallStep = usUninstall) and DeleteUserData then
  begin
    DataDir := GetDataDir();
    if (DataDir <> '') and DirExists(DataDir) then
      DelTree(DataDir, True, True, True);
  end;
end;
