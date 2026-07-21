# Architecture

## Trust zones

1. **Originals** contain immutable copies of untrusted submitted files.
2. **Working** contains resumable intermediate artifacts that are never eligible for AI export.
3. **Review** contains reports and material awaiting a human decision.
4. **Sanitized** contains generated material that may become eligible only after independent verification and approval.
5. **Exports** are assembled from approved catalog records, staged beside the destination, scanned in full, and published atomically.

## Project boundaries

- `Core` owns domain records and invariants and has no UI, storage, or document-library dependency.
- `Application` owns use cases and ports for project and job persistence.
- `Processing` owns discovery, security limits, hashing, original-copy behavior, and replaceable document adapters.
- `Storage` implements filesystem, job, portable-index, and SQLite concerns.
- `Export` is reserved for verified workspace staging and publication.
- `Infrastructure` is reserved for Windows and third-party document adapters.
- `App` composes services and presents the WinUI interface.

Dependencies point inward. The Application and Export test assemblies explicitly guard against accidental WinUI coupling.

## Persistence

`project.json`, generated files, JSONL catalogs, and Markdown indexes are the portable source of truth. `catalog.sqlite` is a disposable search projection. All generated text and manifests use temporary files followed by same-directory replacement.

Project-scoped sanitization rules are stored in `sanitization-policy.json`. Submission-scoped and current-file rules are embedded in the durable job; current-file rules retain the selected absolute source path for deterministic matching after restart. These internal files are managed through the GUI and are not part of the normal manager workflow.

Jobs are individual JSON checkpoint files under `working/jobs`. Pending and running jobs are loaded after restart. Pipeline stages update durable step state, and cancellation quarantines incomplete current-document output.

Submission execution runs through a bounded channel with capacity 32. Worker concurrency is derived from available processors and clamped between one and four. Opening a project re-enqueues durable pending and running jobs that contain a complete saved submission policy. Cancellation is linked into the active processor; incomplete artifacts for the current document are moved under `working/quarantine/<job-id>` while immutable originals remain in place.

Each discovered document has a stable progress ID derived from its normalized submission-relative path. Its stage, percentage, plain-language status, document ID, and update time are stored inside the durable job. The UI reads these records into a project job dashboard; it does not depend on ephemeral in-memory events for recovery.

ZIP archives are immutable originals and container sources. Guarded extraction is staged under `working/archive/<job-id>` and atomically renamed into place only after validation. Nested leaf paths retain an `archive.zip!/relative/path` submission trace while extracted supported files enter the ordinary document pipeline.

Actual-format detection routes plain text, Office Open XML, PDF, raster image, and archive signatures through replaceable adapters. Office packages yield normalized Markdown, hidden review areas, properties, and supported embedded raster images. PdfPig extracts searchable PDF text while Windows PDF rendering supplies page pixels. Windows OCR and SkiaSharp produce and independently recheck permanently rewritten PNG pages; the native PDF/Office original is never presented as sanitized output.

Text review decisions are stored as rule ID and source-position exclusions without source phrases. Regeneration starts from extracted text and the durable policy. Explicitly restored occurrences receive output-position allowances for the independent verifier. Approval regenerates once more and requires byte-for-byte text equality, so out-of-band changes are blocked.

Approval updates portable `catalog.jsonl`, relationships, and the Markdown project index, then rebuilds the disposable SQLite FTS5 projection. Search can recreate a deleted database from those portable sources. Export reads only approved/verified catalog records and rewrites project-relative catalog paths for the published workspace.

## Packaging

The WinUI project uses single-project MSIX. The application targets x64 and ARM64, but only x64 is considered validated until every native document dependency and the final Store package have been tested on ARM64 hardware.
