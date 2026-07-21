# Security model

## Local-only baseline

The application has no application feature that uploads document content. It has no analytics or remote crash-reporting dependency. Dependency restore and Microsoft Store delivery are development/distribution activities, not document-processing behavior.

Routine logs contain event names and operational identifiers only. Extracted text, source sanitization phrases, paths selected by users, passwords, and document images must never be included in routine log calls.

## Implemented controls

- Project-relative paths are normalized and rejected if they leave the project root.
- Original imports use a temporary copy, atomic move, collision refusal, and a read-only attribute.
- Generated JSON and Markdown use same-directory temporary files and atomic replacement.
- Directory discovery does not follow reparse-point directories.
- Archive extraction is enabled only through private staging and atomic publication after path, link, collision, count, size, ratio, nesting, signature, and actual streamed-byte checks pass.
- Build warnings are errors, including NuGet vulnerability warnings.
- `SQLitePCLRaw.lib.e_sqlite3` is explicitly pinned to 3.53.3 because the transitive 2.1.11 native package was rejected by restore for a high-severity advisory.
- Text sanitization selects matches from the original input in one pass, prioritizes the longest overlap, and never recursively processes replacement text.
- Independent text verification reruns prohibited-term patterns over generated content before review and again immediately before approval.
- Content signatures, not extensions, route Office, PDF, image, and ZIP inputs to replaceable local adapters.
- Office extraction includes hidden review-relevant areas and document properties; unsupported embedded visual media blocks visual-target approval.
- PDF pages and common raster images are rendered or decoded locally, OCR-scanned, permanently pixel-rewritten with Skia, encoded as fresh PNGs, and OCR-scanned again.
- Image workloads are capped at 100 million pixels per page/image and PDF rendering is bounded to twice page dimensions.
- Approval is blocked when independent text, metadata, path, or post-redaction OCR verification fails.
- Review reports store rule IDs and counts, not prohibited source phrases.
- Processing is bounded to a small fixed worker range instead of starting every submitted file concurrently.
- Cancellation moves incomplete generated artifacts into a job-specific quarantine and never moves originals.
- A restored occurrence is allowed only by its rule ID and exact generated location; all other prohibited-term findings remain blocking.
- Approval regenerates the sanitized document from extracted text, saved rules, and recorded review decisions and blocks externally changed output.
- ZIP extraction uses a private staging directory and publishes the extraction tree only after every entry passes validation.
- ZIP limits cover entry count, per-entry and total expanded size, compression ratio, nesting depth, actual streamed bytes, signatures, links/reparse points, collisions, and Windows-specific unsafe names including alternate data streams and device names.
- AI workspaces are created in sibling staging directories, contain only catalog-approved sanitized artifacts, receive a final prohibited-term content/path scan, and are renamed into place atomically.
- SQLite is a disposable projection rebuilt from approved portable catalog and Markdown files.
- Unsupported native CAD and proprietary project files remain immutable originals and are never eligible for AI export.

## Release limitations and future hardening

- Complex parsers run in-process with cancellation and workload limits; a separately sandboxed parser process is future defense in depth.
- Windows OCR depends on an installed compatible user language and can be imperfect. Human review remains mandatory and unverifiable output stays blocked.
- Sanitized PDF files are not generated; PDF output is approved Markdown plus sanitized rendered PNG pages.
- Office macros, animations, video, vector artwork, and native application behavior are not exported.
