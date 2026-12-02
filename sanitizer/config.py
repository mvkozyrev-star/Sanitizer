"""Configuration loading and path resolution for Sanitizer.

All runtime paths derive from a single project root so the app is fully
portable: copy the folder anywhere and it still works.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

# Project root = the folder that contains this package's parent.
ROOT = Path(__file__).resolve().parent.parent


# ---------------------------------------------------------------------------
#  Writable home resolution (portable vs installed/packaged)
# ---------------------------------------------------------------------------
# Portable layout (C:\Sanitizer): code and data share ROOT — unchanged.
# Installed layout (MSIX / Program Files): code dir is read-only, so all
# mutable state (data, private storage, models, config) lives in
# %LOCALAPPDATA%\Sanitizer instead. Override with SANITIZER_HOME.
def _dir_writable(p: Path) -> bool:
    try:
        p.mkdir(parents=True, exist_ok=True)
        probe = p / ".write-probe"
        probe.write_text("x", encoding="utf-8")
        probe.unlink()
        return True
    except Exception:  # noqa: BLE001
        return False


def _is_portable() -> bool:
    # explicit marker dropped by the direct installer (covers per-user
    # installs under %LOCALAPPDATA%\Programs, which are writable)
    if (ROOT / "installed.marker").exists():
        return False
    marks = ("WindowsApps", "Program Files", "Program Files (x86)")
    return (not any(m in str(ROOT) for m in marks)
            and _dir_writable(ROOT / "data"))


# True when running from a read-only install (MSIX package / Program Files):
# drives sanitizer-mcp alias registration and disables shortcut writing.
IS_PACKAGED = not _is_portable()


def _resolve_home() -> Path:
    env = os.environ.get("SANITIZER_HOME")
    if env:
        p = Path(env)
        p.mkdir(parents=True, exist_ok=True)
        return p
    if not IS_PACKAGED:
        return ROOT
    base = os.environ.get("LOCALAPPDATA")
    p = (Path(base) / "Sanitizer") if base else (Path.home() / ".sanitizer")
    p.mkdir(parents=True, exist_ok=True)
    return p


HOME = _resolve_home()

# Some libraries cache next to their own package files, which breaks under a
# read-only install (MSIX/Program Files). Redirect them into HOME. tldextract
# is presidio's URL-recognizer dependency and honors TLDEXTRACT_CACHE.
_LIB_CACHE = HOME / "private" / "lib-cache"
try:
    (_LIB_CACHE / "tldextract").mkdir(parents=True, exist_ok=True)
except Exception:  # noqa: BLE001
    pass
os.environ.setdefault("TLDEXTRACT_CACHE", str(_LIB_CACHE / "tldextract"))


DEFAULTS: dict[str, Any] = {
    "data_dir": "data",
    "redaction": {
        "default_mode": "reversible",
        "destructive_marker": "REDACTED",
        "score_threshold": 0.35,
        "language": "en",
        "max_segment_chars": 100000,
        "spacy_model": None,   # None = auto (lg > md > sm). Set e.g. en_core_web_sm for speed.
        "entities": [
            "PERSON", "ORGANIZATION", "ID_NUMBER", "EMAIL_ADDRESS", "PHONE_NUMBER", "CREDIT_CARD",
            "CRYPTO", "IBAN_CODE", "IP_ADDRESS", "US_SSN", "US_BANK_NUMBER",
            "US_DRIVER_LICENSE", "US_PASSPORT", "US_ITIN", "LOCATION",
            "US_ZIP", "NRP", "MEDICAL_LICENSE", "URL", "DATE_TIME", "MONEY",
            "API_KEY", "AWS_ACCESS_KEY", "PRIVATE_KEY_BLOCK",
        ],
        "redact_images": False,
        "min_image_dimension": 64,
        "max_images_per_doc": 200,
    },
    "vault": {
        "key_file": "vault.key",
        "db_file": "vault.db",
    },
    "index": {
        "db_file": "index.db",
        "chunk_chars": 1200,
        "chunk_overlap": 150,
    },
    "server": {
        "host": "127.0.0.1",
        "port": 8765,
        "open_browser": True,
    },
}


def _deep_merge(base: dict, override: dict) -> dict:
    out = dict(base)
    for k, v in (override or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = v
    return out


@dataclass
class Config:
    raw: dict = field(default_factory=dict)

    # ---- resolved paths -------------------------------------------------
    @property
    def data_dir(self) -> Path:
        p = Path(self.raw["data_dir"])
        if not p.is_absolute():
            p = HOME / p
        return p

    @property
    def raw_dir(self) -> Path:
        return self.data_dir / "raw"

    @property
    def sanitized_dir(self) -> Path:
        return self.data_dir / "sanitized"

    @property
    def index_db(self) -> Path:
        return self.data_dir / self.raw["index"]["db_file"]

    @property
    def vault_db(self) -> Path:
        return self.data_dir / self.raw["vault"]["db_file"]

    @property
    def vault_key(self) -> Path:
        return self.data_dir / self.raw["vault"]["key_file"]

    # ---- convenience accessors -----------------------------------------
    @property
    def redaction(self) -> dict:
        return self.raw["redaction"]

    @property
    def index(self) -> dict:
        return self.raw["index"]

    @property
    def server(self) -> dict:
        return self.raw["server"]

    def ensure_dirs(self) -> None:
        for d in (self.data_dir, self.raw_dir, self.sanitized_dir):
            d.mkdir(parents=True, exist_ok=True)


def load_config(path: str | os.PathLike | None = None) -> Config:
    """Load config.yaml (falling back to config.example.yaml, then defaults)."""
    candidates = []
    if path:
        candidates.append(Path(path))
    candidates += [HOME / "config.yaml", ROOT / "config.yaml",
                   ROOT / "config.example.yaml"]

    user_cfg: dict = {}
    for c in candidates:
        if c.exists():
            with open(c, "r", encoding="utf-8") as fh:
                user_cfg = yaml.safe_load(fh) or {}
            break

    merged = _deep_merge(DEFAULTS, user_cfg)
    return Config(raw=merged)


# A module-level singleton for convenience.
_CONFIG: Config | None = None


def get_config(reload: bool = False) -> Config:
    global _CONFIG
    if _CONFIG is None or reload:
        _CONFIG = load_config()
    return _CONFIG
