# Devpost submission copy

Replace every angle-bracket placeholder before submission.

## Basics

**Project name:** Sanitizer  
**Tagline:** Turn confidential engineering documents into reviewed, local, Codex-ready workspaces.  
**Track:** Work & Productivity  
**Repository:** `https://github.com/mvkozyrev-star/Sanitizer`  
**Demo video:** `<PUBLIC YOUTUBE URL>`  
**Codex session ID:** `<PASTE THE QUALIFYING /feedback SESSION ID>`

## Short description

Sanitizer is a native Windows application that converts sensitive engineering project documents into reviewed, searchable AI workspaces without uploading the originals. It combines deterministic sanitization, local OCR, permanent visual redaction, human approval, and a final prohibited-term scan so teams can prepare useful context for Codex without casually exposing customer names, project codenames, metadata, or unreviewed files.

## Inspiration

Engineering teams want the leverage of AI, but their most useful context often lives in confidential specifications, schedules, control narratives, drawings, and handover documents. Manually copying fragments into an AI chat is slow and difficult to audit. Generic redaction tools usually stop at text replacement and do not create a structured, reviewable workspace. Sanitizer bridges that gap: it makes privacy preparation an explicit local workflow, then exports only what a human has approved.

## What it does

Users create a portable local project and add files, folders, or bounded ZIP archives. They define reusable Delete and Mask rules for document content, metadata, file names, folder names, and supported visuals. Sanitizer detects formats by content signature, normalizes supported text and Office documents, renders PDFs, applies local OCR to images, and permanently rewrites sanitized pixels.

Every derived document enters a side-by-side review queue. A reviewer can inspect occurrences, restore safe matches, add visual regions, approve verified output, or reject it. Approved content becomes searchable through a local SQLite FTS5 catalog. The final export produces an AI-ready directory with a project index, sanitized Markdown and visuals, relationships, a portable catalog, `START_HERE.md`, and `AGENTS.md`. Before publication, Sanitizer scans the complete output tree—including paths—for prohibited terms and publishes atomically.

## How we built it

Sanitizer is a WinUI 3 application on .NET 10 with a layered C# architecture. Open XML SDK handles supported Office content, PdfPig extracts searchable PDF text, PDFium renders pages, SkiaSharp performs raster rewriting, Windows Media OCR runs locally, and SQLite FTS5 provides rebuildable search. Durable JSON job records, bounded queues, cancellation quarantine, content-signature routing, and atomic file operations keep processing predictable.

Codex was the primary engineering collaborator. It helped convert the product brief into bounded components, implement the end-to-end workflows, add architecture and security tests, diagnose packaging issues, create Store assets, and validate builds and release packages. The key human decisions were the non-negotiable privacy invariants: immutable originals, no cloud processing, verified human approval, approved-only export, and explicit blocking of unsupported native formats.

**Before submitting:** confirm the primary qualifying session used GPT-5.6, insert its `/feedback` session ID above, and name GPT-5.6 in the demo narration. Do not claim the application calls GPT-5.6 at runtime; it is a local preparation tool built with GPT-5.6 and Codex.

## Challenges we ran into

- Preserving useful engineering structure while removing sensitive terms across heterogeneous formats.
- Treating images and scanned pages as first-class confidential content rather than ignoring them.
- Preventing partial, cancelled, unsupported, or unverified work from crossing the export boundary.
- Making the system auditable without turning the user experience into a forensic tool.
- Packaging native OCR, PDF rendering, and raster dependencies for both x64 and ARM64 Windows.

## Accomplishments we are proud of

- A working native desktop workflow from intake through verified AI workspace export.
- Immutable originals and an approved-only export boundary covered by automated tests.
- Local OCR, visual redaction, and post-redaction verification with no document upload.
- Deterministic, reusable sanitization policies and side-by-side human review.
- A portable, searchable output that Codex can understand immediately through generated instructions and relationships.
- 55 automated tests, a clean Release build, and generated x64 and ARM64 MSIX packages in the development workspace.

## What we learned

Safe AI context preparation is a product workflow, not a single regex. Privacy depends on format detection, metadata handling, rendering, OCR quality, cancellation behavior, human judgment, path scanning, and export atomicity. Codex was most effective when the architecture encoded those constraints and tests made them continuously verifiable.

## What's next

- Signed Microsoft Store publication and clean-device certification.
- Out-of-process parser isolation for additional defense in depth.
- Expanded accessibility and large-project performance testing.
- More organization-controlled policy packs and reviewer audit summaries.
- Carefully scoped support for additional engineering interchange formats without pretending native CAD sanitization is solved.

## Built with

Use only these verified technologies as submission tags:

- Codex
- GPT-5.6 — only after confirming the qualifying session
- C#
- .NET 10
- WinUI 3
- Windows App SDK
- SQLite / FTS5
- Open XML SDK
- PdfPig
- PDFium
- SkiaSharp
- Windows Media OCR
- MSIX

## One-line impact statement

Sanitizer gives engineering teams a deliberate, local bridge from confidential project files to useful AI context, with evidence that every exported artifact was sanitized, verified, and approved.
