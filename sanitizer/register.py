"""Make each project folder self-describing for ANY AI assistant.

Sanitizer no longer registers MCP servers with specific assistants — agent
integrations change too often to track reliably. Instead, every project folder
gets a CONNECT.md that explains, in plain terms, how an assistant should read
and search the sanitized documents using only the files in the folder. Paste
the folder path into Claude, ChatGPT, Codex, Cursor, Copilot, Gemini, or any
other assistant that can read local files, and it can work from CONNECT.md.
"""
from __future__ import annotations

from pathlib import Path


def write_workspace_connect(project) -> None:
    """Refresh the self-describing CONNECT.md in a project's folder."""
    write_connect_md(project)


def write_connect_md(project) -> None:
    """Write CONNECT.md: everything any assistant needs to query this workspace
    from the files alone — no MCP server, no configuration."""
    try:
        text = f"""# CONNECT — how to use this workspace ("{project.name}")

This folder contains a **sanitized** copy of a document set: sensitive
information (names, contacts, client identities, credentials, keys, account
numbers, ...) has already been removed or replaced with stable placeholder
tokens. It is safe to read with any AI assistant. The original documents and the
un-redaction vault are stored elsewhere and are NOT in this folder.

## What's here

- `MANIFEST.md` — inventory of every sanitized document. **Read this first.**
- `sanitized/<doc>/<doc>.md` — the full sanitized text of each document, as
  plain Markdown. PDF-derived text contains `===== PAGE n =====` markers — cite
  pages with them.
- `index.db` — a standard SQLite database with a full-text search index.

Placeholder tokens like `[PERSON_17]` are **stable across every file** in this
workspace: the same token always means the same original value. `[REDACTED:TYPE]`
markers are destructive (not cross-referenceable).

## How to answer questions about it

1. Read `MANIFEST.md` to see what documents exist.
2. For a question, either read the relevant `sanitized/.../*.md` file, or run a
   keyword search against `index.db` (below).
3. Quote and cite the page (`===== PAGE n =====`) or the document name.

## Keyword search via SQLite (best for large sets)

Open `index.db` READ-ONLY (`file:index.db?mode=ro`) and query the FTS5 table:

```sql
SELECT d.title, f.heading,
       snippet(chunks_fts, 0, '**', '**', ' ... ', 16) AS hit
FROM chunks_fts f
JOIN documents d ON d.id = f.document_id
WHERE chunks_fts MATCH 'blower surge'
ORDER BY bm25(chunks_fts)
LIMIT 8;
```

FTS5 MATCH syntax: `blower surge` = AND; `"surge protection"` = exact phrase;
`protect*` = prefix; `NEAR(blower surge, 10)` = proximity. The index is
porter-stemmed, so `valves` also matches `valve`.

Schema: `documents(id, doc_uid, title, redaction_mode, sanitized_md_path,
char_count, created_at, ...)`, `chunks(id, document_id, chunk_index, heading,
content)`, `chunks_fts` = FTS5(content, heading, document_id, chunk_id;
tokenize='porter unicode61'), `images`, `chunk_vectors`.

## Semantic search (optional)

`chunk_vectors.vec` holds one little-endian float32[384] blob per chunk,
L2-normalized, so cosine similarity is a plain dot product. Vectors were
produced by **BAAI bge-small-en-v1.5 (quantized ONNX, `Xenova/bge-small-en-v1.5`)**
with CLS pooling. A query vector must come from the same model, embedding the
string `"Represent this sentence for searching relevant passages: " + query`,
then L2-normalized. If you cannot reproduce that exactly, use the keyword search
above.

## Scope

This folder contains ONLY sanitized material and is safe for AI use. Nothing
here can expose the original documents.
"""
        (Path(project.data_dir) / "CONNECT.md").write_text(text, encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass
