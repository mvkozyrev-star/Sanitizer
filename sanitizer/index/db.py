"""SQLite storage + FTS5 full-text search over SANITIZED content only.

Nothing sensitive is stored here: every row of searchable text has already
passed through the redactor. This is the database that Claude / Codex read via
the MCP server, so by construction they can only ever see sanitized content.
"""
from __future__ import annotations

import json
import sqlite3
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable


SCHEMA = """
CREATE TABLE IF NOT EXISTS documents (
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    doc_uid            TEXT UNIQUE NOT NULL,
    source_name        TEXT NOT NULL,
    source_ext         TEXT,
    title              TEXT,
    redaction_mode     TEXT,
    sanitized_md_path  TEXT,
    source_sha256      TEXT,
    char_count         INTEGER DEFAULT 0,
    entity_counts_json TEXT DEFAULT '{}',
    warnings_json      TEXT DEFAULT '[]',
    created_at         TEXT DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS chunks (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    document_id  INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    chunk_index  INTEGER NOT NULL,
    heading      TEXT,
    content      TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_chunks_doc ON chunks(document_id);

CREATE TABLE IF NOT EXISTS images (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    document_id  INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    path         TEXT NOT NULL,
    redacted     INTEGER DEFAULT 0,
    entities_json TEXT DEFAULT '[]',
    warning      TEXT DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_images_doc ON images(document_id);

CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5(
    content,
    heading,
    document_id UNINDEXED,
    chunk_id    UNINDEXED,
    tokenize = 'porter unicode61'
);

CREATE TABLE IF NOT EXISTS chunk_vectors (
    chunk_id     INTEGER PRIMARY KEY REFERENCES chunks(id) ON DELETE CASCADE,
    document_id  INTEGER NOT NULL,
    model        TEXT NOT NULL,
    vec          BLOB NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_vec_doc ON chunk_vectors(document_id);
"""


@dataclass
class SearchHit:
    document_id: int
    doc_uid: str
    title: str
    source_name: str
    chunk_index: int
    heading: str
    snippet: str
    score: float


class Index:
    def __init__(self, db_path: Path):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        # one connection is shared by the web threads and the processing
        # thread: every public method runs under this lock (see _locked)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL;")
        self._conn.execute("PRAGMA foreign_keys=ON;")
        self._conn.executescript(SCHEMA)
        self._conn.commit()

    # ---- write ----------------------------------------------------------
    def upsert_document(
        self,
        *,
        doc_uid: str,
        source_name: str,
        source_ext: str,
        title: str,
        redaction_mode: str,
        sanitized_md_path: str,
        source_sha256: str,
        char_count: int,
        entity_counts: dict,
        warnings: list,
        chunks: Iterable[dict],
        images: Iterable[dict] = (),
    ) -> int:
        cur = self._conn.cursor()
        # Replace any existing doc with the same uid (re-ingest).
        old = cur.execute("SELECT id FROM documents WHERE doc_uid=?", (doc_uid,)).fetchone()
        if old:
            # same transaction as the insert below: a reader never sees the
            # document "missing" halfway through a re-ingest
            self._delete_document(old["id"], commit=False)

        cur.execute(
            """INSERT INTO documents
               (doc_uid, source_name, source_ext, title, redaction_mode,
                sanitized_md_path, source_sha256, char_count,
                entity_counts_json, warnings_json)
               VALUES (?,?,?,?,?,?,?,?,?,?)""",
            (doc_uid, source_name, source_ext, title, redaction_mode,
             sanitized_md_path, source_sha256, char_count,
             json.dumps(entity_counts), json.dumps(warnings)),
        )
        doc_id = cur.lastrowid

        for ch in chunks:
            cur.execute(
                "INSERT INTO chunks(document_id, chunk_index, heading, content) "
                "VALUES (?,?,?,?)",
                (doc_id, ch["chunk_index"], ch.get("heading", ""), ch["content"]),
            )
            chunk_id = cur.lastrowid
            cur.execute(
                "INSERT INTO chunks_fts(content, heading, document_id, chunk_id) "
                "VALUES (?,?,?,?)",
                (ch["content"], ch.get("heading", ""), doc_id, chunk_id),
            )

        for im in images:
            cur.execute(
                "INSERT INTO images(document_id, path, redacted, entities_json, warning) "
                "VALUES (?,?,?,?,?)",
                (doc_id, im["path"], int(im.get("redacted", 0)),
                 json.dumps(im.get("entities", [])), im.get("warning", "")),
            )

        self._conn.commit()
        return doc_id

    def _delete_document(self, doc_id: int, commit: bool = True) -> None:
        self._conn.execute("DELETE FROM chunks_fts WHERE document_id=?", (doc_id,))
        self._conn.execute("DELETE FROM chunk_vectors WHERE document_id=?", (doc_id,))
        self._conn.execute("DELETE FROM chunks WHERE document_id=?", (doc_id,))
        self._conn.execute("DELETE FROM images WHERE document_id=?", (doc_id,))
        self._conn.execute("DELETE FROM documents WHERE id=?", (doc_id,))
        if commit:
            self._conn.commit()

    def delete_document(self, doc_uid: str) -> bool:
        row = self._conn.execute(
            "SELECT id FROM documents WHERE doc_uid=?", (doc_uid,)
        ).fetchone()
        if not row:
            return False
        self._delete_document(row["id"])
        return True

    # ---- read -----------------------------------------------------------
    def search(self, query: str, limit: int = 10) -> list[SearchHit]:
        if not query or not query.strip():
            return []
        fts_query = _to_fts_query(query)
        rows = self._conn.execute(
            """
            SELECT
                d.id           AS document_id,
                d.doc_uid      AS doc_uid,
                d.title        AS title,
                d.source_name  AS source_name,
                c.chunk_index  AS chunk_index,
                c.heading      AS heading,
                snippet(chunks_fts, 0, '«', '»', ' … ', 12) AS snippet,
                bm25(chunks_fts) AS score
            FROM chunks_fts
            JOIN chunks    c ON c.id = chunks_fts.chunk_id
            JOIN documents d ON d.id = chunks_fts.document_id
            WHERE chunks_fts MATCH ?
            ORDER BY score
            LIMIT ?
            """,
            (fts_query, limit),
        ).fetchall()
        return [
            SearchHit(
                document_id=r["document_id"], doc_uid=r["doc_uid"],
                title=r["title"] or "", source_name=r["source_name"],
                chunk_index=r["chunk_index"], heading=r["heading"] or "",
                snippet=r["snippet"] or "", score=float(r["score"]),
            )
            for r in rows
        ]

    def list_documents(self) -> list[dict]:
        rows = self._conn.execute(
            """SELECT id, doc_uid, source_name, source_ext, title, redaction_mode,
                      sanitized_md_path, char_count, entity_counts_json, created_at
               FROM documents ORDER BY created_at DESC, id DESC"""
        ).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["entity_counts"] = json.loads(d.pop("entity_counts_json") or "{}")
            out.append(d)
        return out

    def get_document(self, doc_uid: str, include_content: bool = True) -> dict | None:
        r = self._conn.execute(
            "SELECT * FROM documents WHERE doc_uid=?", (doc_uid,)
        ).fetchone()
        if not r:
            return None
        d = dict(r)
        d["entity_counts"] = json.loads(d.pop("entity_counts_json") or "{}")
        d["warnings"] = json.loads(d.pop("warnings_json") or "[]")
        d["images"] = [dict(x) for x in self._conn.execute(
            "SELECT path, redacted, entities_json, warning FROM images WHERE document_id=?",
            (r["id"],)).fetchall()]
        if include_content:
            chunks = self._conn.execute(
                "SELECT chunk_index, heading, content FROM chunks "
                "WHERE document_id=? ORDER BY chunk_index", (r["id"],)
            ).fetchall()
            d["content"] = "\n\n".join(c["content"] for c in chunks)
            d["chunk_count"] = len(chunks)
        return d

    # ---- semantic vectors ------------------------------------------------
    def chunks_without_vectors(self, limit: int = 100000) -> list[dict]:
        rows = self._conn.execute(
            """SELECT c.id AS chunk_id, c.document_id, c.content
               FROM chunks c LEFT JOIN chunk_vectors v ON v.chunk_id = c.id
               WHERE v.chunk_id IS NULL LIMIT ?""", (limit,)).fetchall()
        return [dict(r) for r in rows]

    def add_vectors(self, items: list[tuple[int, int, bytes]], model: str) -> None:
        """items: (chunk_id, document_id, float32-vector bytes)."""
        self._conn.executemany(
            "INSERT OR REPLACE INTO chunk_vectors(chunk_id, document_id, model, vec) "
            "VALUES (?,?,?,?)",
            [(cid, did, model, vec) for cid, did, vec in items])
        self._conn.commit()

    def semantic_search(self, query_vec, limit: int = 10) -> list[dict]:
        """Brute-force cosine over stored vectors (fast at this scale)."""
        import numpy as np

        rows = self._conn.execute(
            "SELECT chunk_id, document_id, vec FROM chunk_vectors").fetchall()
        if not rows:
            return []
        mat = np.vstack([np.frombuffer(r["vec"], dtype=np.float32)
                         for r in rows])
        scores = mat @ np.asarray(query_vec, dtype=np.float32)
        order = np.argsort(-scores)[:limit]
        out = []
        for i in order:
            r = rows[int(i)]
            c = self._conn.execute(
                """SELECT c.chunk_index, c.heading, c.content,
                          d.doc_uid, d.title, d.source_name
                   FROM chunks c JOIN documents d ON d.id = c.document_id
                   WHERE c.id = ?""", (r["chunk_id"],)).fetchone()
            if not c:
                continue
            out.append({
                "doc_uid": c["doc_uid"], "title": c["title"] or "",
                "source_name": c["source_name"],
                "heading": c["heading"] or "",
                "chunk_index": c["chunk_index"],
                "snippet": " ".join((c["content"] or "").split())[:320],
                "score": round(float(scores[int(i)]), 4),
            })
        return out

    def vector_stats(self) -> dict:
        n = self._conn.execute("SELECT COUNT(*) FROM chunk_vectors").fetchone()[0]
        total = self._conn.execute("SELECT COUNT(*) FROM chunks").fetchone()[0]
        return {"vectors": n, "chunks": total}

    def stats(self) -> dict:
        docs = self._conn.execute("SELECT COUNT(*) FROM documents").fetchone()[0]
        chunks = self._conn.execute("SELECT COUNT(*) FROM chunks").fetchone()[0]
        images = self._conn.execute("SELECT COUNT(*) FROM images").fetchone()[0]
        return {"documents": docs, "chunks": chunks, "images": images}

    def close(self) -> None:
        try:
            self._conn.close()
        except Exception:  # noqa: BLE001
            pass


def _to_fts_query(query: str) -> str:
    """Turn a user query into a safe FTS5 MATCH expression.

    We quote each term to neutralize FTS5 operator characters, then OR them so
    partial matches still surface results. A leading/trailing '*' on a bare
    term is preserved for prefix search.
    """
    terms = [t for t in query.replace('"', " ").split() if t]
    if not terms:
        return '""'
    safe = []
    for t in terms:
        prefix = t.endswith("*")
        core = t.rstrip("*")
        core = core.replace("'", "")
        if not core:
            continue
        safe.append(f'"{core}"*' if prefix else f'"{core}"')
    return " OR ".join(safe) if safe else '""'


def _locked(fn):
    import functools

    @functools.wraps(fn)
    def wrapper(self, *a, **kw):
        with self._lock:
            return fn(self, *a, **kw)
    return wrapper


for _name in ("upsert_document", "delete_document", "search", "list_documents",
              "get_document", "chunks_without_vectors", "add_vectors",
              "semantic_search", "vector_stats", "stats"):
    setattr(Index, _name, _locked(getattr(Index, _name)))
