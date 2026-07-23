# Sanitizer Technical Design

**Audience:** ChatGPT, Codex, maintainers, reviewers, and release engineers  
**Status:** Canonical implementation-grounded design  
**Current local product version:** 1.0.5  
**Platform:** Windows 11, x64 validated  
**Last verified:** 2026-07-23

## 1. Instructions for ChatGPT

Use this document as the primary technical handoff for the repository. Before proposing or implementing a change:

1. Preserve every invariant in Section 4.
2. Verify claims against the current source; do not turn roadmap items into implemented features.
3. Keep document processing local and deterministic.
4. Never add an OpenAI, ChatGPT, telemetry, analytics, or remote crash-reporting call without explicit product approval and a new threat-model review.
5. Do not claim that Sanitizer produces sanitized native Office, PDF, CAD, or proprietary automation files.
6. Treat normalized Markdown and verified sanitized PNGs as the approved derivative formats.
7. Keep originals immutable, unsupported inputs blocked, review mandatory, and export approved-only.
8. Run the Release build and full test suite after product changes.
9. Update this document whenever architecture, persistence contracts, security boundaries, or release behavior changes.

The current executable and repository are named **Sanitizer**. A possible product rename has been discussed but is not approved in code, packaging, GitHub, or release metadata. Do not rename the product implicitly.

## 2. Product definition

Sanitizer is a native Windows application that:

- imports confidential engineering documents without uploading them;
- preserves an immutable local copy of every original;
- extracts text, metadata, and supported raster visuals;
- applies deterministic Delete or Mask rules;
- independently verifies the generated derivatives;
- requires explicit human review and approval;
- creates searchable, structured Markdown with indexed sanitized images; and
- publishes an atomic, local, AI-ready workspace containing approved material only.

Sanitizer itself does **not** call ChatGPT, GPT-5.6, the OpenAI API, or another cloud AI service at runtime. Codex with GPT-5.6 Sol at Medium reasoning effort was used to build the product, but it is not a runtime dependency.

### 2.1 Primary users

- Engineers preparing project documentation for local or separately governed AI use.
- Project managers assembling reviewed technical context.
- Security-conscious reviewers responsible for approving derivatives.
- Organizations that cannot upload source documents to a third-party service.

### 2.2 Core user outcome

Convert heavy, heterogeneous, confidential project files into a reviewed local package that an AI coding or analysis tool can navigate efficiently, while preventing source files and unverified derivatives from crossing the export boundary.

## 3. Scope

### 3.1 Implemented

- Portable local projects.
- File, folder, and guarded ZIP intake.
- Durable bounded background processing.
- TXT, Markdown, CSV, DOCX, XLSX, PPTX, PDF, and common raster-image extraction.
- Deterministic text, metadata, filename, folder-name, drawing, and image targets.
- Local Windows OCR and permanent pixel rewriting.
- Independent verification before review and again before approval/export.
- Side-by-side text and visual review.
- Per-occurrence restoration and manual visual redaction.
- Approved-only portable catalog, relationships, Markdown index, and SQLite FTS5 search.
- Atomic AI workspace export.
- Self-contained portable Windows x64 package.
- Development MSIX configuration for x64 and ARM64.

### 3.2 Explicitly not implemented

- Cloud document upload or processing.
- Runtime OpenAI or ChatGPT integration.
- Sanitized native DOCX, XLSX, PPTX, or PDF output.
- Native DWG, DXF, CAD, PLC, DCS, or proprietary automation-project sanitization.
- Guaranteed interpretation of formulas, macros, animations, video, vector drawings, or native application behavior.
- Production Microsoft Store identity, production signing, or completed Store certification.
- Parser process isolation.

## 4. Non-negotiable invariants

1. **Originals are immutable and local.**
2. **Rules are deterministic.** The LLM is never a sanitization decision-maker.
3. **Generated output is not trusted merely because it was generated.**
4. **Independent verification precedes approval.**
5. **Human approval is required before catalog eligibility.**
6. **Unsupported or unverifiable content cannot be approved or exported.**
7. **Exports read only approved and verified catalog records.**
8. **The complete export tree is scanned before publication.**
9. **Exports publish atomically; partial workspaces are removed on failure.**
10. **Portable JSON, JSONL, Markdown, and sanitized files are authoritative.**
11. **SQLite is a disposable search projection.**
12. **Routine logs must not contain document text, sensitive phrases, images, or user-selected source paths.**
13. **Cancellation and failure must never damage originals.**
14. **Product documentation must describe normalized derivatives honestly.**

## 5. System context

```mermaid
flowchart LR
    User["Engineer or reviewer"] --> App["Sanitizer WinUI 3 app"]
    App --> Project["Portable local project"]
    Project --> Originals["Immutable originals"]
    Project --> Working["Untrusted working artifacts"]
    Project --> Review["Pending human review"]
    Project --> Approved["Approved sanitized Markdown and PNGs"]
    Approved --> Search["Rebuildable SQLite search"]
    Approved --> Export["Atomic AI-ready workspace"]
    Export --> ExternalAI["Separately governed AI tool"]

    App -. "No runtime document upload" .-> Cloud["Cloud services"]
```

The exported workspace can later be opened by ChatGPT, Codex, or another AI tool under the user's separate security policy. That downstream use is outside Sanitizer's runtime boundary.

## 6. Technology stack

| Area | Implementation |
|---|---|
| Language | C# 14 |
| Runtime | .NET 10, pinned to SDK 10.0.302 |
| Desktop UI | WinUI 3, Windows App SDK 2.3.1 |
| MVVM | CommunityToolkit.Mvvm 8.4.2 |
| Hosting and DI | Microsoft.Extensions.Hosting 10.0.10 |
| Portable persistence | JSON, JSONL, Markdown, local files |
| Search projection | Microsoft.Data.Sqlite 10.0.10 with SQLite FTS5 |
| PDF text extraction | PdfPig 0.1.14 |
| Raster processing | SkiaSharp 4.150.1 |
| OCR and PDF rendering | Local Windows APIs |
| Logging | Serilog file sink |
| Tests | xUnit 2.9.3 |
| Packaging | Self-contained portable x64 ZIP; single-project MSIX configuration |

Central dependency versions are defined in `Directory.Packages.props`. Nullable reference types, implicit usings, deterministic compilation, and warnings-as-errors are enabled in `Directory.Build.props`.

## 7. Solution architecture

```mermaid
flowchart TD
    App["DocumentProcessor.App<br/>WinUI, composition root, view models"]
    Infra["DocumentProcessor.Infrastructure<br/>Windows OCR/rendering, queue, orchestration, review"]
    Export["DocumentProcessor.Export<br/>approved-only workspace publication"]
    Storage["DocumentProcessor.Storage<br/>portable files, jobs, SQLite projection"]
    Processing["DocumentProcessor.Processing<br/>discovery, detection, extraction, rules, verification"]
    Application["DocumentProcessor.Application<br/>use cases and ports"]
    Core["DocumentProcessor.Core<br/>domain records and invariants"]

    App --> Infra
    App --> Export
    App --> Storage
    App --> Processing
    App --> Application
    Infra --> Processing
    Infra --> Storage
    Infra --> Application
    Export --> Processing
    Export --> Storage
    Export --> Application
    Storage --> Application
    Processing --> Core
    Application --> Core
    Storage --> Core
    Infra --> Core
    Export --> Core
```

### 7.1 Project responsibilities

#### `DocumentProcessor.Core`

- Project manifests and safe project names.
- Submission metadata and source definitions.
- Sanitization rule model, scopes, targets, and validation.
- Durable job, step, and document-progress records.
- Basic document support records.
- No UI, persistence, Windows, or document-library dependencies.

#### `DocumentProcessor.Application`

- Project and submission use cases.
- Persistence, processing, queue, and review abstractions.
- Project-scoped rule merging.
- Durable resume, cancel, and retry coordination.

#### `DocumentProcessor.Processing`

- File discovery and temporary-file exclusion.
- Content-signature format detection.
- Guarded ZIP extraction.
- Text, Open XML, and PDF adapters.
- Deterministic text sanitization.
- Independent prohibited-term verification.
- Visual-sanitization abstraction.

#### `DocumentProcessor.Storage`

- Portable project layout.
- Atomic text-file writes.
- Project manifest and policy persistence.
- Durable JSON job checkpoints.
- Portable catalog and rebuildable SQLite FTS5 projection.

#### `DocumentProcessor.Infrastructure`

- Bounded background queue.
- End-to-end local submission orchestration.
- Original-copy behavior and quarantine.
- Windows visual rendering, OCR, pixel rewriting, and verification.
- Review reports, decisions, approval, rejection, catalog updates, and relationship generation.

#### `DocumentProcessor.Export`

- Available-discipline discovery from approved records.
- Approved-record filtering.
- Workspace staging and file copying.
- Catalog path rewriting.
- Full-tree verification.
- Atomic publication.

#### `DocumentProcessor.App`

- WinUI composition root.
- Main project dashboard.
- Four-step submission wizard.
- Review queue.
- Search and export dialogs.
- Recent-project shortcuts and UI-only preferences.

## 8. Dependency injection and lifetime

`App.xaml.cs` builds one generic host and registers each layer through its `Add*` extension method.

- Domain services, repositories, adapters, queue, and export service are singletons.
- Submission and review view models are transient.
- The main-window view model, recent-project store, and policy-file service are singletons.
- `BoundedSubmissionQueue` is both the `ISubmissionQueue` implementation and a hosted background service.
- The host starts before the main window is created and receives a bounded shutdown request when the window closes.

On supported Windows builds, `IVisualSanitizationService` resolves to `WindowsVisualSanitizationService`. Non-Windows compilation resolves it to an unavailable implementation that must block visual approval rather than pretend support.

## 9. Domain model

### 9.1 Project

`ProjectManifest` contains:

- `ProjectId`
- validated project `Name`
- schema version
- created and updated timestamps
- archived flag
- category records retained in the portable schema

The inactive category tree and top navigation strip were removed from the current UI. Categories or navigation items must not be presented until they perform real filtering, organization, or view switching.

### 9.2 Submission

`SubmissionDefinition` contains:

- a stable submission ID;
- submission metadata;
- one or more file or folder sources;
- the effective sanitization rules; and
- a creation timestamp.

Metadata can include project phase, discipline, document status, revision behavior, issue date, and notes.

### 9.3 Sanitization rule

A `SanitizationRule` has:

- a stable `RuleId`;
- source phrase in `Find`;
- `Delete` or `Mask` action;
- optional replacement;
- case, whole-word, and variation matching settings;
- scope;
- selected targets;
- enablement; and
- precedence.

Scopes:

- `CurrentFile`
- `Submission`
- `Project`

Targets are flags:

- `DocumentContent`
- `DrawingsAndImages`
- `Metadata`
- `FileNames`
- `FolderNames`

Project rules are persisted in `sanitization-policy.json`. Submission and current-file rules are embedded in the durable job. Imported current-file rules are normalized to submission scope because an external policy file cannot safely preserve another machine's selected absolute file path.

### 9.4 Job

`JobRecord` is the durable processing checkpoint. It contains:

- job and project IDs;
- submission name and source path;
- the complete saved submission definition;
- job status;
- created and updated timestamps;
- the full pipeline step list;
- per-document progress;
- safe failure code and message.

Job statuses:

- `Pending`
- `Running`
- `Completed`
- `Failed`
- `Skipped`
- `Canceled`

Per-document stages:

- `Waiting`
- `Validating`
- `CopyingOriginal`
- `Reading`
- `Sanitizing`
- `Verifying`
- `AwaitingReview`
- `Unsupported`
- `Completed`
- `Failed`
- `Canceled`

Retries create a new job whose submission name ends in `(retry)`; the earlier attempt remains as immutable history.

## 10. Portable project contract

```text
<project-root>/
├─ project.json
├─ sanitization-policy.json
├─ originals/
├─ working/
│  ├─ extracted-text/
│  ├─ rendered-pages/
│  ├─ extracted-images/
│  ├─ ocr/
│  ├─ jobs/
│  ├─ quarantine/
│  └─ archive/
├─ review/
│  ├─ pending/
│  ├─ flagged/
│  └─ reports/
├─ sanitized/
│  ├─ documents/
│  ├─ drawings/
│  └─ images/
├─ index/
│  ├─ catalog.jsonl
│  ├─ relationships.jsonl
│  ├─ terminology.md
│  ├─ project-index.md
│  └─ catalog.sqlite
├─ exports/
└─ logs/
```

`project.json`, policies, jobs, review reports, sanitized derivatives, JSONL indexes, and Markdown indexes are portable sources of truth. `catalog.sqlite` may be deleted and rebuilt.

All project-relative paths are resolved through `ProjectFileSystem.ResolveInsideRoot`. Rooted paths and paths escaping the project root are rejected.

Recent-project shortcuts are UI state stored outside projects under the current user's local application data. Removing a recent-project entry removes only the shortcut, never the project directory.

## 11. Intake workflow

The submission wizard has four steps:

1. **Select sources**
   - Add files or folders.
   - Optional recursive folder discovery.
   - Drag-and-drop support.
   - Display file count, total bytes, excluded temporary files, and unsupported files.
2. **Describe submission**
   - Name is required.
   - Optional project phase, discipline, status, date, notes, and revision settings.
3. **Define policy**
   - Add, edit, duplicate, enable, or remove rules.
   - Add multiple phrases in bulk.
   - Set action, replacement, match behavior, scope, and targets.
   - Import or export JSON/CSV policy data.
4. **Confirm**
   - Review source and policy summary.
   - Queue the durable submission.

Submission creation validates source existence and policy errors before a job is persisted.

## 12. Processing pipeline

```mermaid
flowchart TD
    Discover["Discover files"] --> Validate["Validate path, type, and limits"]
    Validate --> Hash["Calculate SHA-256"]
    Hash --> Duplicate{"Duplicate?"}
    Duplicate -- "Yes" --> Skip["Record safe skip"]
    Duplicate -- "No" --> Original["Copy immutable original"]
    Original --> Detect["Detect actual format by signature"]
    Detect --> Supported{"Supported adapter?"}
    Supported -- "No" --> Unsupported["Record unsupported; block approval"]
    Supported -- "Yes" --> Extract["Extract canonical text, metadata, visuals"]
    Extract --> Sanitize["Apply deterministic rules"]
    Sanitize --> Verify["Independent text and visual verification"]
    Verify --> Review["Write review report and await human decision"]
    Review --> Approve{"Approved?"}
    Approve -- "No" --> Retain["Retain local review state"]
    Approve -- "Yes" --> Catalog["Update portable catalog and relationships"]
    Catalog --> Search["Rebuild SQLite projection"]
```

The durable `ProcessingStepKind` list also records planned or implemented checkpoints such as rendering, OCR, classification, reference detection, output generation, review queuing, and catalog update.

### 12.1 Discovery

- Folder discovery does not follow reparse-point directories.
- Temporary files are excluded.
- Stable document progress IDs are derived from normalized submission-relative paths.
- ZIP leaf paths retain an `archive.zip!/relative/path` trace.

### 12.2 Original preservation

- Copy to a temporary destination.
- Refuse unsafe collisions.
- Atomically move the completed copy into `originals`.
- Mark the imported original read-only.
- Never rewrite or move the original during processing, cancellation, review, or export.

### 12.3 Actual-format detection

Extensions are hints, not trust signals. Content signatures route:

- plain text and CSV;
- Office Open XML packages;
- PDF;
- common raster images; and
- ZIP containers.

Renaming a binary file does not make it a supported text file.

### 12.4 Extraction

Canonical extraction includes review-relevant content:

- DOCX body, tables, headers, footers, notes, comments, properties, and supported raster media.
- XLSX sheet data, cached values, shared/inline strings, properties, and supported raster media.
- PPTX slide text, speaker notes, properties, and supported raster media.
- Searchable PDF text plus locally rendered pages.
- Scanned PDF and raster-image OCR when local Windows OCR is available.

The canonical derivative is normalized Markdown plus sanitized PNG visuals. It is not a rewritten native source file.

### 12.5 Deterministic text sanitization

- Matches are selected against the original canonical input.
- Replacement text is not recursively processed.
- Longer overlapping matches take priority.
- Rule precedence resolves remaining deterministic conflicts.
- Delete removes selected text.
- Mask replaces selected text with the configured literal replacement.

### 12.6 Visual sanitization

- PDF pages and supported raster images are rendered or decoded locally.
- OCR identifies matching text regions.
- Matched regions are permanently rewritten with Skia.
- Outputs are encoded as fresh PNGs.
- OCR runs again on rewritten pixels.
- Image workloads are capped at 100 million pixels per image/page.
- PDF rendering is bounded to twice the page dimensions.
- Unsupported embedded visual media blocks approval when visual targeting applies.
- A document with no visual content passes the visual target vacuously when there is nothing visual to sanitize and no unsupported visual content was detected.

### 12.7 Guarded ZIP processing

Default limits:

- 10,000 entries;
- 5 GiB total expanded size;
- 1 GiB per entry;
- nesting depth 3;
- compression ratio 200.

Validation also rejects:

- rooted or traversing paths;
- unsafe Windows names and device names;
- alternate data-stream syntax and invalid characters;
- path collisions;
- links and reparse points;
- excessive path length;
- signature mismatches;
- streamed bytes exceeding declared or configured limits; and
- partial publication.

Extraction occurs in private staging and becomes visible only after the complete archive passes validation.

## 13. Queue, recovery, cancellation, and retry

`BoundedSubmissionQueue` uses a bounded channel:

- capacity: 32 work items;
- concurrency: half the logical processor count, clamped from 1 through 4;
- multiple producers and consumers;
- backpressure mode: wait.

Opening a project re-enqueues durable pending or running jobs that contain a complete saved submission definition.

Cancellation:

- signals the active work item;
- saves a canceled status when necessary;
- moves incomplete current-document artifacts to `working/quarantine/<job-id>`;
- leaves immutable originals untouched.

Retry is allowed only for failed or canceled jobs. It creates a new job from the saved submission instead of mutating the earlier record.

The main dashboard refreshes every two seconds. It reconciles job rows by ID and changes only rows whose display state changed. It must not clear and rebuild the complete collection because that causes visible blinking and lost selection.

## 14. Review and approval

```mermaid
stateDiagram-v2
    [*] --> PendingReview
    PendingReview --> Blocked: verification failed or target unsupported
    PendingReview --> Reviewable: verification passed
    Reviewable --> Reviewable: restore occurrence or add visual redaction
    Reviewable --> Approved: regenerate, compare, verify, approve
    Reviewable --> Rejected: reviewer rejects
    Blocked --> Reviewable: corrective review action passes verification
    Approved --> Cataloged
    Rejected --> [*]
    Cataloged --> [*]
```

The review interface provides:

- pending-document list;
- original and sanitized text;
- original and sanitized visual pages;
- detected occurrence list;
- restore selected occurrence;
- restore all matching occurrences;
- manual visual-region redaction;
- approve;
- reject; and
- approve all fully verified documents.

Review reports store rule IDs and positions, not prohibited source phrases.

Approval performs defense-in-depth checks:

1. Every selected target must be supported and verified.
2. Sanitized output is regenerated from extracted text, saved rules, and recorded decisions.
3. Regenerated bytes must equal the reviewed sanitized document.
4. The independent verifier reruns.
5. Any unallowed prohibited-term finding blocks approval.
6. Approved data is added to the portable catalog.
7. Relationships and Markdown indexes are regenerated.
8. SQLite search is rebuilt from portable sources.

An occurrence restored by the reviewer creates a narrow allowance identified by rule and exact generated location. It does not disable the rule globally.

## 15. Catalog, relationships, and search

Approval appends or updates `index/catalog.jsonl`. Catalog records include identifiers, title, revision, approval and verification state, derivative paths, source hash, optional source-relative path, optional discipline, supersession state, and sanitized visual paths.

Relationships are generated from shared extracted tags and written to `index/relationships.jsonl`.

`CatalogDatabase` rebuilds `index/catalog.sqlite` from:

- approved portable catalog records; and
- sanitized Markdown content.

The FTS5 projection supports searches across document IDs, titles, content, and extracted equipment-style tags. The UI returns a snippet, document ID, revision, and relative path.

Deleting `catalog.sqlite` must never destroy the catalog. Search recreates it from the portable sources.

## 16. AI workspace export

### 16.1 Export options

- destination parent folder;
- optional purpose;
- optional project summary;
- discipline selection;
- include sanitized visuals.

The dialog reads actual discipline labels from approved and verified catalog records, trims them, removes case-insensitive duplicates, sorts them, and shows preselected checkboxes. If all displayed disciplines remain selected, no discipline filter is applied, preserving approved documents with no discipline. If the project has no assigned disciplines, all approved documents are included.

### 16.2 Eligibility

A record is eligible only when:

- `approvalStatus` is `approved`;
- `sanitizationStatus` is `verified`;
- it passes the selected discipline filter; and
- its sanitized derivative files exist.

### 16.3 Export contract

```text
<sanitized-project-name> - AI Workspace/
├─ START_HERE.md
├─ SYSTEM_OVERVIEW.md
├─ PROJECT_INDEX.md
├─ AGENTS.md
├─ documents/
│  └─ <document-id>.md
├─ drawings/
│  └─ <document-id>/
│     └─ <sanitized-page>.png
└─ index/
   ├─ catalog.jsonl
   └─ relationships.jsonl
```

The service:

1. sanitizes the exported project name;
2. creates a sibling hidden staging directory;
3. filters approved records;
4. copies normalized Markdown and optional sanitized visuals;
5. sanitizes exported source-path metadata;
6. rewrites catalog paths for the exported tree;
7. writes navigation and AI-agent instructions;
8. scans every exported path and supported text file for prohibited terms;
9. deletes staging on any failure; and
10. atomically renames staging to the final workspace.

If the final destination already exists, export fails instead of merging or overwriting.

## 17. UI design

### 17.1 Main window

- Project creation and opening.
- Recent-project shortcuts.
- Project name and location.
- Overview counters.
- Add files or folders.
- Review pending documents.
- Prepare AI Workspace.
- Rename or archive project.
- Search and rebuild search index.
- Current-work status and cancellation.
- Stable submission history with retry and document detail.
- Local-processing privacy notice.

The old static document-category tree was removed because it did not filter or navigate.

The top `Overview`, `Documents`, `Review`, and `Export` navigation labels are currently visual shell elements; they must not be described as functional navigation unless selection behavior is implemented.

### 17.2 Window sizing

- Desired startup client size is approximately 1400 by 900 logical pixels adjusted for DPI.
- The window is centered in the primary work area when it fits.
- It maximizes when the desired size does not fit.
- Dialogs use bounded dimensions and scrolling so primary actions remain reachable.

### 17.3 View-model rules

- UI collections use `ObservableCollection`.
- Long work is asynchronous.
- View models call application services rather than directly implementing the document pipeline.
- Timer refreshes must preserve stable collection items and user selection.
- Plain-language error messages must state that originals remain safe.

## 18. Error handling and atomicity

Expected recoverable failures include:

- missing or locked source;
- invalid or unsafe archive;
- unsupported format;
- unavailable OCR;
- verification failure;
- externally modified generated output;
- missing approved derivative during export;
- destination collision;
- unauthorized filesystem access.

Required behavior:

- persist a safe job state;
- show a plain-language message;
- keep the original;
- quarantine incomplete generated artifacts when applicable;
- remove partial export staging;
- never silently mark failed work approved;
- never retry indefinitely.

Atomic text persistence uses same-directory temporary files and replacement. Archive and export publication use staging directories and final rename.

## 19. Security and privacy model

### 19.1 Trust zones

1. `originals`: immutable untrusted source copies.
2. `working`: resumable, unapproved intermediate artifacts.
3. `review`: material awaiting human judgment.
4. `sanitized`: generated derivatives that remain ineligible until approval.
5. `index`: portable approved records plus rebuildable search projection.
6. exported workspace: approved-only, fully scanned, atomically published.

### 19.2 Sensitive-data logging policy

Routine logs may contain:

- event names;
- safe operational identifiers;
- status transitions; and
- non-sensitive failure categories.

Routine logs must not contain:

- document text;
- source sanitization phrases;
- replacement-sensitive context;
- document images;
- user-selected absolute source paths;
- passwords or secrets.

Application logs currently roll daily under:

```text
%LOCALAPPDATA%\DocumentProcessor\Logs\application-<date>.log
```

### 19.3 Threats addressed

- Path traversal.
- Archive bombs and unsafe archive entries.
- Extension spoofing.
- Partial-copy trust.
- Duplicate and collision ambiguity.
- Unsupported visual content.
- Incomplete OCR verification.
- Out-of-band derivative modification.
- Canceled partial artifacts.
- Accidental export of unapproved work.
- Sensitive paths or terms in exported metadata.

### 19.4 Residual risk

- Complex parsers execute in-process.
- Windows OCR quality and language availability vary.
- Human reviewers can make mistakes.
- Normalized extraction cannot reproduce all native-document semantics.
- The portable executable is unsigned and may trigger SmartScreen.

## 20. Packaging and distribution

### 20.1 Portable x64 release

Build:

```powershell
.\scripts\Build-PortableRelease.ps1 -Version 1.0.5
```

The script:

- publishes the WinUI application self-contained for `win-x64`;
- stages packaging documentation and fictional samples;
- smoke-tests startup with machine-wide .NET discovery disabled;
- creates `Sanitizer-1.0.5-win-x64.zip`; and
- creates a SHA-256 checksum file.

No separate .NET or Windows App SDK installation is required for the portable release.

### 20.2 MSIX

The App project uses single-project MSIX settings and version `1.0.5.0`. The checked-in identity is a development identity. Production Store distribution still requires:

- a reserved Partner Center identity;
- production signing;
- Store association;
- certification;
- listing content;
- clean-device install/update/repair/uninstall testing; and
- physical ARM64 validation.

### 20.3 GitHub

- Repository: `https://github.com/mvkozyrev-star/Sanitizer`
- Public release tag: `v1.0.0`, preserved because its URLs were submitted to DevPost.
- The legacy-named `Sanitizer-1.0.0-win-x64.zip` intentionally contains the current app version 1.0.5.
- Newer superseded release tags are removed so the repository has one canonical public download.

## 21. Validation strategy

The current suite contains 56 tests across:

- Core policy and project invariants;
- discovery and filesystem security;
- archive extraction limits;
- text sanitization;
- document adapters;
- durable queue and workflow behavior;
- storage and search rebuild;
- approval boundaries;
- visual-target behavior for documents without visuals;
- approved-only workspace export;
- discipline discovery; and
- architecture boundaries.

Required commands:

```powershell
.\.dotnet\dotnet.exe restore DocumentProcessor.sln
.\.dotnet\dotnet.exe build DocumentProcessor.sln --configuration Release --disable-build-servers
.\.dotnet\dotnet.exe test DocumentProcessor.sln --configuration Release --no-build --disable-build-servers
```

Release acceptance:

- build succeeds with zero warnings and zero errors;
- all tests pass;
- package smoke test passes;
- UI is inspected at normal and constrained window sizes;
- release ZIP digest matches the published GitHub asset;
- no stale version link or test-count claim remains in current-facing documentation.

## 22. Source map

| Concern | Primary source |
|---|---|
| Product invariants | `AGENTS.md` |
| Composition root | `src/DocumentProcessor.App/App.xaml.cs` |
| Main UI | `src/DocumentProcessor.App/MainWindow.xaml` |
| Main dashboard behavior | `src/DocumentProcessor.App/MainWindowViewModel.cs` |
| Submission wizard | `src/DocumentProcessor.App/SubmissionWizardDialog.xaml`, `SubmissionWizardViewModel.cs` |
| Review UI | `src/DocumentProcessor.App/ReviewQueueDialog.xaml`, `ReviewQueueViewModel.cs` |
| Domain rules | `src/DocumentProcessor.Core/Sanitization/SanitizationRule.cs` |
| Jobs and progress | `src/DocumentProcessor.Core/Jobs/JobRecord.cs` |
| Submission coordination | `src/DocumentProcessor.Application/Submissions/SubmissionService.cs` |
| Discovery and ZIP security | `src/DocumentProcessor.Processing/Discovery`, `Security` |
| Format adapters | `src/DocumentProcessor.Processing/Documents` |
| Text engine and verifier | `src/DocumentProcessor.Processing/Sanitization`, `Verification` |
| End-to-end processing | `src/DocumentProcessor.Infrastructure/Processing/LocalSubmissionProcessingService.cs` |
| Windows visuals | `src/DocumentProcessor.Infrastructure/Processing/WindowsVisualSanitizationService.cs` |
| Review and approval | `src/DocumentProcessor.Infrastructure/Review/LocalTextReviewService.cs` |
| Project filesystem | `src/DocumentProcessor.Storage/Projects/ProjectFileSystem.cs` |
| Durable jobs | `src/DocumentProcessor.Storage/Jobs/JsonJobStore.cs` |
| Search | `src/DocumentProcessor.Storage/Catalog/CatalogDatabase.cs` |
| AI workspace export | `src/DocumentProcessor.Export/AiWorkspaceExportService.cs` |
| Package script | `scripts/Build-PortableRelease.ps1` |
| Supported formats | `docs/supported-formats.md` |
| Security rationale | `docs/security-model.md` |

## 23. Change protocol for ChatGPT

For every requested change:

1. Identify the affected trust zone.
2. State whether the change touches originals, working artifacts, review, approval, catalog, search, or export.
3. Find the existing source and tests before editing.
4. Preserve backward compatibility for portable project records when feasible.
5. Add or update a regression test for changed behavior.
6. Run targeted tests, then the complete Release suite.
7. Rebuild the portable package for user-visible or release changes.
8. Verify the packaged app, not only the development build.
9. Update documentation and version references.
10. Publish only when explicitly requested.

Never respond to a difficult edge case by weakening verification, silently including unsupported material, overwriting the source, or allowing unapproved files into an export.

## 24. Future work

Potential work, not current behavior:

- Approved product rename and migration plan.
- Real navigation or removal of the inactive top navigation shell.
- Out-of-process parser sandbox.
- Signed Store release and certification.
- Physical ARM64 validation.
- Expanded accessibility testing.
- Large-project performance and memory profiling.
- Organization-managed policy packs.
- Reviewer audit summaries that remain free of sensitive source text.
- Carefully scoped engineering interchange formats with explicit verification boundaries.

Any future AI-assisted classification or metadata extraction must remain advisory, local or separately authorized, and outside the deterministic approval decision. Sanitization and export eligibility must remain governed by explicit rules, independent verification, and human approval.
