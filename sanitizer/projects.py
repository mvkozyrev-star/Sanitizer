"""Project registry.

A *project* is the unit of work in Sanitizer:
  * where its sanitized files, search index, and vault live (data_dir),
  * its sanitation policy — which entity types to redact (checkboxes),
    the default redaction mode, whether to OCR drawing/image text into the
    index, and whether to scrub extracted image files.

Projects are stored in a small JSON registry under the app data dir. The
"default" project points at the app's original data dir so anything ingested
before projects existed remains visible.
"""
from __future__ import annotations

import json
import re
import threading
import uuid
from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone
from pathlib import Path

from .config import ROOT, Config

# All UNSANITIZED material (originals, staged uploads, the token vault) lives
# here — inside the Sanitizer app folder, NEVER inside a project's AI-ready
# workspace. An agent pointed at the workspace folder can only ever reach
# sanitized artifacts.
from .config import HOME as _APP_HOME

PRIVATE_HOME = _APP_HOME / "private"


def _slug(name: str) -> str:
    s = re.sub(r"[^a-zA-Z0-9]+", "-", name).strip("-").lower()
    return s or "project"


def workspace_root(path: Path) -> Path:
    """The folder a project should use for a path the user picked.

    A workspace is <root>\\index.db + <root>\\sanitized\\<doc>\\. People
    naturally pick the inner "sanitized" folder of an existing workspace;
    using it as-is would create an empty sanitized\\sanitized. Step up to
    the real root in that case so the existing files are found."""
    try:
        if path.name.lower() != "sanitized" or not path.is_dir():
            return path
        parent = path.parent
        if (parent / "index.db").exists() or (parent / "MANIFEST.md").exists():
            return parent
        has_docs = any((d / "meta.json").exists()
                       for d in path.iterdir() if d.is_dir())
        if has_docs and not (path / "sanitized").exists():
            return parent
    except OSError:
        pass
    return path


def clean_stray(root: Path) -> None:
    """Remove workspace files this app once wrote INSIDE <root>\\sanitized by
    mistake (a project that was pointed at the inner folder): an empty nested
    "sanitized", a tiny index, CONNECT.md / MANIFEST.md. Never touches
    document folders."""
    inner = root / "sanitized"
    try:
        if not inner.is_dir():
            return
        nested = inner / "sanitized"
        if nested.is_dir() and not any(nested.iterdir()):
            nested.rmdir()
        idx = inner / "index.db"
        if idx.is_file() and idx.stat().st_size <= 65536:
            import sqlite3
            empty = False
            try:
                con = sqlite3.connect(str(idx))
                try:
                    empty = con.execute(
                        "SELECT COUNT(*) FROM documents").fetchone()[0] == 0
                finally:
                    con.close()
            except Exception:  # noqa: BLE001
                empty = False
            if empty:
                for ext in ("", "-wal", "-shm"):
                    Path(str(idx) + ext).unlink(missing_ok=True)
        for name in ("CONNECT.md", "MANIFEST.md"):
            f = inner / name
            if f.is_file() and (root / name).exists():
                f.unlink()
    except OSError:
        pass


@dataclass
class Project:
    id: str
    name: str
    data_dir: str                       # AI-ready workspace (absolute path)
    policy: dict = field(default_factory=dict)
    created_at: str = ""
    private_dir: str = ""               # unsanitized material (app-internal)

    # ---- AI-visible workspace paths -----------------------------------
    @property
    def root(self) -> Path:
        return Path(self.data_dir)

    @property
    def sanitized_dir(self) -> Path:
        return self.root / "sanitized"

    @property
    def index_db(self) -> Path:
        return self.root / "index.db"

    # ---- private (never in the workspace) -----------------------------
    @property
    def private_root(self) -> Path:
        return Path(self.private_dir) if self.private_dir \
            else PRIVATE_HOME / self.id

    @property
    def raw_dir(self) -> Path:
        return self.private_root / "raw"

    @property
    def staging_dir(self) -> Path:
        return self.private_root / "staging"

    @property
    def vault_db(self) -> Path:
        return self.private_root / "vault.db"

    @property
    def vault_key(self) -> Path:
        return self.private_root / "vault.key"

    def ensure_dirs(self) -> None:
        for d in (self.root, self.sanitized_dir,
                  self.private_root, self.raw_dir, self.staging_dir):
            d.mkdir(parents=True, exist_ok=True)

    def to_dict(self) -> dict:
        return asdict(self)


POLICY_VERSION = 3


def default_policy(cfg: Config) -> dict:
    rc = cfg.redaction
    return {
        "default_mode": rc.get("default_mode", "reversible"),
        "entities": list(rc.get("entities", [])),
        "ocr_images": True,          # read drawing/image text into the index
        "redact_images": bool(rc.get("redact_images", False)),
        # don't redact engineering identifiers (ASTM/ANSI refs, instrument
        # tags, durations, model/series designations) NER mislabels as PII
        "preserve_engineering": True,
        # name-detection model: "auto" = best installed (lg > md > sm),
        # or an explicit model name for a speed/accuracy trade-off
        "spacy_model": rc.get("spacy_model") or "auto",
        # name workspace artifacts doc-<fingerprint> instead of a slug of the
        # original filename — for corpora where filenames are confidential
        "anonymize_filenames": False,
        # embed chunks for semantic (by-meaning) search at ingest time
        "semantic_index": True,
        # words/phrases that are ALWAYS redacted regardless of what the
        # detector thinks (client names, project code names, ...). Matched
        # case-insensitively on word boundaries, so "ACME" in prose is caught
        # but the tag ACME_BLOWER_POS_ALT is left intact.
        "custom_terms": [],
        # bumped when new protections are added, so existing projects pick
        # them up once (see ProjectStore._upgrade_policy)
        "policy_version": POLICY_VERSION,
        # words/phrases that are NEVER redacted (vendor names, product lines
        # the detector mistakes for people/places). Same matching rules.
        # If a term appears in both lists, always-redact wins.
        "ignore_terms": [],
    }


class ProjectStore:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        cfg.ensure_dirs()
        self.registry_path = cfg.data_dir / "projects.json"
        self._lock = threading.Lock()
        self._projects: dict[str, Project] = {}
        self._load()
        self._ensure_default()

    # ---- persistence --------------------------------------------------
    def _load(self) -> None:
        if self.registry_path.exists():
            try:
                raw = json.loads(self.registry_path.read_text(encoding="utf-8"))
                for item in raw.get("projects", []):
                    p = Project(**item)
                    self._projects[p.id] = p
            except Exception:  # noqa: BLE001 - corrupted registry -> start fresh
                self._projects = {}

    def _save(self) -> None:
        payload = {"projects": [p.to_dict() for p in self._projects.values()]}
        self.registry_path.parent.mkdir(parents=True, exist_ok=True)
        self.registry_path.write_text(
            json.dumps(payload, indent=2), encoding="utf-8")

    def _ensure_default(self) -> None:
        if "default" not in self._projects:
            p = Project(
                id="default",
                name="Default",
                data_dir=str(self.cfg.data_dir),
                policy=default_policy(self.cfg),
                created_at=datetime.now(timezone.utc).isoformat(),
            )
            self._projects[p.id] = p
            self._save()
        # back-fill any policy keys added in newer versions
        base = default_policy(self.cfg)
        changed = False
        for p in self._projects.values():
            # v2 added the generic ID-number recognizer. Existing projects
            # get it switched on once; anything the user unticks afterwards
            # stays unticked.
            if int(p.policy.get("policy_version") or 1) < POLICY_VERSION:
                ents = list(p.policy.get("entities") or [])
                have = int(p.policy.get("policy_version") or 1)
                if ents and have < 2 and "ID_NUMBER" not in ents:
                    ents.append("ID_NUMBER")
                # v3: web addresses carry company names ("acme.example.com")
                if (ents and "URL" not in ents
                        and ("ORGANIZATION" in ents or "PERSON" in ents)):
                    ents.append("URL")
                p.policy["entities"] = ents
                p.policy["policy_version"] = POLICY_VERSION
                changed = True
            for k, v in base.items():
                if k not in p.policy:
                    p.policy[k] = v
                    changed = True
            if not p.private_dir:
                p.private_dir = str(PRIVATE_HOME / p.id)
                changed = True
            # repair a project that was pointed at the inner "sanitized"
            # folder of an existing workspace
            fixed = workspace_root(Path(p.data_dir))
            if str(fixed) != str(Path(p.data_dir)):
                stray = Path(p.data_dir)
                p.data_dir = str(fixed)
                changed = True
                for junk in (stray / "sanitized", stray / "index.db",
                             stray / "MANIFEST.md", stray / "CONNECT.md"):
                    try:        # leftovers this app created by mistake
                        if junk.is_dir() and not any(junk.iterdir()):
                            junk.rmdir()
                        elif junk.is_file() and junk.name == "index.db" \
                                and junk.stat().st_size <= 65536:
                            for ext in ("", "-wal", "-shm"):
                                Path(str(junk) + ext).unlink(missing_ok=True)
                    except OSError:
                        pass
            self._migrate_private(p)
        if changed:
            self._save()

    def _migrate_private(self, p: Project) -> None:
        """Move unsanitized material out of the AI-visible workspace.

        Older layouts kept raw/, staging/ and the vault inside the project
        folder — where an IDE-attached agent could read them. Runs at every
        startup; a no-op once everything has moved.
        """
        import shutil as _sh
        old_root = Path(p.data_dir)
        priv = p.private_root
        try:
            if priv.resolve() == old_root.resolve():
                return
        except Exception:  # noqa: BLE001
            pass
        for name in ("raw", "staging", "vault.db", "vault.db-wal",
                     "vault.db-shm", "vault.key"):
            src = old_root / name
            dst = priv / name
            if not src.exists():
                continue
            try:
                priv.mkdir(parents=True, exist_ok=True)
                if not dst.exists():
                    _sh.move(str(src), str(dst))
                elif src.is_dir():
                    # merge leftovers, keep existing private copies
                    for child in src.iterdir():
                        target = dst / child.name
                        if not target.exists():
                            _sh.move(str(child), str(target))
                    try:
                        src.rmdir()
                    except OSError:
                        pass
            except Exception:  # noqa: BLE001
                pass  # locked file etc. — retried on next startup

    # ---- CRUD ---------------------------------------------------------
    def list(self) -> list[Project]:
        with self._lock:
            return sorted(self._projects.values(), key=lambda p: p.created_at)

    def get(self, project_id: str) -> Project | None:
        with self._lock:
            return self._projects.get(project_id)

    def find(self, ident: str) -> Project | None:
        """Resolve by id or (case-insensitive) name."""
        with self._lock:
            if ident in self._projects:
                return self._projects[ident]
            low = ident.strip().lower()
            for p in self._projects.values():
                if p.name.strip().lower() == low:
                    return p
        return None

    def create(self, name: str, data_dir: str | None = None,
               policy: dict | None = None) -> Project:
        name = (name or "").strip()
        if not name:
            raise ValueError("Project name is required")
        pid = f"{_slug(name)}-{uuid.uuid4().hex[:6]}"
        if data_dir and str(data_dir).strip():
            root = Path(str(data_dir).strip())
            if not root.is_absolute():
                raise ValueError("Project location must be an absolute path "
                                 "(e.g. C:\\AIWork\\MyProject)")
            root = workspace_root(root)
            with self._lock:
                for other in self._projects.values():
                    try:
                        mine = root.resolve()
                        theirs = Path(other.data_dir).resolve()
                        same = mine == theirs
                        # at or below the other project's "sanitized" folder
                        inside = (theirs / "sanitized") in (mine, *mine.parents)
                    except OSError:
                        same = inside = False
                    if same or inside:
                        raise ValueError(
                            f'This folder already belongs to the project '
                            f'"{other.name}". Select that project instead of '
                            f'creating a new one.')
            clean_stray(root)
        else:
            root = self.cfg.data_dir / "projects" / _slug(name)
        pol = default_policy(self.cfg)
        if policy:
            pol.update(policy)
        p = Project(
            id=pid, name=name, data_dir=str(root), policy=pol,
            created_at=datetime.now(timezone.utc).isoformat(),
            private_dir=str(PRIVATE_HOME / pid),
        )
        p.ensure_dirs()
        with self._lock:
            self._projects[p.id] = p
            self._save()
        return p

    def update(self, project_id: str, name: str | None = None,
               policy: dict | None = None) -> Project | None:
        with self._lock:
            p = self._projects.get(project_id)
            if not p:
                return None
            if name and name.strip():
                p.name = name.strip()
            if policy is not None:
                # replace known keys only; unknown keys ignored
                for k in ("default_mode", "entities", "ocr_images",
                          "redact_images", "preserve_engineering",
                          "spacy_model", "anonymize_filenames",
                          "semantic_index", "custom_terms", "ignore_terms"):
                    if k in policy:
                        p.policy[k] = policy[k]
            self._save()
            return p

    def delete(self, project_id: str) -> bool:
        """Remove a project from the registry (files on disk are kept)."""
        if project_id == "default":
            return False
        with self._lock:
            if project_id not in self._projects:
                return False
            del self._projects[project_id]
            self._save()
            return True
