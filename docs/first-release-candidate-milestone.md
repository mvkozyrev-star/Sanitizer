# First release candidate milestone

Date: 2026-07-21

## Functional product completed

- Native WinUI 3 manager experience with portable projects, recent-project shortcuts, rename/archive controls, privacy disclosure, search, job detail, retry, cancellation, review, and export.
- Four-step file/folder/ZIP intake with drag-and-drop, metadata, rule targets/scopes, bulk phrase entry, rule editing/duplication, and JSON/CSV policy import/export.
- Durable bounded jobs with restart recovery, immutable originals, deduplication, per-document progress, cancellation quarantine, persisted safe failure reasons, and separate retry attempts.
- Content-signature detection for text, Office Open XML, PDF, raster images, and ZIP containers.
- DOCX, XLSX, and PPTX normalized extraction including review-relevant hidden areas, properties, and supported embedded raster images.
- Searchable and scanned PDF handling with page-marked Markdown, Windows page rendering, and local OCR.
- PNG, JPEG, TIFF, BMP, and WebP local OCR and permanent pixel rewriting through fresh PNG encoding.
- Post-redaction OCR verification, side-by-side rendered review, occurrence restore/mark-safe, manual visual regions, individual approval/rejection, and verified-only batch approval.
- Approved portable catalog, tag-derived relationships, Markdown project index, rebuildable SQLite FTS5 search, and explicit rebuild operation.
- Approved-only AI workspace creation with purpose/summary, discipline and visual filters, Codex instructions, valid relative paths, final full-tree content/path scan, cleanup, and atomic publication.
- New Store artwork, x64 and ARM64 package generation, local launch smoke test, third-party notices, privacy policy, and exact supported-format disclosure.

## Automated and local validation

- 56 automated unit/integration tests pass.
- Clean solution build has zero warnings and zero errors.
- Unsigned 1.0.5.0 x64 and ARM64 MSIX packages build successfully.
- Each package contains the appropriate native Skia runtime asset and generated Store artwork.
- The unpackaged x64 application remains running through a local startup smoke test.
- Current NuGet audit reports no known vulnerable direct or transitive packages.

## Publication tasks requiring publisher or external environment

- Associate the reserved Partner Center identity and production signing configuration.
- Add the verified publisher support contact and complete Store listing fields, screenshots, description, and age rating.
- Run the Windows App Certification Kit; it is not installed on this workstation.
- Perform signed install/update/repair/uninstall/reinstall testing on clean Windows 11 x64 and physical ARM64 devices.
- Complete hands-on keyboard, Narrator, contrast, text-scaling, high-DPI, large-project performance, and controlled-folder-access test passes.
- Obtain publisher legal approval of the privacy policy and third-party notices.

## Deliberate product boundaries

- No source document or native CAD/project file is uploaded or exported.
- Native DWG/DXF and proprietary engineering formats remain unsupported for sanitization.
- No sanitized native PDF or Office file is claimed; approved output is normalized Markdown plus verified sanitized PNG visuals.
- Windows OCR availability and accuracy depend on installed user languages. Unverifiable visual output remains blocked for human action.
- Complex parsers remain in-process with cancellation and workload limits; parser-process sandboxing is future defense in depth.
