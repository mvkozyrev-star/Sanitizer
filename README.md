# Sanitizer

Sanitizer is a native Windows application that removes sensitive information from engineering documents, converts large files into structured Markdown with indexed extracted images, and creates a reviewed, AI-ready local package—without uploading the source material.

## Download for Windows

Download the current self-contained x64 build (app version 1.0.5) from the stable DevPost release link: **[Sanitizer for Windows](https://github.com/mvkozyrev-star/Sanitizer/releases/download/v1.0.0/Sanitizer-1.0.0-win-x64.zip)**.

No .NET installation is required. Extract the ZIP completely, then run `Sanitizer.exe`. Because this release build is not code-signed, Windows SmartScreen may ask you to confirm that you want to run it. See [the portable release guide](docs/portable-release.md) for requirements, integrity verification, and troubleshooting.

## OpenAI Build Week 2026

**Track:** Work & Productivity  
**Submission kit:** [submission/DEVPOST_SUBMISSION.md](submission/DEVPOST_SUBMISSION.md)  
**Demo guide:** [submission/DEMO_SCRIPT.md](submission/DEMO_SCRIPT.md)

### Built with Codex and GPT-5.6 Sol

Sanitizer was built end-to-end with **Codex using GPT-5.6 Sol at Medium reasoning effort** throughout the entire project. Codex served as the primary engineering collaborator across product planning, architecture, implementation, the native Windows experience, privacy and review controls, automated testing, debugging, executable packaging, documentation, demo preparation, and the GitHub release.

The human builder directed the product requirements and made the key privacy and workflow decisions. GPT-5.6 Sol and Codex helped translate those decisions into a tested, fully functional product. Sanitizer itself remains entirely local and does not call GPT-5.6 Sol, the OpenAI API, or any other cloud AI service at runtime.

### Judge quick start

For the fastest evaluation, use the downloadable Windows build above and the fictional files in `samples/demo-input` with the reusable policy in `samples/demo-policy.json`.

To run from source instead, use Windows 11 and the .NET SDK selected by `global.json`:

```powershell
dotnet restore DocumentProcessor.sln
dotnet build DocumentProcessor.sln
dotnet test DocumentProcessor.sln --no-build
dotnet run --project src\DocumentProcessor.App\DocumentProcessor.App.csproj -p:Platform=x64
```

Then follow [samples/README.md](samples/README.md).

## What it does

- Creates portable, local project workspaces and preserves immutable originals.
- Accepts files, folders, and bounded ZIP archives through a guided submission flow.
- Applies deterministic Delete and Mask rules to text, metadata, names, and supported visuals.
- Extracts and normalizes TXT, Markdown, CSV, DOCX, XLSX, PPTX, PDF, and common raster images.
- Uses local Windows OCR and permanently rewrites verified image pixels.
- Requires side-by-side human review before sanitized material can be approved.
- Searches approved content, document IDs, revisions, and equipment-style tags through a local SQLite FTS5 catalog.
- Exports only approved material into an atomic AI workspace with `AGENTS.md`, `START_HERE.md`, a portable catalog, relationships, and a final prohibited-term scan.

Native CAD and proprietary automation project formats are intentionally unsupported. They are preserved as originals and cannot be approved or exported. See [docs/supported-formats.md](docs/supported-formats.md) for exact limitations and [docs/security-model.md](docs/security-model.md) for the trust boundaries.

## Build, test, and package

The repository is pinned to .NET SDK 10.0.302 in `global.json`. In the original development workspace, these commands can use the repository-local SDK:

```powershell
.\.dotnet\dotnet.exe build DocumentProcessor.sln
.\.dotnet\dotnet.exe test DocumentProcessor.sln --no-build
```

Create an unsigned x64 MSIX test package:

```powershell
.\.dotnet\dotnet.exe build src\DocumentProcessor.App\DocumentProcessor.App.csproj -p:Platform=x64 -p:Configuration=Release -p:GenerateAppxPackageOnBuild=true -p:AppxPackageSigningEnabled=false
```

The checked-in manifest uses a development identity. Microsoft Store publication still requires a reserved Partner Center identity, production signing, certification, listing details, and clean-device validation.

Create the same self-contained portable ZIP used by the GitHub release:

```powershell
.\scripts\Build-PortableRelease.ps1 -Version 1.0.5
```

The script publishes with `Properties/PublishProfiles/Portable-x64.pubxml`, smoke-tests the executable without a machine-wide .NET runtime, and writes the ZIP plus its SHA-256 checksum to `artifacts/release`.

## Architecture

The solution separates policy-rich domain code from Windows-specific processing:

- `DocumentProcessor.Core`: project, job, document, and sanitization models.
- `DocumentProcessor.Application`: use cases and dependency boundaries.
- `DocumentProcessor.Processing`: discovery, parsing, deterministic sanitization, and verification.
- `DocumentProcessor.Storage`: portable project storage and rebuildable search catalog.
- `DocumentProcessor.Infrastructure`: local orchestration, OCR, rendering, review, and durable queues.
- `DocumentProcessor.Export`: approved-only AI workspace publication.
- `DocumentProcessor.App`: WinUI 3 manager and guided workflows.

Start with the canonical [Technical Design](TECHNICAL_DESIGN.md), then use [docs/architecture.md](docs/architecture.md) and the repository [AGENTS.md](AGENTS.md) for implementation guidance.
