; Trisha Voice Typing v1.1.0 — Windows 11 Installer (Inno Setup)
; Creates Desktop icon, Start Menu shortcut, clean uninstaller, NO admin UAC required!

#define MyAppName "Trisha Voice Typing"
#define MyAppVersion "1.1.0"
#define MyAppPublisher "Vikram Bosak"
#define MyAppURL "https://vikram-bosak.github.io/trisha-voice-typing-windows/"
#define MyAppExeName "TrishaVoiceTyping-Portable-v1.1.0.exe"

[Setup]
AppId={{7B6F5C41-3C8E-4A9E-9A1B-1E4F9D3B82A1}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
AppPublisherURL={#MyAppURL}
DefaultDirName={localappdata}\Programs\TrishaVoiceTyping
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=..\dist
OutputBaseFilename=TrishaVoiceTyping-Setup-v1.1.0
SetupIconFile=..\assets\icon.ico
UninstallDisplayIcon={app}\{#MyAppExeName}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Create a Desktop shortcut icon (recommended)"; GroupDescription: "Shortcuts:"
Name: "startup"; Description: "Start Trisha Voice Typing automatically with Windows 11"; GroupDescription: "Startup:"; Flags: unchecked

[Files]
Source: "..\dist\{#MyAppExeName}"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{autoprograms}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; IconFilename: "{app}\{#MyAppExeName}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; IconFilename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "TrishaVoiceTyping"; ValueData: """{app}\{#MyAppExeName}"""; Flags: uninsdeletevalue; Tasks: startup

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "Launch {#MyAppName} now"; Flags: nowait postinstall skipifsilent
