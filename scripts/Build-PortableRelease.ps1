[CmdletBinding()]
param(
    [Parameter()]
    [ValidatePattern('^\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.-]+)?$')]
    [string] $Version = '1.0.2'
)

$ErrorActionPreference = 'Stop'

$repositoryRoot = Split-Path -Parent $PSScriptRoot
$dotnet = Join-Path $repositoryRoot '.dotnet\dotnet.exe'
if (-not (Test-Path -LiteralPath $dotnet)) {
    $dotnet = (Get-Command dotnet -ErrorAction Stop).Source
}

$project = Join-Path $repositoryRoot 'src\DocumentProcessor.App\DocumentProcessor.App.csproj'
$releaseDirectory = Join-Path $repositoryRoot 'artifacts\release'
$publishDirectory = Join-Path $releaseDirectory 'publish-win-x64'
$packageName = "Sanitizer-$Version-win-x64"
$stagingDirectory = Join-Path $releaseDirectory $packageName
$archivePath = "$stagingDirectory.zip"
$checksumPath = "$archivePath.sha256"

$resolvedReleaseDirectory = [System.IO.Path]::GetFullPath($releaseDirectory).TrimEnd('\') + '\'
foreach ($targetPath in @($publishDirectory, $stagingDirectory, $archivePath, $checksumPath)) {
    $resolvedTargetPath = [System.IO.Path]::GetFullPath($targetPath)
    if (-not $resolvedTargetPath.StartsWith($resolvedReleaseDirectory, [System.StringComparison]::OrdinalIgnoreCase)) {
        throw "Refusing to clean a path outside the release directory: $resolvedTargetPath"
    }
}

Remove-Item -LiteralPath $publishDirectory -Recurse -Force -ErrorAction SilentlyContinue
Remove-Item -LiteralPath $stagingDirectory -Recurse -Force -ErrorAction SilentlyContinue
Remove-Item -LiteralPath $archivePath -Force -ErrorAction SilentlyContinue
Remove-Item -LiteralPath $checksumPath -Force -ErrorAction SilentlyContinue

& $dotnet publish $project `
    --configuration Release `
    --runtime win-x64 `
    --self-contained true `
    -p:Platform=x64 `
    -p:PublishProfile=Portable-x64 `
    -o $publishDirectory
if ($LASTEXITCODE -ne 0) {
    throw "Portable publish failed with exit code $LASTEXITCODE."
}

New-Item -ItemType Directory -Force -Path $stagingDirectory | Out-Null
Copy-Item -Path (Join-Path $publishDirectory '*') -Destination $stagingDirectory -Recurse
Get-ChildItem -LiteralPath $stagingDirectory -Filter '*.pdb' -Recurse | Remove-Item -Force
Copy-Item -LiteralPath (Join-Path $repositoryRoot 'packaging\README.md') -Destination (Join-Path $stagingDirectory 'README.md')
Copy-Item -LiteralPath (Join-Path $repositoryRoot 'samples') -Destination (Join-Path $stagingDirectory 'samples') -Recurse

$previousDotnetRoot = $env:DOTNET_ROOT
$previousMultilevelLookup = $env:DOTNET_MULTILEVEL_LOOKUP
try {
    $env:DOTNET_ROOT = Join-Path $repositoryRoot 'artifacts\missing-runtime'
    $env:DOTNET_MULTILEVEL_LOOKUP = '0'
    $process = Start-Process -FilePath (Join-Path $stagingDirectory 'Sanitizer.exe') -WorkingDirectory $stagingDirectory -PassThru
    Start-Sleep -Seconds 8
    if ($process.HasExited) {
        throw "Portable smoke test failed with exit code $($process.ExitCode)."
    }

    Stop-Process -Id $process.Id -Force
}
finally {
    $env:DOTNET_ROOT = $previousDotnetRoot
    $env:DOTNET_MULTILEVEL_LOOKUP = $previousMultilevelLookup
}

Compress-Archive -LiteralPath $stagingDirectory -DestinationPath $archivePath -CompressionLevel Optimal
$hash = (Get-FileHash -LiteralPath $archivePath -Algorithm SHA256).Hash.ToLowerInvariant()
Set-Content -LiteralPath $checksumPath -Value "$hash  $([System.IO.Path]::GetFileName($archivePath))" -Encoding ascii

Write-Host "Created $archivePath"
Write-Host "SHA-256 $hash"
