; Inno Setup script for the Windows installer.
; Built by scripts/build_local.py when Inno Setup 6 (ISCC.exe) is available:
;   ISCC.exe /DAppVersion=1.0.0 /DSourceDir=<dist\AudioMastering> /DOutputDir=<dist-release> /DOutputName=<name> installer.iss
#ifndef AppVersion
  #define AppVersion "1.0.0"
#endif

[Setup]
AppId={{8C1E6F2A-4B7D-4E37-9C0B-5D2F9A1E7B44}
AppName=Audio Mastering
AppVersion={#AppVersion}
AppVerName=Audio Mastering {#AppVersion}
DefaultDirName={autopf}\Audio Mastering
DefaultGroupName=Audio Mastering
DisableProgramGroupPage=yes
; Installs for the current user without administrator rights; an all-users install can be chosen.
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir={#OutputDir}
OutputBaseFilename={#OutputName}
SetupIconFile={#SourceDir}\..\..\assets\icons\app.ico
UninstallDisplayIcon={app}\AudioMastering.exe
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
MinVersion=10.0

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[Files]
Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\Audio Mastering"; Filename: "{app}\AudioMastering.exe"
Name: "{group}\Uninstall Audio Mastering"; Filename: "{uninstallexe}"
Name: "{autodesktop}\Audio Mastering"; Filename: "{app}\AudioMastering.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\AudioMastering.exe"; Description: "{cm:LaunchProgram,Audio Mastering}"; Flags: nowait postinstall skipifsilent
