# Judging evidence map

## Technical implementation

- Working native WinUI 3 workflow: `src/DocumentProcessor.App`.
- Layered architecture and dependency boundaries: `docs/architecture.md`, `AGENTS.md`.
- Deterministic text rules: `src/DocumentProcessor.Processing/Sanitization`.
- Format routing and secure discovery: `src/DocumentProcessor.Processing/Documents` and `Security`.
- Local OCR, PDF rendering, and visual sanitization: `src/DocumentProcessor.Infrastructure/Processing`.
- Durable jobs and cancellation quarantine: `src/DocumentProcessor.Infrastructure/Processing`.
- Approved-only atomic export and final tree scan: `src/DocumentProcessor.Export/AiWorkspaceExportService.cs`.
- Automated evidence: 53 tests across Core, Processing, Storage, Export, and App test projects.

## Design and user experience

- Four-step intake wizard with file/folder/ZIP input and reusable policy import/export.
- Plain-language project dashboard, progress, failures, retry, cancellation, and recent projects.
- Side-by-side review with per-occurrence decisions and verified-only batch approval.
- Search over approved material and a guided AI workspace export.
- Honest supported-format and security disclosures in `docs/supported-formats.md` and `docs/security-model.md`.

## Potential impact

- Removes a major adoption barrier for engineering teams whose best AI context is confidential.
- Provides a reusable workflow instead of ad hoc copying and manual redaction.
- Keeps original files local while producing structured context that Codex can navigate quickly.
- Creates explicit human accountability before any derivative crosses the export boundary.

## Quality and idea

- Connects document sanitization, visual verification, human review, search, and AI-context packaging in one product.
- Chooses narrow, testable guarantees over broad native-format claims.
- Separates immutable evidence from rebuildable indexes and derived artifacts.
- Uses Codex not merely to generate code, but to iteratively implement, test, package, and document a security-sensitive product.
