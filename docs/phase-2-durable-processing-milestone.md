# Phase 2 durable processing and review milestone

Date: 2026-07-21

## Completed slice

- Bounded hosted submission channel with capacity 32 and one-to-four CPU-aware consumers.
- UI-safe asynchronous queueing with a visible cancel action.
- Durable restart recovery when an existing project is opened.
- Deduplication of an already-active job ID during enqueue.
- Graceful host shutdown that cancels active work.
- Canceled job state persisted even when cancellation occurs before processing starts.
- Incomplete current-document artifacts moved into `working/quarantine/<job-id>`.
- Job-specific extracted, sanitized, and review filenames prevent one processing attempt from overwriting another attempt’s artifacts.
- Occurrence-level review list for every Delete or Mask operation.
- Restore-and-mark-safe for one occurrence or all matching occurrences.
- Safe decisions persisted as rule IDs and locations without source phrase values.
- Sanitized text regenerated from extracted content after every occurrence decision.
- Independent verification permits only the exact restored occurrences and continues blocking every other finding.
- Approval regenerates content again and rejects any out-of-band modification.

## Automated coverage

The suite now covers bounded-worker cancellation, persisted canceled state, restart selection of pending/running jobs, rejection of completed jobs from restart, incomplete-artifact quarantine, explicit safe-occurrence verification, single occurrence restoration, successful approval after an explicit safe decision, and review-report content privacy.

## Remaining risks

- The current progress display reports submission-level state rather than live per-file percentages.
- Completed documents earlier in a submission remain in the review queue when a later document is canceled; only the incomplete current document is quarantined.
- The hosted queue is in-memory between durable checkpoints, so project opening remains the trigger for re-enqueue after restart.
- Review restoration is text-only and does not yet provide freeform text editing or drawing redaction regions.
- Parser process isolation and per-adapter timeouts are still required before enabling complex Office, PDF, image, or archive adapters.

## Next smallest safe slice

Add durable per-document progress records and a project job dashboard, then implement bounded ZIP extraction with traversal, expanded-size, ratio, entry-count, and nesting limits before enabling ZIP submissions.

