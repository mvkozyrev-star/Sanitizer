# Demo script — target 2 minutes 40 seconds

The Devpost video must be public on YouTube, shorter than three minutes, include audio, and explain both Codex and GPT-5.6. Record at 1080p with display scaling that keeps labels readable.

## Recording setup

1. Build and launch Sanitizer before recording.
2. Put `samples/demo-input` and `samples/demo-policy.json` in an easy-to-open folder.
3. Use a clean demo project path and close unrelated applications and notifications.
4. Rehearse the full workflow. If OCR or packaging introduces delay, pre-create a second completed project for the review/export segment and disclose the cut.
5. Confirm the primary development session used GPT-5.6. Never show confidential prompts, source documents, keys, or private session content.

## Shot list and narration

### 0:00–0:18 — Problem

**Screen:** Sanitizer home, then New project.

**Narration:** “Engineering teams want to use Codex with project documentation, but the best context often contains customer names, codenames, and sensitive metadata. Sanitizer creates a deliberate local path from confidential source files to reviewed AI context.”

### 0:18–0:38 — Local project and intake

**Screen:** Create `Build Week Demo`; open New submission; add the `samples/demo-input` folder.

**Narration:** “Everything runs on this Windows device. Originals are copied into a portable project, never overwritten, and never uploaded. Sanitizer accepts files, folders, and bounded ZIP archives and identifies supported formats by their actual content.”

### 0:38–1:02 — Reusable policy

**Screen:** Import `samples/demo-policy.json`; show the two rules and review step; submit.

**Narration:** “This reusable policy masks the fictional customer Acme Thermal Systems and deletes the codename Project Nightfall. Rules can cover content, metadata, file and folder names, and supported visuals. Processing is deterministic; local OCR and rendering handle scanned or visual material.”

### 1:02–1:30 — Human review

**Screen:** Open Review pending documents. Show original and sanitized text, occurrences, verification state, then Approve all verified.

**Narration:** “Sanitization is not automatic permission to share. Every derivative enters a side-by-side review queue. Reviewers can restore a safe occurrence, add visual regions, reject a document, or approve only output that passed verification.”

### 1:30–1:48 — Search

**Screen:** Search for `CHWP-1`; show the approved result.

**Narration:** “Approved documents become searchable locally by content, document ID, revision, and equipment-style tags. The catalog is derived and can be rebuilt without touching the originals.”

### 1:48–2:18 — AI workspace export

**Screen:** Prepare AI Workspace. Open the exported folder and briefly show `START_HERE.md`, `AGENTS.md`, the index, sanitized content, and catalog.

**Narration:** “Export includes approved material only. Sanitizer generates a structured workspace with instructions for Codex, document relationships, sanitized Markdown and visuals, and a portable catalog. It scans the entire output tree—including paths—for prohibited terms, then publishes atomically so a partial workspace never escapes.”

### 2:18–2:40 — Build story and close

**Screen:** Repository README, test result, then return to app dashboard.

**Narration:** “I built Sanitizer with GPT-5.6 and Codex as my primary engineering collaborator. Codex helped shape the architecture, implement and test the privacy boundaries, diagnose Windows packaging, and prepare this release candidate. Sanitizer gives teams useful AI context without making raw confidential files the price of admission.”

## YouTube metadata

**Title:** Sanitizer — OpenAI Build Week 2026 Demo

**Description:**

> Sanitizer is a local Windows document processor that converts confidential engineering files into reviewed, searchable, Codex-ready workspaces. Built with GPT-5.6 and Codex for OpenAI Build Week 2026. `https://github.com/mvkozyrev-star/Sanitizer`

Use a thumbnail showing the review screen with the caption: **Confidential docs → reviewed AI context**.
