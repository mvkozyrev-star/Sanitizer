# Portable Windows release

## Requirements

- Windows 11, x64
- Enough free disk space to extract and run the application
- No separate .NET or Windows App SDK installation

## Run Sanitizer

1. Download `Sanitizer-1.0.0-win-x64.zip` from the stable DevPost GitHub release. The archive currently contains app version 1.0.5.
2. Extract the entire ZIP to a writable folder. Do not run the executable from inside the ZIP preview.
3. Open the extracted folder and run `Sanitizer.exe`.
4. If Windows SmartScreen appears, select **More info**, verify that the application name is Sanitizer, and select **Run anyway** only if you downloaded it from this repository's release page.

The release is unsigned, so Windows cannot display a verified publisher. The repository release includes a `.sha256` file for integrity checking.

## Verify the download

Run this command from the folder containing both downloaded files:

```powershell
$expected = (Get-Content .\Sanitizer-1.0.0-win-x64.zip.sha256).Split(' ')[0]
$actual = (Get-FileHash .\Sanitizer-1.0.0-win-x64.zip -Algorithm SHA256).Hash
$actual -eq $expected
```

The result must be `True`.

## Privacy behavior

Sanitizer processes documents locally. It does not upload source files or call an AI service. Originals remain immutable; only reviewed, approved derivatives can enter the exported AI-ready workspace.

## Judge sample

Use the fictional inputs in `samples/demo-input` and import `samples/demo-policy.json`. See [the sample walkthrough](../samples/README.md) for the end-to-end flow.

## Troubleshooting

- If the app does not start, confirm that Windows is fully updated and that the ZIP was completely extracted.
- Keep `Sanitizer.exe` in a writable local folder; avoid network shares and protected system folders.
- For product limitations and exact format support, see [supported formats](supported-formats.md).

## Reproduce the package

From a repository checkout with the .NET SDK selected by `global.json`:

```powershell
.\scripts\Build-PortableRelease.ps1 -Version 1.0.5
```

The build script publishes a self-contained WinUI 3 application, performs a startup smoke test with machine-wide .NET discovery disabled, and creates the release ZIP and checksum under `artifacts/release`.
