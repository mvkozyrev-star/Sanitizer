# Phase 1 milestone report

Date: 2026-07-21

## Completed foundation

- Layered .NET 10 solution with native WinUI 3 and single-project MSIX configuration.
- Manager-facing two-pane shell with project navigation, overview status cards, local-processing notice, and plain-language actions.
- Create and open portable projects using the required folder contract.
- Domain model for all durable processing stages and restart discovery for pending/running jobs.
- Safe filesystem primitives: contained relative paths, atomic generated files, and immutable-original copies.
- Initial file/folder discovery, SHA-256 hashing, text extraction spike, and reparse-point avoidance.
- SQLite FTS5 rebuild foundation.
- Archive security defaults and traversal rejection before ZIP extraction is enabled.
- Initial automated tests for invariants, discovery, persistence, restart recovery, FTS rebuild, and architectural boundaries.

## Acceptance criteria advanced

- Criterion 2: persistence and restart primitives are implemented; full interrupted pipeline recovery still needs end-to-end coverage.
- Criterion 12: SQLite deletion/rebuild is implemented and tested at the schema level; catalog repopulation from manifests is still required.
- Criterion 13: unsupported-format status exists in the domain and disclosure; UI enforcement is still required.
- Criterion 14: packaging is configured; clean-machine install/update/uninstall validation remains.

No MVP acceptance criterion is claimed complete yet.

## Remaining risks

- Submission is currently a shell placeholder, not the required four-step guided form.
- PDF extraction is not implemented; TXT/Markdown/CSV are extraction spikes only.
- Sanitization, independent verification, review, approval, and export do not exist yet, so every AI export must remain blocked.
- Archive extraction remains intentionally disabled until every declared security limit is enforced.
- Store identity, final artwork, privacy/support details, ARM64 native dependency validation, and certification remain open.

## Next smallest safe slice

Implement the four-step submission form through durable job creation: file/folder selection, pre-import summary, submission metadata, manual Delete/Mask rule editing with validation, and final confirmation. Do not start document sanitization until the policy model and deterministic matching tests are in place.

