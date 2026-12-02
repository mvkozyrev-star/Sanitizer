# Packaging Sanitizer for distribution

One payload, two channels: an **MSIX** for the Microsoft Store and an
**Inno Setup installer** for direct sales. Both bundle their own Python —
customers install nothing else.

## What ships

```
pkg/
  Sanitizer.exe          native WebView2 window + engine launcher (own icon/identity)
  sanitizer-mcp.exe      stdio MCP stub — what Claude/Codex configs invoke
  python/                embeddable CPython + full site-packages (+ tkinter)
  app/                   sanitizer/, mcp_server/, serve.py, licenses
  Assets/                Store logos
```

User data never lives in the install folder: everything mutable goes to
`%LOCALAPPDATA%\Sanitizer` (the code detects a read-only install
automatically; `SANITIZER_HOME` overrides). Assistant registration in
packaged mode writes the bare command `sanitizer-mcp` — provided by the MSIX
App Execution Alias or the installer's PATH entry — so configs survive
updates and never point into protected folders.

## Build (on the Windows machine, from C:\Sanitizer\packaging)

```powershell
powershell -ExecutionPolicy Bypass -File build.ps1              # payload + stubs
powershell -ExecutionPolicy Bypass -File build.ps1 -Msix        # + Store package
powershell -ExecutionPolicy Bypass -File build.ps1 -Inno        # + direct installer
```

Prerequisites (first run only): Windows 10/11 SDK for makeappx
(`winget install Microsoft.WindowsSDK`), Inno Setup 6 for the direct
installer (`winget install JRSoftware.InnoSetup`). The C# compiler and
robocopy ship with Windows; the WebView2 SDK is fetched from NuGet once.
IMPORTANT: uninstall PyMuPDF from the venv before building
(`.venv\Scripts\pip uninstall pymupdf`) — the build excludes it anyway, but
keep the source venv clean.

## Microsoft Store submission

1. Partner Center → register (individual fee is currently waived) → reserve
   the name "Sanitizer" (or fallback) → Product identity page.
2. Rebuild with the real identity:
   `build.ps1 -Msix -IdentityName "12345Publisher.Sanitizer" -IdentityPublisher "CN=..." -PublisherDisplay "..." -Version 1.0.0.0`
3. Upload `out\Sanitizer.msix` — the Store signs it; no certificate needed.
4. In the submission, the `runFullTrust` + `unvirtualizedResources`
   capabilities require a short justification. Use: *"Desktop app; writes MCP
   server registration entries into configuration files that other installed
   applications (Claude, Codex IDEs) read at startup. Virtualized writes
   would make those entries invisible to the target applications."*
5. Listing needs a privacy policy URL. Honest one-liner: all processing is
   local; the app collects and transmits nothing.
6. Payment: Win32 apps may use your own commerce (0% Store cut) or Store
   billing.

## Local sideload test (before submitting)

```powershell
$c = New-SelfSignedCertificate -Type Custom -Subject "CN=SanitizerDev" -KeyUsage DigitalSignature -FriendlyName SanitizerDev -CertStoreLocation Cert:\CurrentUser\My -TextExtension @("2.5.29.37={text}1.3.6.1.5.5.7.3.3")
signtool sign /fd SHA256 /sha1 $c.Thumbprint out\Sanitizer.msix
# import the cert into Trusted People (certmgr), then double-click the .msix
```

Verify after install: app opens in its own window with the shield icon;
`sanitizer-mcp` runs from any terminal; ingest a PDF; check `%LOCALAPPDATA%\Sanitizer`
holds the data; confirm ~/.claude.json gained the sanitizer entry with
command "sanitizer-mcp" (this is the unvirtualizedResources check).

## Known seams

- The portable C:\Sanitizer install keeps working exactly as before
  (HOME == ROOT there; nothing moved).
- Existing portable users switching to the packaged app start with empty
  projects (data lives in a new location). Copy `data/`, `private/`, `models/`
  from C:\Sanitizer into %LOCALAPPDATA%\Sanitizer to migrate.
- Tesseract remains optional/user-installed; the bundled RapidOCR covers OCR.
- Model downloads (spaCy lg, bge embeddings) go to %LOCALAPPDATA%\Sanitizer\models
  at first use, keeping the package ~600 MB instead of ~1.5 GB.
