# Sanitizer packaging pipeline - run on Windows from C:\Sanitizer\packaging
#   powershell -ExecutionPolicy Bypass -File build.ps1            (payload + stubs)
#   powershell -ExecutionPolicy Bypass -File build.ps1 -Msix      (+ MSIX package)
#   powershell -ExecutionPolicy Bypass -File build.ps1 -Inno      (+ direct installer, needs Inno Setup 6)
#
# Produces:  packaging\out\pkg\        the raw application layout
#            packaging\out\Sanitizer.msix
#            packaging\out\SanitizerSetup.exe
param(
    [switch]$Msix,
    [switch]$Inno,
    [string]$Version = "1.0.0.0",
    # From Partner Center -> Product identity (after reserving the app name).
    # Defaults build a sideload-testable package.
    [string]$IdentityName = "Sanitizer.Dev",
    [string]$IdentityPublisher = "CN=SanitizerDev",
    [string]$PublisherDisplay = "Sanitizer",
    # Store product id (e.g. 9NXXXXXXXXXX) from Partner Center -> Product
    # identity. Enables the in-app "Check for updates" Store check.
    [string]$StoreId = ""
)
$ErrorActionPreference = "Stop"
# A package that goes to other machines (Store or installer) must carry
# everything: nothing may be left to download after it is installed.
$Strict = $Msix -or $Inno
$Root = Split-Path $PSScriptRoot -Parent           # C:\Sanitizer
$Out  = Join-Path $PSScriptRoot "out"
$Pkg  = Join-Path $Out "pkg"
Write-Host "== Sanitizer build ==" -ForegroundColor Cyan
Write-Host "Root: $Root"
New-Item -Force -ItemType Directory $Out | Out-Null
$Keep = Join-Path $Out "userdata-keep"
function Restore-UserData {
    if (-not (Test-Path $Keep)) { return }
    if (-not (Test-Path "$Pkg\app")) { return }   # nothing to restore into yet
    foreach ($f in Get-ChildItem $Keep) {
        $dst = Join-Path "$Pkg\app" $f.Name
        if (Test-Path $dst) { Remove-Item -Recurse -Force $dst }
        Move-Item $f.FullName $dst
    }
    Remove-Item -Recurse -Force $Keep
    Write-Host "Kept the existing projects, originals and vault of the test app" -ForegroundColor Green
}
# a failed build must not leave the test app without its data
trap { Restore-UserData; break }
if (Test-Path $Pkg) {
    # kill anything still running from a previous test of out\pkg (locks .pyds)
    Get-Process | Where-Object { $_.Path -and $_.Path -like "$Pkg*" } |
        Stop-Process -Force -ErrorAction SilentlyContinue
    Start-Sleep -Milliseconds 700
    # The test app in out\pkg keeps ITS OWN state under app\ (projects list,
    # stored originals, the un-redaction vault and its key, settings). Set it
    # aside so a rebuild never destroys it; it is put back after the build.
    # It goes back only AFTER packaging, so it can never end up inside an
    # MSIX or installer. A set-aside copy left by a failed build wins over
    # whatever a half-built app wrote since.
    foreach ($item in @("data", "private", "settings.json", "config.yaml")) {
        $src = Join-Path "$Pkg\app" $item
        $dst = Join-Path $Keep $item
        if ((Test-Path $src) -and -not (Test-Path $dst)) {
            New-Item -Force -ItemType Directory $Keep | Out-Null
            Move-Item $src $dst
        }
    }
    Remove-Item -Recurse -Force $Pkg
}
New-Item -Force -ItemType Directory $Pkg, "$Pkg\app", "$Pkg\python", "$Pkg\Assets" | Out-Null

# ---------------------------------------------------------------- 1. python
# Bundle the embeddable CPython matching the venv's version, then reuse the
# venv's site-packages verbatim (guaranteed-identical environment).
$VenvPy = Join-Path $Root ".venv\Scripts\python.exe"
$PyVer  = & $VenvPy -c "import sys;print('%d.%d.%d'%sys.version_info[:3])"
Write-Host "Bundling Python $PyVer (embeddable)"
$EmbedZip = Join-Path $Out "python-embed.zip"
if (-not (Test-Path $EmbedZip)) {
    Invoke-WebRequest "https://www.python.org/ftp/python/$PyVer/python-$PyVer-embed-amd64.zip" -OutFile $EmbedZip
}
Expand-Archive $EmbedZip -DestinationPath "$Pkg\python" -Force

# enable site-packages in the embeddable distro
$Pth = Get-ChildItem "$Pkg\python\python*._pth" | Select-Object -First 1
@("python$(($PyVer -split '\.')[0..1] -join '').zip", ".", "Lib", "Lib\site-packages", "import site") |
    Set-Content $Pth.FullName

# Visual C++ runtime, app-local. onnxruntime, OpenCV and other native parts
# need msvcp140*.dll / vcruntime140*.dll; a clean Windows may not have the
# VC++ Redistributable, and the app must not ask for a download later.
$VcNames = @("msvcp140.dll", "msvcp140_1.dll", "msvcp140_2.dll", "msvcp140_atomic_wait.dll",
             "msvcp140_codecvt_ids.dll", "vcruntime140.dll", "vcruntime140_1.dll",
             "concrt140.dll", "vcomp140.dll")
$VcMissing = @()
foreach ($n in $VcNames) {
    $src = Join-Path "$env:WINDIR\System32" $n
    if (Test-Path $src) { Copy-Item $src "$Pkg\python" -Force }
    elseif (-not (Test-Path (Join-Path "$Pkg\python" $n))) { $VcMissing += $n }
}
$VcNeeded = @("msvcp140.dll", "vcruntime140.dll", "vcruntime140_1.dll") | Where-Object { $VcMissing -contains $_ }
if ($VcNeeded) {
    $msg = "Visual C++ runtime files not found on this PC: $($VcNeeded -join ', '). Install the Microsoft Visual C++ Redistributable (x64) and build again."
    if ($Strict) { throw $msg } else { Write-Host "WARNING: $msg" -ForegroundColor Yellow }
} else { Write-Host "Bundled Visual C++ runtime" }

# make sure the venv really holds everything the app loads (some parts, like
# semantic search, are imported lazily and were easy to miss)
Write-Host "Checking / installing Python dependencies in the venv"
& $VenvPy -m pip install --quiet --disable-pip-version-check -r (Join-Path $Root "requirements.txt")
if ($LASTEXITCODE -ne 0) { throw "pip install -r requirements.txt failed - see the messages above" }
& $VenvPy -c "import spacy.util,sys;sys.exit(0 if spacy.util.is_package('en_core_web_lg') else 1)"
if ($LASTEXITCODE -ne 0) {
    Write-Host "Downloading spaCy model en_core_web_lg"
    & $VenvPy -m spacy download en_core_web_lg
    if ($LASTEXITCODE -ne 0) { throw "could not download the spaCy model en_core_web_lg" }
}

# site-packages: copy from the venv, minus what must not ship
Write-Host "Copying site-packages (this is the slow step)"
$SiteSrc = Join-Path $Root ".venv\Lib\site-packages"
$SiteDst = "$Pkg\python\Lib\site-packages"
# Excluded, with why:
#   pymupdf/fitz  - AGPL; AcroForm fields are read with pdfminer (MIT) instead
#   pip/setuptools/wheel - not needed at runtime
#   azure*/msrest/isodate/oauthlib/requests_oauthlib - Azure DocumentIntelligence
#       OCR (presidio + markitdown optional); Sanitizer never calls it
#   pydicom/gdcm  - DICOM medical-imaging engines in presidio; unused
#   edge_tts/edge_playback - markitdown's text-to-speech extra; unused
#   pythonwin/isapi/PyWin32.chm - pywin32 IDE + help; win32com (used) stays
# (matplotlib is kept: presidio's core image_analyzer_engine imports it.)
robocopy $SiteSrc $SiteDst /E /NFL /NDL /NJH /NJS /NP `
    /XD "pymupdf*" "fitz*" "PyMuPDF*" "pip" "setuptools" "wheel" "__pycache__" `
        "azure*" "msrest*" "isodate*" "oauthlib*" "requests_oauthlib*" `
        "pydicom*" "gdcm*" "_gdcm*" "python_gdcm*" "edge_tts*" "edge_playback*" `
        "pythonwin*" "isapi*" `
    /XF "gdcm.py" "PyWin32.chm" | Out-Null
if ($LASTEXITCODE -ge 8) { throw "robocopy site-packages failed" }
Get-ChildItem $SiteDst -Recurse -Directory -Filter "__pycache__" | Remove-Item -Recurse -Force

# presidio-image-redactor's __init__ eagerly imports its Azure + DICOM engines,
# which need the packages we just excluded. Guard those imports so the package
# still loads (image scrubbing uses only the core engines).
$PresInit = Join-Path $SiteDst "presidio_image_redactor\__init__.py"
if (Test-Path $PresInit) {
@'
# isort: skip_file  (patched by Sanitizer build: optional heavy engines guarded)
"""Image Redactor root module."""
import logging

from .ocr import OCR
from .tesseract_ocr import TesseractOCR
from .bbox import BboxProcessor
from .image_processing_engine import ImagePreprocessor
from .image_analyzer_engine import ImageAnalyzerEngine
from .image_redactor_engine import ImageRedactorEngine
from .image_processing_engine import (
    ContrastSegmentedImageEnhancer,
    BilateralFilter,
    SegmentedAdaptiveThreshold,
    ImageRescaling,
)

# Optional engines whose dependencies (Azure SDK / pydicom / gdcm) are not
# bundled. Guarded so importing this package never fails without them.
try:
    from .document_intelligence_ocr import DocumentIntelligenceOCR
except Exception:  # noqa: BLE001
    DocumentIntelligenceOCR = None
try:
    from .image_pii_verify_engine import ImagePiiVerifyEngine
except Exception:  # noqa: BLE001
    ImagePiiVerifyEngine = None
try:
    from .dicom_image_redactor_engine import DicomImageRedactorEngine
    from .dicom_image_pii_verify_engine import DicomImagePiiVerifyEngine
except Exception:  # noqa: BLE001
    DicomImageRedactorEngine = None
    DicomImagePiiVerifyEngine = None

logging.getLogger("presidio-image-redactor").addHandler(logging.NullHandler())

__all__ = [
    "OCR",
    "TesseractOCR",
    "DocumentIntelligenceOCR",
    "BboxProcessor",
    "ImageAnalyzerEngine",
    "ImageRedactorEngine",
    "ImagePreprocessor",
    "ImagePiiVerifyEngine",
    "DicomImageRedactorEngine",
    "DicomImagePiiVerifyEngine",
    "ContrastSegmentedImageEnhancer",
    "BilateralFilter",
    "SegmentedAdaptiveThreshold",
    "ImageRescaling",
]
'@ | Set-Content -Encoding UTF8 $PresInit
    Write-Host "Patched presidio-image-redactor (Azure/DICOM engines made optional)"
}

# tkinter is NOT in the embeddable distro but the folder pickers need it:
# copy it from the venv's base interpreter.
$BaseHome = (Select-String -Path (Join-Path $Root ".venv\pyvenv.cfg") -Pattern '^home = (.+)$').Matches[0].Groups[1].Value.Trim()
Write-Host "Adding tkinter from $BaseHome"
Copy-Item "$BaseHome\Lib\tkinter" "$Pkg\python\Lib\tkinter" -Recurse -Force
Copy-Item "$BaseHome\tcl" "$Pkg\python\tcl" -Recurse -Force
Get-ChildItem "$BaseHome\DLLs" | Where-Object { $_.Name -match '^(_tkinter\.pyd|tcl.*\.dll|tk.*\.dll|zlib1\.dll)$' } |
    Copy-Item -Destination "$Pkg\python" -Force

# ---------------------------------------------------------------- 2. app code
Write-Host "Copying application code"
foreach ($item in @("sanitizer", "serve.py", "requirements.txt",
                    "THIRD-PARTY-LICENSES.md", "config.example.yaml")) {
    $src = Join-Path $Root $item
    if (Test-Path $src) { Copy-Item $src "$Pkg\app\$item" -Recurse -Force }
}
Get-ChildItem "$Pkg\app" -Recurse -Directory -Filter "__pycache__" | Remove-Item -Recurse -Force
Copy-Item (Join-Path $Root "sanitizer.ico") $Pkg -Force

# stamp version + Store id so the in-app update check knows what it is
Set-Content "$Pkg\app\app-version.txt" $Version -Encoding ASCII
if ($StoreId) { Set-Content "$Pkg\app\store-id.txt" $StoreId -Encoding ASCII }

# bundle the Tesseract OCR engine so scanned/printed docs get the most accurate
# CPU OCR on machines with no system Tesseract (the Store build). Place a
# portable Tesseract (tesseract.exe + DLLs + tessdata\eng.traineddata) at
# <root>\tesseract to include it; ocr.py points pytesseract at <ROOT>\tesseract.
$Tess = Join-Path $Root "tesseract"
if (Test-Path (Join-Path $Tess "tesseract.exe")) {
    Copy-Item $Tess "$Pkg\app\tesseract" -Recurse -Force
    Write-Host "Bundled Tesseract engine"
} elseif ($Strict) {
    throw "Tesseract engine not found at $Tess - the package must include it (tesseract.exe, its DLLs and tessdata\eng.traineddata)."
} else {
    Write-Host "WARNING: Tesseract engine not found at $Tess - OCR will fall back to RapidOCR until it's added" -ForegroundColor Yellow
}

# bundle the semantic-search embedding model (~35 MB) so search-by-meaning
# works offline out of the box; skipped with a warning if not downloaded yet
$Bge = Join-Path $Root "models\bge-small-en-v1.5"
$BgeFiles = @{
    "model_quantized.onnx" = "https://huggingface.co/Xenova/bge-small-en-v1.5/resolve/main/onnx/model_quantized.onnx"
    "tokenizer.json"       = "https://huggingface.co/Xenova/bge-small-en-v1.5/resolve/main/tokenizer.json"
}
# fetch it once into <root>\models if it is not there yet (same files and
# URLs the app itself downloads on first use - see sanitizer\semantic.py)
foreach ($name in $BgeFiles.Keys) {
    $dst = Join-Path $Bge $name
    if (-not (Test-Path $dst)) {
        try {
            New-Item -Force -ItemType Directory $Bge | Out-Null
            Write-Host "Downloading semantic model file $name"
            $tmp = "$dst.part"
            Invoke-WebRequest $BgeFiles[$name] -OutFile $tmp
            Move-Item $tmp $dst -Force
        } catch {
            Write-Host "Could not download ${name}: $_" -ForegroundColor Yellow
        }
    }
}
$BgeOk = (Test-Path (Join-Path $Bge "model_quantized.onnx")) -and
         (Test-Path (Join-Path $Bge "tokenizer.json")) -and
         ((Get-Item (Join-Path $Bge "model_quantized.onnx")).Length -gt 10MB)
if ($BgeOk) {
    New-Item -Force -ItemType Directory "$Pkg\app\models" | Out-Null
    Copy-Item $Bge "$Pkg\app\models\bge-small-en-v1.5" -Recurse -Force
    Write-Host "Bundled semantic model"
} elseif ($Strict) {
    # a Store package or installer must work offline out of the box
    throw "Semantic model missing at $Bge and could not be downloaded - the package must include it. Check the internet connection and run the build again."
} else {
    Write-Host "WARNING: semantic model not found at $Bge - package will download it on first use" -ForegroundColor Yellow
}

# self-test: load every runtime component with the BUNDLED interpreter, so a
# package that is missing something fails here instead of on the user's PC
Write-Host "Running package self-test"
$env:SANITIZER_HOME = Join-Path $Out "selftest-home"
& "$Pkg\python\python.exe" (Join-Path $PSScriptRoot "selftest.py") "$Pkg\app" $(if ($Strict) { "--strict" })
$SelfTest = $LASTEXITCODE
Remove-Item Env:\SANITIZER_HOME
foreach ($junk in @("$Pkg\app\data", "$Pkg\app\private", "$Out\selftest-home")) {
    if (Test-Path $junk) { Remove-Item -Recurse -Force $junk }
}

Get-ChildItem "$Pkg" -Recurse -Directory -Filter "__pycache__" | Remove-Item -Recurse -Force
if ($SelfTest -ne 0) { throw "Package self-test failed - the package is incomplete (see [MISSING] lines above)" }

# ---------------------------------------------------------------- 3. assets
foreach ($a in @("StoreLogo.png", "Square150x150Logo.png", "Square44x44Logo.png")) {
    Copy-Item (Join-Path $PSScriptRoot "assets\$a") "$Pkg\Assets\$a" -Force
}

# ---------------------------------------------------------------- 4. stubs
Write-Host "Compiling native stubs"
$Csc = "$env:WINDIR\Microsoft.NET\Framework64\v4.0.30319\csc.exe"
if (-not (Test-Path $Csc)) { throw "csc.exe not found - .NET Framework 4.x required" }

# WebView2 SDK (once) from NuGet
$Wv2Dir = Join-Path $Out "webview2-sdk"
if (-not (Test-Path "$Wv2Dir\lib")) {
    $nupkg = Join-Path $Out "webview2.nupkg.zip"
    Invoke-WebRequest "https://www.nuget.org/api/v2/package/Microsoft.Web.WebView2" -OutFile $nupkg
    Expand-Archive $nupkg -DestinationPath $Wv2Dir -Force
}
$Wv2Lib = (Get-ChildItem "$Wv2Dir\lib" -Directory | Where-Object Name -match "net4" | Select-Object -First 1).FullName
Copy-Item "$Wv2Lib\Microsoft.Web.WebView2.Core.dll" $Pkg -Force
Copy-Item "$Wv2Lib\Microsoft.Web.WebView2.WinForms.dll" $Pkg -Force
Copy-Item "$Wv2Dir\runtimes\win-x64\native\WebView2Loader.dll" $Pkg -Force

& $Csc /nologo /target:winexe /platform:x64 /out:"$Pkg\Sanitizer.exe" `
    /win32icon:"$Root\sanitizer.ico" `
    /r:"$Pkg\Microsoft.Web.WebView2.Core.dll" /r:"$Pkg\Microsoft.Web.WebView2.WinForms.dll" `
    /r:System.Windows.Forms.dll /r:System.Drawing.dll `
    "$PSScriptRoot\src\SanitizerShell.cs"
& $Csc /nologo /target:exe /platform:x64 /out:"$Pkg\sanitizer-mcp.exe" `
    /win32icon:"$Root\sanitizer.ico" "$PSScriptRoot\src\SanitizerMcp.cs"
Write-Host "Stubs OK" -ForegroundColor Green

# ---------------------------------------------------------------- 5. MSIX
if ($Msix) {
    Write-Host "Building MSIX"
    # Store edition - commercial/business license
    Set-Content "$Pkg\app\edition.txt" "Business" -Encoding ASCII
    $manifest = Get-Content (Join-Path $PSScriptRoot "AppxManifest.template.xml") -Raw
    $manifest = $manifest -replace '\{\{IDENTITY_NAME\}\}', $IdentityName `
                          -replace '\{\{IDENTITY_PUBLISHER\}\}', $IdentityPublisher `
                          -replace '\{\{VERSION\}\}', $Version `
                          -replace '\{\{PUBLISHER_DISPLAY\}\}', $PublisherDisplay
    Set-Content "$Pkg\AppxManifest.xml" $manifest -Encoding UTF8

    $MakeAppx = Get-ChildItem "${env:ProgramFiles(x86)}\Windows Kits\10\bin\*\x64\makeappx.exe" -ErrorAction SilentlyContinue |
        Sort-Object FullName -Descending | Select-Object -First 1
    if (-not $MakeAppx) { throw "makeappx.exe not found - install the Windows 10/11 SDK (winget install Microsoft.WindowsSDK)" }
    & $MakeAppx.FullName pack /d $Pkg /p "$Out\Sanitizer.msix" /o
    Write-Host "MSIX at packaging\out\Sanitizer.msix" -ForegroundColor Green
    Write-Host "  Store submission: upload as-is (the Store signs it)."
    Write-Host "  Local sideload test: sign with a self-signed cert first, e.g.:"
    Write-Host '    $c = New-SelfSignedCertificate -Type Custom -Subject "CN=SanitizerDev" -KeyUsage DigitalSignature -FriendlyName SanitizerDev -CertStoreLocation Cert:\CurrentUser\My -TextExtension @("2.5.29.37={text}1.3.6.1.5.5.7.3.3")'
    Write-Host '    signtool sign /fd SHA256 /sha1 $c.Thumbprint packaging\out\Sanitizer.msix'
}

# ---------------------------------------------------------------- 6. Inno
if ($Inno) {
    $Iscc = @("$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe",
              "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe",
              "$env:ProgramFiles\Inno Setup 6\ISCC.exe") |
        Where-Object { Test-Path $_ } | Select-Object -First 1
    if (-not $Iscc) {
        $cmd = Get-Command iscc.exe -ErrorAction SilentlyContinue
        if ($cmd) { $Iscc = $cmd.Source }
    }
    if (-not $Iscc) { throw "Inno Setup 6 not found (winget install JRSoftware.InnoSetup)" }
    # Standalone (Provexar) edition - free for personal, non-commercial use
    Set-Content "$Pkg\app\edition.txt" "Personal" -Encoding ASCII
    # Each /D... must be ONE argument - build the strings first, then quote them,
    # or PowerShell splits "flag=(expr)" into two args and ISCC treats the value
    # as a second script filename.
    $InnoVer = $Version -replace '\.\d+$',''
    & $Iscc "/DVersion=$InnoVer" "/DPkgDir=$Pkg" "$PSScriptRoot\installer.iss"
    if ($LASTEXITCODE -ne 0) { throw "Inno Setup compile failed (exit $LASTEXITCODE)" }
    Write-Host "Installer at packaging\out\SanitizerSetup.exe" -ForegroundColor Green
}
Restore-UserData
Write-Host "Done." -ForegroundColor Cyan
