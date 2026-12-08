"""Encrypted, local-only vault mapping redaction tokens <-> original values.

Used only in *reversible* mode. The vault lets you turn an LLM's answer that
references `[PERSON_1]` back into the real name AFTER the model has responded —
without the real value ever leaving your machine.

Storage: SQLite. Original values are encrypted at rest with Fernet
(AES-128-CBC + HMAC). The symmetric key lives in a local key file that is NEVER
sent anywhere and is git-ignored. Lose the key = lose the ability to un-redact.

Dedup: a keyed HMAC of the normalized value lets us find an existing token for
a repeated value without decrypting every row, so the same real value always
maps to the same token (stable across documents).
"""
from __future__ import annotations

import hashlib
import hmac
import sqlite3
import threading
from pathlib import Path


class Vault:
    def __init__(self, db_path: Path, key_path: Path):
        self.db_path = Path(db_path)
        self.key_path = Path(key_path)
        self._lock = threading.Lock()
        self._fernet, self._hmac_key = self._load_crypto()
        self._conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self._conn.execute("PRAGMA journal_mode=WAL;")
        self._init_schema()

    # ---- crypto setup ---------------------------------------------------
    def _load_crypto(self):
        from cryptography.fernet import Fernet

        self.key_path.parent.mkdir(parents=True, exist_ok=True)
        if self.key_path.exists():
            key = self.key_path.read_bytes().strip()
        else:
            key = Fernet.generate_key()
            self.key_path.write_bytes(key)
            try:  # best-effort lock down (POSIX); harmless on Windows
                self.key_path.chmod(0o600)
            except Exception:  # noqa: BLE001
                pass
        # Derive a separate HMAC key from the Fernet key for dedup hashing.
        hmac_key = hashlib.sha256(b"sanitizer-hmac|" + key).digest()
        return Fernet(key), hmac_key

    def _init_schema(self) -> None:
        self._conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS tokens (
                token        TEXT PRIMARY KEY,
                entity_type  TEXT NOT NULL,
                value_hmac   TEXT NOT NULL,
                ciphertext   BLOB NOT NULL,
                created_at   TEXT DEFAULT (datetime('now'))
            );
            CREATE UNIQUE INDEX IF NOT EXISTS idx_tokens_hmac
                ON tokens(entity_type, value_hmac);
            CREATE INDEX IF NOT EXISTS idx_tokens_value
                ON tokens(value_hmac);
            CREATE TABLE IF NOT EXISTS counters (
                entity_type TEXT PRIMARY KEY,
                n           INTEGER NOT NULL DEFAULT 0
            );
            """
        )
        self._conn.commit()

    # ---- helpers --------------------------------------------------------
    def _hmac(self, value: str) -> str:
        norm = " ".join(value.split()).lower().encode("utf-8")
        return hmac.new(self._hmac_key, norm, hashlib.sha256).hexdigest()

    # ---- public API -----------------------------------------------------
    def get_or_create_token(self, entity_type: str, original: str) -> str:
        """Return a stable token for (entity_type, original), creating it if new."""
        h = self._hmac(original)
        with self._lock:
            row = self._conn.execute(
                "SELECT token FROM tokens WHERE entity_type=? AND value_hmac=?",
                (entity_type, h),
            ).fetchone()
            if row:
                return row[0]
            # One value, one token for the whole project: a company that NER
            # calls ORGANIZATION in one file and that later becomes an
            # always-redact CUSTOM_TERM (or is read as a PERSON on a noisy
            # scan) must not turn into a second, unrelated token — an AI
            # reading both files would treat them as two different parties.
            # The first token minted for the value wins, whatever its type.
            row = self._conn.execute(
                "SELECT token FROM tokens WHERE value_hmac=? "
                "ORDER BY rowid LIMIT 1",
                (h,),
            ).fetchone()
            if row:
                return row[0]

            cur = self._conn.execute(
                "SELECT n FROM counters WHERE entity_type=?", (entity_type,)
            ).fetchone()
            n = (cur[0] if cur else 0) + 1
            self._conn.execute(
                "INSERT INTO counters(entity_type, n) VALUES(?,?) "
                "ON CONFLICT(entity_type) DO UPDATE SET n=excluded.n",
                (entity_type, n),
            )
            token = f"[{entity_type}_{n}]"
            ct = self._fernet.encrypt(original.encode("utf-8"))
            self._conn.execute(
                "INSERT INTO tokens(token, entity_type, value_hmac, ciphertext) "
                "VALUES(?,?,?,?)",
                (token, entity_type, h, ct),
            )
            self._conn.commit()
            return token

    def resolve(self, token: str) -> str | None:
        row = self._conn.execute(
            "SELECT ciphertext FROM tokens WHERE token=?", (token,)
        ).fetchone()
        if not row:
            return None
        return self._fernet.decrypt(row[0]).decode("utf-8")

    def unredact(self, text: str) -> str:
        """Replace every known token in *text* with its original value."""
        import re

        def _sub(m: re.Match) -> str:
            tok = m.group(0)
            val = self.resolve(tok)
            return val if val is not None else tok

        return re.sub(r"\[[A-Z0-9_]+_\d+\]", _sub, text)

    def known_values(self, limit: int = 20000) -> list[tuple[str, str]]:
        """(entity_type, original value) for everything tokenized so far in
        this project. Used locally so a value caught in one document is also
        removed from the next; never leaves the machine."""
        rows = self._conn.execute(
            "SELECT entity_type, ciphertext FROM tokens LIMIT ?", (limit,)
        ).fetchall()
        out = []
        for et, ct in rows:
            try:
                out.append((et, self._fernet.decrypt(ct).decode("utf-8")))
            except Exception:  # noqa: BLE001
                continue
        return out

    def stats(self) -> dict:
        rows = self._conn.execute(
            "SELECT entity_type, COUNT(*) FROM tokens GROUP BY entity_type"
        ).fetchall()
        return {et: c for et, c in rows}

    def close(self) -> None:
        try:
            self._conn.close()
        except Exception:  # noqa: BLE001
            pass
