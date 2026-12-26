; Inno Setup script for ANIMUSVAULT (Assaclimi Downloader)
; Build first with: pyinstaller ANIMUSVAULT.spec
; Then compile with Inno Setup 6: iscc installer\ANIMUSVAULT.iss

#define MyAppName "ANIMUSVAULT"
#define MyAppVersion "1.3.0"
#define MyAppPublisher "ANIMUSVAULT"
#define MyAppURL "https://github.com/KHALEDRABBAH/assaclimi-downloader"
#define MyAppExeName "ANIMUSVAULT.exe"

[Setup]
AppId={{B48A1E37-2C7D-4A9E-9A4B-5C31E8D0F411}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
AppPublisherURL={#MyAppURL}
DefaultDirName={localappdata}\Programs\{#MyAppName}
DefaultGroupName={#MyAppName}
PrivilegesRequired=lowest
OutputDir=..\dist
OutputBaseFilename=ANIMUSVAULT_Setup
SetupIconFile=..\assets\branding\animusvault.ico
Compression=lzma2/ultra64
SolidCompression=yes
WizardStyle=modern

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
Source: "..\dist\ANIMUSVAULT\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\browser_extension\*"; DestDir: "{app}\browser_extension"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "{cm:LaunchProgram,{#StringChange(MyAppName, '&', '&&')}}"; Flags: nowait postinstall skipifsilent
