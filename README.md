# Sanitizer

A local desktop app that turns messy documents into **clean, searchable Markdown
that is safe to hand to an AI model** — without ever exposing the sensitive data
inside them.

It does four things, all on your machine:

1. **Convert** — PDFs, Word, PowerPoint, Excel, images, HTML and text are turned
   into Markdown, with embedded images extracted.
2. **Redact** — personal / sensitive information (names, emails, phone numbers,
   SSNs, credit cards, API keys, private keys, locations, and more) is detected
   and removed *before anything is stored or indexed*. Images are OCR-scanned and
   redacted too.
3. **Index** — the sanitized text is chunked and stored in a SQLite full-text
   search database (FTS5).
4. **Serve to AI** — a bundled **MCP server** exposes that sanitized index to
   Claude Code or Codex, so they can search and read your documents but can only
   ever see redacted content.

Everything runs locally. Originals, extracted-but-unredacted images, and the
reversible-token vault never leave your computer and are never indexed.

---

## Install (Windows)

1. Make sure **Python 3.10+** is installed and on your PATH
   (<https://www.python.org/downloads/> — tick *Add Python to PATH*).
2. Double-click **`install.bat`**. It creates a virtual environment, installs
   dependencies, and downloads the language model.
3. *(Optional but recommended)* Install **Tesseract OCR**
   (<https://github.com/UB-Mannheim/tesseract/wiki>) and add `tesseract.exe` to
   your PATH. This enables redaction of text inside images and scanned PDFs.

## Run

Double-click **`run.bat`**. Your browser opens at <http://127.0.0.1:8765>.

- **Ingest** — drop files in, choose a redaction mode, and they're processed.
- **Library** — browse sanitized documents and their redaction reports.
- **Search** — full-text search over the exact index the AI sees.
- **Un-redact** — paste an AI answer containing tokens like `[PERSON_1]` and get
  the real values back (reversible mode only).
- **Connect AI** — copy the ready-made config to wire up Claude Code / Codex.

---

## Two redaction modes

Chosen per ingest run.

**Reversible (default)** — each sensitive value becomes a stable token, e.g.
`John Smith → [PERSON_1]`. The same value always maps to the same token across
all documents, so the AI can still reason about relationships. The mapping back
to real values is kept in a **local, encrypted vault** (`data/vault.db`,
encrypted with the key in `data/vault.key`). After the AI answers, paste its
response into the **Un-redact** tab to restore the real values. *Keep
`vault.key` safe — if you lose it, previously sanitized documents can't be
un-redacted.*

**Destructive** — each sensitive value is permanently replaced with
`[REDACTED:ENTITY_TYPE]`. Nothing is stored that could recover the original.
Use this when you never need the real values back.

---

## Connect Claude Code

From the `C:\Sanitizer` folder, inside the virtual environment:

```
claude mcp add sanitizer -- python -m mcp_server.server
```

## Connect Codex / other MCP clients

Add to your MCP config JSON:

```json
{
  "mcpServers": {
    "sanitizer": {
      "command": "python",
      "args": ["-m", "mcp_server.server"],
      "cwd": "C:\\Sanitizer"
    }
  }
}
```

The server exposes three tools: `search_documents(query, limit)`,
`get_document(doc_uid)`, and `list_documents()`. All of them read only the
sanitized index.

---

## Configuration

Copy `config.example.yaml` to `config.yaml` (the installer does this for you) and
edit. You can change the default mode, detection threshold, which entity types to
redact, the server port, and where data is stored. See the comments in that file.

---

## How it's laid out

```
C:\Sanitizer\
  start.py                 launcher (web server + opens browser)
  install.bat / run.bat    Windows setup & run
  config.example.yaml      copy to config.yaml to customize
  requirements.txt
  sanitizer/
    config.py              paths & settings
    convert/               document -> markdown + image extraction
    sanitize/              Presidio detection, redaction, image redaction, vault
    index/                 SQLite FTS5 schema, chunking, search
    pipeline.py            ties it all together
    web/                   FastAPI app + browser UI
  mcp_server/
    server.py              MCP server over the sanitized index
  data/                    created at runtime — LOCAL ONLY, never indexed/shared
    raw/                   original files + unredacted extracted images
    sanitized/             sanitized markdown + redacted images
    index.db               FTS search index (what the AI sees)
    vault.db / vault.key   encrypted reversible-token store
  tests/
```

## What counts as PII

Out of the box: PERSON, EMAIL_ADDRESS, PHONE_NUMBER, CREDIT_CARD, CRYPTO,
IBAN_CODE, IP_ADDRESS, US_SSN, US_BANK_NUMBER, US_DRIVER_LICENSE, US_PASSPORT,
US_ITIN, LOCATION, NRP, MEDICAL_LICENSE, URL, DATE_TIME, plus Sanitizer's own
recognizers for API keys, AWS access keys, and PEM private-key blocks. Edit the
`entities` list in `config.yaml` to add or remove types.

## A note on safety

Automated PII detection is very good but not perfect. For high-stakes documents,
skim the sanitized output in the Library tab before relying on it. Destructive
mode plus a review pass is the most conservative setting.
