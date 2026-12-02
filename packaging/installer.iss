; Sanitizer - direct-distribution installer (Inno Setup 6.1+)
; Built by build.ps1 -Inno from the same payload as the MSIX.
#ifndef Version
  #define Version "1.0.0"
#endif
#ifndef PkgDir
  #define PkgDir "out\\pkg"
#endif

[Setup]
AppId={{8B7C51D4-52E1-4E7B-9E1B-5A6C0A2F3D91}
AppName=Sanitizer
AppVersion={#Version}
AppPublisher=Provexar
AppPublisherURL=https://provexar.ai
AppSupportURL=https://provexar.ai
AppContact=info@provexar.ai
DefaultDirName={autopf}\Sanitizer
DefaultGroupName=Sanitizer
DisableProgramGroupPage=yes
OutputDir=out
OutputBaseFilename=SanitizerSetup
SetupIconFile=..\sanitizer.ico
Compression=lzma2/max
SolidCompression=yes
ArchitecturesInstallIn64BitMode=x64compatible
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
UninstallDisplayIcon={app}\Sanitizer.exe
ChangesEnvironment=yes

[Files]
Source: "{#PkgDir}\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion; Excludes: "AppxManifest.xml,Assets\*"
; marks the install as non-portable: user data goes to %LOCALAPPDATA%\Sanitizer
Source: "installed.marker"; DestDir: "{app}\app"

[Icons]
Name: "{autoprograms}\Sanitizer"; Filename: "{app}\Sanitizer.exe"
Name: "{autodesktop}\Sanitizer"; Filename: "{app}\Sanitizer.exe"

[Registry]
; put sanitizer-mcp on PATH so assistant configs can use the bare command,
; identical to the MSIX App Execution Alias behaviour
Root: HKCU; Subkey: "Environment"; ValueType: expandsz; ValueName: "Path"; \
  ValueData: "{olddata};{app}"; Check: NeedsAddPath(ExpandConstant('{app}'))

[Run]
; WebView2 Evergreen runtime, if it was downloaded during setup (missing on
; some Windows 10 machines; always present on Windows 11)
Filename: "{tmp}\MicrosoftEdgeWebView2Setup.exe"; Parameters: "/silent /install"; \
  StatusMsg: "Installing Microsoft WebView2 Runtime..."; \
  Check: FileExists(ExpandConstant('{tmp}\MicrosoftEdgeWebView2Setup.exe'))
Filename: "{app}\Sanitizer.exe"; Description: "Start Sanitizer"; Flags: nowait postinstall skipifsilent

[Code]
var
  DownloadPage: TDownloadWizardPage;

function NeedsAddPath(Dir: string): Boolean;
var
  Path: string;
begin
  if not RegQueryStringValue(HKCU, 'Environment', 'Path', Path) then
  begin
    Result := True;
    exit;
  end;
  Result := Pos(';' + Uppercase(Dir) + ';', ';' + Uppercase(Path) + ';') = 0;
end;

function WebView2Installed: Boolean;
var
  V: string;
begin
  Result :=
    RegQueryStringValue(HKLM,
      'SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}',
      'pv', V) or
    RegQueryStringValue(HKCU,
      'Software\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}',
      'pv', V);
  if Result then
    Result := (V <> '') and (V <> '0.0.0.0');
end;

procedure InitializeWizard;
begin
  DownloadPage := CreateDownloadPage(SetupMessage(msgWizardPreparing),
    SetupMessage(msgPreparingDesc), nil);
end;

function NextButtonClick(CurPageID: Integer): Boolean;
begin
  Result := True;
  if (CurPageID = wpReady) and (not WebView2Installed) then
  begin
    DownloadPage.Clear;
    DownloadPage.Add('https://go.microsoft.com/fwlink/p/?LinkId=2124703',
      'MicrosoftEdgeWebView2Setup.exe', '');
    DownloadPage.Show;
    try
      try
        DownloadPage.Download;
      except
        // offline or blocked - setup continues, but say so now instead of
        // leaving it to a surprise on first start
        MsgBox('Sanitizer needs the Microsoft Edge WebView2 Runtime, which is not on this PC and could not be downloaded now.' + #13#10#13#10 +
               'Setup will continue. Before starting Sanitizer, connect to the internet and run this installer again, or install the WebView2 Runtime from Microsoft.',
               mbInformation, MB_OK);
      end;
    finally
      DownloadPage.Hide;
    end;
  end;
end;
