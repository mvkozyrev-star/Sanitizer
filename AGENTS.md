# Sanitizer repository guide

Read `TECHNICAL_DESIGN.md` before making architecture, processing, persistence, security, review, export, packaging, or product-behavior changes.

## Mission

Sanitizer prepares confidential engineering documentation for safe, deliberate use with AI tools. Preserve these invariants in every change:

1. Originals are immutable and remain local.
2. Deterministic sanitization happens before human approval.
3. Unverified or unsupported documents never enter an AI workspace.
4. Export is approved-only, fully scanned, and atomically published.
5. Search indexes and derived artifacts are rebuildable; originals are authoritative.

## Build and validation

```powershell
.\.dotnet\dotnet.exe restore DocumentProcessor.sln
.\.dotnet\dotnet.exe build DocumentProcessor.sln --configuration Release
.\.dotnet\dotnet.exe test DocumentProcessor.sln --configuration Release --no-build
```

Keep dependencies centrally pinned in `Directory.Packages.props`. Run a NuGet vulnerability audit after dependency changes.

## Architecture boundaries

- `Core` has no UI, persistence, or Windows dependencies.
- `Application` coordinates use cases through abstractions.
- `Processing` owns format detection, extraction, sanitization, and verification.
- `Storage` owns portable persistence and the rebuildable catalog.
- `Infrastructure` owns Windows OCR/rendering and durable local orchestration.
- `Export` may publish approved derivatives only; it must never depend on the App assembly.
- `App` is the composition root and WinUI 3 interface.

Architecture boundary tests in `tests/DocumentProcessor.Export.Tests` and `tests/DocumentProcessor.App.Tests` enforce key dependency and privacy rules.

## Product language

Do not claim that Sanitizer produces sanitized native Office, PDF, CAD, or automation files. The approved derivative is normalized Markdown plus verified sanitized PNG visuals. Unsupported source formats remain visible to the user but blocked from approval and export.
