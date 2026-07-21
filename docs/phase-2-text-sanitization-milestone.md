# Phase 2 text sanitization milestone

Date: 2026-07-21

## Completed slice

- Four-step manager-facing submission workflow with drag/drop, file/folder pickers, source summary, metadata, sanitization policy, and final confirmation.
- Delete and Mask rules with literal replacements, case, Unicode-aware whole-word behavior, common plural/possessive variations, current-file/submission/project scope, targets, enabled state, deterministic precedence, and validation.
- Current-file rules bind to one selected file; project rules persist in the portable project and are included in later submissions.
- Duplicate, overlap, blank, missing replacement, missing target, unchanged replacement, and dangerously broad rule diagnostics.
- Complete submission definition persisted inside the durable job for restart and approval-time verification.
- Local TXT, Markdown, and CSV extraction into working files while immutable originals remain untouched.
- Content-hash duplicate suppression.
- One-pass deterministic sanitization that prevents recursive replacement processing.
- Separately implemented verification after generation and again immediately before approval.
- Review reports that contain rule IDs and counts without storing source sanitization values.
- Side-by-side original/sanitized text review with explicit approval and rejection.
- Portable catalog update only after successful verification and human approval.
- Unsupported formats remain blocked and selected non-text targets prevent approval.

## Acceptance criteria advanced

- Criterion 2: the complete submission definition and job checkpoints survive restart; automatic continuation of a job interrupted in the middle of a file still needs completion.
- Criteria 3 and 4: Mask and Delete operate end to end for TXT, Markdown, and CSV document content.
- Criterion 5: case, whole-word, scope, and document-content target settings are deterministic; non-content processors remain blocked.
- Criterion 6: text approval is blocked on a prohibited-term finding or unsupported selected target; metadata, path, OCR, and hidden-layer scanners remain future work.
- Criterion 7: side-by-side text inspection and document approval/rejection are implemented; drawing review and manual restoration/redaction tools remain future work.
- Criterion 12: catalog rebuild foundation remains intact; repopulation from approved portable records still needs implementation.
- Criterion 13: unsupported documents are reported and never enter the approval path.

No complete MVP claim is made.

## Automated coverage

Coverage includes exact phrases, case sensitivity, Unicode whole words, punctuation, overlaps, Delete, Mask, missing replacements, replacement text resembling another rule, non-recursive behavior, common variations, duplicate content, immutable originals, durable policy persistence, verification failure, approval blocking, successful approval, and portable catalog safety.

## Remaining risks

- “Match variations” currently covers deterministic plural and possessive suffixes only; it is not linguistic stemming.
- TXT-family decoding supports UTF-8 and BOM-marked UTF-16, not the full common-encoding requirement.
- Processing runs after the wizard closes but is not yet scheduled through a bounded background worker.
- Mid-file cancellation does not yet quarantine every possible intermediate artifact.
- The text reviewer does not yet support restoring removed content, marking safe text, or applying decisions across occurrences.
- Filename, folder, metadata, PDF hidden text, OCR, image, and drawing sanitization are not implemented.
- AI workspace export remains blocked.

## Next smallest safe slice

Move processing behind a bounded hosted job worker with restart continuation and cancellation cleanup, then add review decisions at occurrence level before expanding beyond text formats.
