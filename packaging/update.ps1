# One-click dev update: remove installed Sanitizer, rebuild from C:\Sanitizer,
# sign with the dev certificate (created if missing), install, and launch.
# Run via update.bat (double-click) or:  powershell -ExecutionPolicy Bypass -File update.ps1
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

Write-Host "[1/5] Removing installed Sanitizer (if any)..." -ForegroundColor Cyan
Get-AppxPackage *Sanitizer* -ErrorAction SilentlyContinue | Remove-AppxPackage -ErrorAction SilentlyContinue

Write-Host "[2/5] Building package..." -ForegroundColor Cyan
& powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $PSScriptRoot "build.ps1") -Msix
if ($LASTEXITCODE -ne 0) { throw "build failed" }

Write-Host "[3/5] Signing..." -ForegroundColor Cyan
$c = Get-ChildItem Cert:\CurrentUser\My | Where-Object Subject -eq "CN=SanitizerDev" | Select-Object -First 1
if (-not $c) {
    $c = New-SelfSignedCertificate -Type Custom -Subject "CN=SanitizerDev" -KeyUsage DigitalSignature `
        -FriendlyName SanitizerDev -CertStoreLocation Cert:\CurrentUser\My `
        -TextExtension @("2.5.29.37={text}1.3.6.1.5.5.7.3.3")
    Write-Host "  Created new dev certificate. It must be trusted once (admin):"
    Write-Host "  Import-Certificate -FilePath $PSScriptRoot\out\SanitizerDev.cer -CertStoreLocation Cert:\LocalMachine\TrustedPeople"
    Export-Certificate -Cert $c -FilePath (Join-Path $PSScriptRoot "out\SanitizerDev.cer") | Out-Null
}
$st = Get-ChildItem "${env:ProgramFiles(x86)}\Windows Kits\10\bin\*\x64\signtool.exe" |
    Sort-Object FullName -Descending | Select-Object -First 1
& $st.FullName sign /fd SHA256 /sha1 $c.Thumbprint (Join-Path $PSScriptRoot "out\Sanitizer.msix")
if ($LASTEXITCODE -ne 0) { throw "signing failed" }

Write-Host "[4/5] Installing..." -ForegroundColor Cyan
Add-AppxPackage (Join-Path $PSScriptRoot "out\Sanitizer.msix")

Write-Host "[5/5] Launching..." -ForegroundColor Cyan
$p = Get-AppxPackage *Sanitizer* | Select-Object -First 1
Start-Process "explorer.exe" ("shell:AppsFolder\" + $p.PackageFamilyName + "!Sanitizer")

Write-Host "Update complete." -ForegroundColor Green
