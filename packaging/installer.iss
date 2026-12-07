; Custom Launcher — Windows kurulum sihirbazı (Inno Setup 6)
;   ISCC.exe /DAppVersion=1.5.0 packaging\installer.iss
; Kullanıcı klasörüne kurulur (yönetici izni gerekmez); böylece uygulama içi güncelleme
; exe'yi kendisi değiştirebilir. Yapılandırma (%APPDATA%\CustomLauncher) kaldırmada silinmez.

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif

[Setup]
AppId={{6B6F2B9E-3D1C-4C35-9C1E-7A0B3C2D5E41}
AppName=Custom Launcher
AppVersion={#AppVersion}
AppPublisher=Denizsty
AppPublisherURL=https://github.com/Denizstyy/custom-launcher
AppSupportURL=https://github.com/Denizstyy/custom-launcher/issues
AppUpdatesURL=https://github.com/Denizstyy/custom-launcher/releases
DefaultDirName={localappdata}\Programs\CustomLauncher
DefaultGroupName=Custom Launcher
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=..\dist
OutputBaseFilename=CustomLauncher-Setup
SetupIconFile=..\assets\icons\app.ico
UninstallDisplayIcon={app}\CustomLauncher.exe
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes
LicenseFile=..\LICENSE

[Languages]
Name: "turkish"; MessagesFile: "compiler:Languages\Turkish.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"

[CustomMessages]
turkish.DesktopIcon=Masaüstü kısayolu oluştur
english.DesktopIcon=Create a desktop shortcut
turkish.StartupIcon=Windows açılınca sistem tepsisinde başlat
english.StartupIcon=Start in the system tray when Windows starts
turkish.QuickLaunch=Hızlı başlatıcı kısayolu (Ctrl+Alt+Space)
english.QuickLaunch=Quick launcher shortcut (Ctrl+Alt+Space)

[Tasks]
Name: "desktopicon"; Description: "{cm:DesktopIcon}"
Name: "startup"; Description: "{cm:StartupIcon}"; Flags: unchecked
Name: "quick"; Description: "{cm:QuickLaunch}"

[Files]
Source: "..\dist\CustomLauncher.exe"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{autoprograms}\Custom Launcher"; Filename: "{app}\CustomLauncher.exe"
Name: "{autodesktop}\Custom Launcher"; Filename: "{app}\CustomLauncher.exe"; Tasks: desktopicon
Name: "{userstartup}\Custom Launcher"; Filename: "{app}\CustomLauncher.exe"; Parameters: "--minimized"; Tasks: startup
; Masaüstündeki kısayola atanmış genel kısayol tuşu hızlı başlatıcıyı açar
Name: "{autodesktop}\Custom Launcher (Quick)"; Filename: "{app}\CustomLauncher.exe"; Parameters: "--quick"; HotKey: ctrl+alt+space; Tasks: quick

[Run]
Filename: "{app}\CustomLauncher.exe"; Description: "{cm:LaunchProgram,Custom Launcher}"; Flags: nowait postinstall skipifsilent
