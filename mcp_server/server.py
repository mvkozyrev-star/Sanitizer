"""Sanitizer MCP server — project-centric.

One global registration serves ALL Sanitizer projects. The assistant works in
terms of projects: list them, then search/read within one by name — or search
everything at once when no project is given.

Only sanitized indexes are ever opened; the vault and raw originals are
unreachable through these tools, so no sensitive data can flow to a model.

Optional environment:
  SANITIZER_PROJECT  — default project scope (set by the .mcp.json that
                       Sanitizer drops into each project folder)
  SANITIZER_INDEX    — explicit index path override (advanced)

Run:  python mcp_server/server.py
"""
from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sanitizer.config import get_config  # noqa: E402
from sanitizer.index import Index  # noqa: E402

try:
    from mcp.server.fastmcp import FastMCP
except Exception as e:  # noqa: BLE001
    sys.stderr.write(
        "The 'mcp' package is required to run the Sanitizer MCP server.\n"
        f"Install it with:  pip install mcp\nImport error: {e}\n")
    raise SystemExit(1)


# ---------------------------------------------------------------------------
#  Path resolution — registry entries store Windows paths; when this server
#  runs inside a sandbox/VM (e.g. the Cowork desktop app), those may need
#  translating onto the local mounts.
# ---------------------------------------------------------------------------
def _resolve_path(s: str) -> Path:
    p = Path(s)
    if p.exists():
        return p
    m = re.match(r"^([A-Za-z]):[\\/](.*)$", str(s))
    if not m:
        return p
    drive, rest = m.group(1), m.group(2).replace("\\", "/")
    # common drive-mount conventions
    for base in (f"/mnt/{drive.lower()}", f"/mnt/{drive.upper()}",
                 f"/mnt/host/{drive.lower()}", f"/mnt/host/{drive.upper()}",
                 f"/{drive.lower()}"):
        c = Path(base) / rest
        if c.exists():
            return c
    # folder-mount heuristic: match the path's tail against where THIS code
    # lives (C:\Sanitizer\... -> <mount>/Sanitizer/...) and its siblings
    parts = [x for x in rest.split("/") if x]
    for i in range(len(parts)):
        tail = Path(*parts[i:]) if parts[i:] else None
        if tail is None:
            continue
        for anchor in (ROOT, ROOT.parent, ROOT.parent.parent):
            try:
                c = anchor / tail
                if c.exists():
                    return c
            except Exception:  # noqa: BLE001
                continue
    return p


# ---------------------------------------------------------------------------
#  Project registry access
# ---------------------------------------------------------------------------
def _registry_path() -> Path:
    cfg = get_config()
    for cand in (cfg.data_dir / "projects.json",
                 ROOT / "data" / "projects.json"):
        cand = _resolve_path(str(cand))
        if cand.exists():
            return cand
    return cfg.data_dir / "projects.json"


def _load_projects() -> list[dict]:
    reg = _registry_path()
    if reg.exists():
        try:
            return json.loads(reg.read_text(encoding="utf-8")).get("projects", [])
        except Exception:  # noqa: BLE001
            pass
    cfg = get_config()
    return [{"id": "default", "name": "Default", "data_dir": str(cfg.data_dir)}]


def _index_path(p: dict) -> Path:
    return _resolve_path(p["data_dir"]) / "index.db"


def _projects_with_index() -> list[dict]:
    return [p for p in _load_projects() if _index_path(p).exists()]


def _resolve_project(ident: str) -> dict:
    """Resolve by id, exact name, or unique substring (case-insensitive)."""
    projects = _load_projects()
    low = ident.strip().lower()
    for p in projects:
        if p["id"] == ident:
            return p
    for p in projects:
        if p.get("name", "").strip().lower() == low:
            return p
    subs = [p for p in projects
            if low in p.get("name", "").lower() or low in p["id"].lower()]
    if len(subs) == 1:
        return subs[0]
    names = ", ".join(f"\"{p['name']}\" (id={p['id']})" for p in projects)
    raise ValueError(f"Unknown or ambiguous project '{ident}'. "
                     f"Available projects: {names}")


def _scope(project: str) -> list[dict]:
    """Projects to operate on: explicit arg > env default > all projects."""
    ident = (project or "").strip() or os.environ.get("SANITIZER_PROJECT", "").strip()
    if ident:
        return [_resolve_project(ident)]
    return _projects_with_index()


def _open(p: dict) -> Index:
    path = _index_path(p)
    env_path = os.environ.get("SANITIZER_INDEX")
    if env_path:
        ep = Path(env_path)
        path = ep if ep.is_absolute() else (ROOT / ep)
    if not path.exists():
        raise FileNotFoundError(
            f"Project '{p.get('name')}' has no index yet — ingest documents "
            f"in the Sanitizer app first.")
    return Index(path)


# ---------------------------------------------------------------------------
mcp = FastMCP(
    "sanitizer",
    instructions=(
        "Local, sanitized document workspaces, organized into PROJECTS. "
        "Everything returned here was scrubbed of personal/sensitive data "
        "before indexing; placeholders like [PERSON_17] are stable opaque "
        "tokens (the same token always refers to the same original value "
        "across all files of a project — cross-reference them freely). "
        "Typical flow: list_projects() to see what exists, get_manifest(project) "
        "to read a project's file inventory, then search_documents(query, "
        "project) for exact terms/tags/identifiers or semantic_search(query, "
        "project) for conceptual questions, and get_document(doc_uid, project) "
        "for full text. Omitting `project` searches every project at once. "
        "PDF text contains '===== PAGE n =====' markers — cite pages with them."
    ),
)


@mcp.tool()
def server_info() -> dict:
    """Diagnostics: where this server instance runs and what it can see.
    Useful when a client shows unexpected empty results."""
    cfg = get_config()
    reg = _registry_path()
    projects = _load_projects()
    return {
        "platform": sys.platform,
        "python": sys.executable,
        "cwd": os.getcwd(),
        "server_root": str(ROOT),
        "config_data_dir": str(cfg.data_dir),
        "registry_path": str(reg),
        "registry_exists": reg.exists(),
        "projects_in_registry": [
            {"id": p["id"], "data_dir": p["data_dir"],
             "resolved_data_dir": str(_resolve_path(p["data_dir"])),
             "index_found": _index_path(p).exists()}
            for p in projects
        ],
    }


@mcp.tool()
def list_projects() -> dict:
    """List every Sanitizer project on this machine, with document counts."""
    out = []
    for p in _load_projects():
        entry = {"id": p["id"], "name": p.get("name"),
                 "has_documents": False, "documents": 0}
        if _index_path(p).exists():
            try:
                idx = _open(p)
                try:
                    entry["documents"] = idx.stats()["documents"]
                    entry["has_documents"] = entry["documents"] > 0
                finally:
                    idx.close()
            except Exception:  # noqa: BLE001
                pass
        out.append(entry)
    return {"projects": out,
            "hint": "Address a project by its name in the other tools, e.g. "
                    "search_documents(query='surge protection', project='" +
                    (out[0]["name"] if out else "Default") + "')."}


@mcp.tool()
def get_manifest(project: str = "") -> dict:
    """Read a project's MANIFEST.md — its file inventory (sources, content
    fingerprints, encodings, redaction counts). The best starting point.

    Args:
        project: Project name or id. Empty = the default/pinned project, or
                 every project if none is pinned.
    """
    results = []
    for p in _scope(project):
        mp = _resolve_path(p["data_dir"]) / "MANIFEST.md"
        results.append({
            "project": p.get("name"),
            "manifest": mp.read_text(encoding="utf-8")
            if mp.exists() else "(no MANIFEST.md yet — ingest documents first)",
        })
    return {"manifests": results}


@mcp.tool()
def search_documents(query: str, project: str = "", limit: int = 8) -> dict:
    """Full-text search over sanitized documents.

    Args:
        query: Search terms (plain words; trailing * for prefix match).
        project: Project name or id. Empty = search ALL projects.
        limit: Max results overall (1-50).
    """
    limit = max(1, min(int(limit), 50))
    hits_all = []
    for p in _scope(project):
        try:
            idx = _open(p)
        except FileNotFoundError:
            continue
        try:
            for h in idx.search(query, limit):
                hits_all.append({
                    "project": p.get("name"),
                    "doc_uid": h.doc_uid,
                    "title": h.title,
                    "heading": h.heading,
                    "snippet": h.snippet.replace("«", "**").replace("»", "**"),
                    "_score": h.score,
                })
        finally:
            idx.close()
    hits_all.sort(key=lambda x: x["_score"])   # bm25: lower is better
    for h in hits_all:
        h.pop("_score", None)
    return {"query": query, "count": len(hits_all[:limit]),
            "results": hits_all[:limit]}


@mcp.tool()
def semantic_search(query: str, project: str = "", limit: int = 8) -> dict:
    """Search by MEANING (local embeddings) — finds passages about a concept
    even when the wording differs. Use search_documents for exact terms,
    tags, and identifiers; use this for conceptual questions.

    Args:
        query: Natural-language description of what you're looking for.
        project: Project name or id. Empty = search ALL projects.
        limit: Max results overall (1-50).
    """
    try:
        from sanitizer import semantic
    except Exception as e:  # noqa: BLE001
        return {"error": f"semantic module unavailable: {e}"}
    if not semantic.available():
        return {"error": "Semantic index isn't set up on this machine yet — "
                         "open Sanitizer's Search tab and click 'Build "
                         "semantic index'. Keyword search_documents works "
                         "regardless."}
    limit = max(1, min(int(limit), 50))
    qv = semantic.embed_query(query)
    hits = []
    for p in _scope(project):
        try:
            idx = _open(p)
        except FileNotFoundError:
            continue
        try:
            for h in idx.semantic_search(qv, limit):
                h["project"] = p.get("name")
                h.pop("source_name", None)
                hits.append(h)
        finally:
            idx.close()
    hits.sort(key=lambda x: -x.get("score", 0))
    return {"query": query, "count": len(hits[:limit]),
            "results": hits[:limit]}


@mcp.tool()
def get_document(doc_uid: str, project: str = "") -> dict:
    """Return the full sanitized text of one document.

    Args:
        doc_uid: Document id from search_documents / list_documents.
        project: Project name or id. Empty = look across all projects.
    """
    for p in _scope(project):
        try:
            idx = _open(p)
        except FileNotFoundError:
            continue
        try:
            doc = idx.get_document(doc_uid, include_content=True)
        finally:
            idx.close()
        if doc:
            return {
                "project": p.get("name"),
                "doc_uid": doc["doc_uid"],
                "title": doc.get("title"),
                "file": doc.get("sanitized_md_path"),
                "redaction_mode": doc.get("redaction_mode"),
                "entity_counts": doc.get("entity_counts", {}),
                "content": doc.get("content", ""),
            }
    return {"error": f"No document with uid '{doc_uid}' found."}


@mcp.tool()
def list_documents(project: str = "") -> dict:
    """List documents, grouped by project.

    Args:
        project: Project name or id. Empty = every project.
    """
    groups = []
    for p in _scope(project):
        try:
            idx = _open(p)
        except FileNotFoundError:
            groups.append({"project": p.get("name"), "documents": []})
            continue
        try:
            docs = idx.list_documents()
        finally:
            idx.close()
        groups.append({
            "project": p.get("name"),
            "documents": [
                {"doc_uid": d["doc_uid"], "title": d.get("title"),
                 "file": d.get("sanitized_md_path"),
                 "redaction_mode": d.get("redaction_mode"),
                 "char_count": d.get("char_count")}
                for d in docs
            ],
        })
    return {"projects": groups}


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()
