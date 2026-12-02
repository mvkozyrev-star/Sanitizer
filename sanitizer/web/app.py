"""FastAPI application: the local desktop UI for Sanitizer (project-aware)."""
from __future__ import annotations

import json
import shutil
import threading
import uuid
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from ..config import get_config
from ..convert.ocr import ocr_engine_name, ocr_probe_errors
from ..pipeline import Pipeline
from ..projects import ProjectStore
from ..sanitize.entities import ENTITY_CATALOG

HERE = Path(__file__).resolve().parent
STATIC_DIR = HERE / "static"
TEMPLATES_DIR = HERE / "templates"


class JobManager:
    """Tracks background ingest jobs so the UI can poll live progress."""

    def __init__(self):
        self._jobs: dict[str, dict] = {}
        self._lock = threading.Lock()

    def create(self, filenames: list[str], project_id: str) -> str:
        job_id = uuid.uuid4().hex[:12]
        with self._lock:
            self._jobs[job_id] = {
                "job_id": job_id,
                "project_id": project_id,
                "total": len(filenames),
                "filenames": filenames,
                "current_index": 0,
                "current_file": filenames[0] if filenames else "",
                "stage": "Queued",
                "file_pct": 0.0,
                "overall_pct": 0.0,
                "done": False,
                "reports": [],
                "errors": [],
            }
        return job_id

    def set_progress(self, job_id, index, filename, stage, file_frac):
        with self._lock:
            job = self._jobs.get(job_id)
            if not job:
                return
            total = max(1, job["total"])
            job["current_index"] = index
            job["current_file"] = filename
            job["stage"] = stage
            job["file_pct"] = round(file_frac * 100, 1)
            job["overall_pct"] = round((index + file_frac) / total * 100, 1)

    def add_report(self, job_id, report):
        with self._lock:
            job = self._jobs.get(job_id)
            if job:
                job["reports"].append(report)

    def add_error(self, job_id, filename, err):
        with self._lock:
            job = self._jobs.get(job_id)
            if job:
                job["errors"].append({"file": filename, "error": err})

    def get(self, job_id):
        with self._lock:
            job = self._jobs.get(job_id)
            return dict(job) if job else None

    def finish(self, job_id):
        with self._lock:
            job = self._jobs.get(job_id)
            if job:
                job["done"] = True
                job["stage"] = "Complete"
                job["overall_pct"] = 100.0
                job["file_pct"] = 100.0


def create_app() -> FastAPI:
    cfg = get_config()
    cfg.ensure_dirs()
    store = ProjectStore(cfg)
    jobs = JobManager()
    write_lock = threading.Lock()      # serialize mutating DB ops per process

    pipelines: dict[str, Pipeline] = {}
    plock = threading.Lock()
    slock = threading.Lock()

    app = FastAPI(title="Sanitizer", version="2.0.0")
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    def get_pipeline(pid: str):
        proj = store.get(pid)
        if not proj:
            raise HTTPException(404, f"unknown project '{pid}'")
        with plock:
            p = pipelines.get(proj.id)
            if p is None:
                p = Pipeline(cfg, project=proj)
                pipelines[proj.id] = p
            else:
                p.set_policy(proj.policy)   # pick up live policy edits
        return p, proj

    # ---- UI -----------------------------------------------------------
    @app.get("/", response_class=HTMLResponse)
    def home():
        # no-store so the WebView2 shell always re-fetches the page (and thus
        # the version-stamped CSS/JS) instead of serving a cached copy after
        # an update — otherwise a refresh can show stale UI.
        html = (TEMPLATES_DIR / "index.html").read_text(encoding="utf-8")
        return HTMLResponse(html, headers={"Cache-Control": "no-store, max-age=0"})

    # ---- global info --------------------------------------------------
    @app.get("/api/updates")
    def api_updates():
        """Check the Microsoft Store for a newer published Sanitizer.

        User-initiated only. Contacts the public Store catalog with the app's
        Store product id - never any document data. Portable/dev builds (no
        store id stamped at packaging time) report the check as unavailable.
        """
        import json as _json
        import re as _re
        import urllib.request

        from ..config import ROOT

        def _read(name):
            p = ROOT / name
            try:
                return p.read_text(encoding="utf-8").strip()
            except Exception:  # noqa: BLE001
                return ""

        installed = _read("app-version.txt") or "dev"
        store_id = _read("store-id.txt")
        if not store_id:
            return {"configured": False, "installed": installed,
                    "detail": "Store update checks activate once the app is "
                              "published (the Store product id is stamped "
                              "into release builds)."}

        def _vt(v):
            try:
                return tuple(int(x) for x in v.split("."))
            except Exception:  # noqa: BLE001
                return (0,)

        latest = None
        try:
            url = ("https://displaycatalog.mp.microsoft.com/v7.0/products"
                   f"?bigIds={store_id}&market=US&languages=en-US")
            req = urllib.request.Request(url, headers={"MS-CV": "sanitizer"})
            with urllib.request.urlopen(req, timeout=8) as r:
                data = _json.load(r)
            versions = []
            for m in _re.finditer(r'"PackageFullName"\s*:\s*"[^"]*?_'
                                  r'(\d+\.\d+\.\d+\.\d+)_',
                                  _json.dumps(data)):
                versions.append(m.group(1))
            if versions:
                latest = max(versions, key=_vt)
        except Exception as e:  # noqa: BLE001
            return {"configured": True, "installed": installed,
                    "error": f"Could not reach the Microsoft Store "
                             f"({type(e).__name__}). Check your connection "
                             f"and try again."}

        if latest is None:
            return {"configured": True, "installed": installed,
                    "error": "The Store listing did not report a package "
                             "version - try again later."}
        return {"configured": True, "installed": installed, "latest": latest,
                "update_available": _vt(latest) > _vt(installed)}

    @app.post("/api/updates/open-store")
    def api_open_store():
        """Open this app's Microsoft Store page, where Update installs."""
        import os as _os

        from ..config import ROOT
        store_id = ""
        try:
            store_id = (ROOT / "store-id.txt").read_text(
                encoding="utf-8").strip()
        except Exception:  # noqa: BLE001
            pass
        if not store_id or _os.name != "nt":
            raise HTTPException(400, "Store page unavailable in this build.")
        _os.startfile(f"ms-windows-store://pdp/?ProductId={store_id}")  # noqa: S606
        return {"ok": True}

    @app.get("/api/version")
    def api_version():
        """Identity check for the desktop shell: which install is this server
        from? (Prevents a window from adopting a stale/foreign server.)"""
        import os as _os
        from ..config import HOME, IS_PACKAGED, ROOT
        return {"stamp": _os.environ.get("SANITIZER_STAMP", ""),
                "app_root": str(ROOT), "home": str(HOME),
                "packaged": IS_PACKAGED}

    @app.get("/api/config")
    def api_config():
        from ..config import ROOT
        from ..sanitize.analyzer import installed_models

        def _read_root(name):
            try:
                return (ROOT / name).read_text(encoding="utf-8").strip()
            except Exception:  # noqa: BLE001
                return ""

        rc = cfg.redaction
        return {
            "score_threshold": rc.get("score_threshold"),
            "analyzer_engine": Pipeline(cfg).analyzer_engine
            if not pipelines else next(iter(pipelines.values())).analyzer_engine,
            "ocr_engine": ocr_engine_name(),
            "ocr_errors": ocr_probe_errors(),
            "models": installed_models(),
            # "Personal" (free installer) / "Business" (Microsoft Store);
            # stamped into release payloads by build.ps1. Empty in dev builds.
            "edition": _read_root("edition.txt"),
        }

    _picker_lock = threading.Lock()

    # tkinter must own a main thread, but uvicorn runs these handlers on worker
    # threads where tk.Tk() silently fails or hangs — which is why the in-process
    # dialogs never appeared. Run the dialog in a short-lived CHILD process that
    # has its own main thread; capture the chosen path(s) from stdout.
    def _run_picker(kind: str) -> str:
        import subprocess
        import sys
        if kind == "folder":
            code = (
                "import tkinter as tk, sys\n"
                "from tkinter import filedialog\n"
                "r = tk.Tk(); r.withdraw(); r.attributes('-topmost', True)\n"
                "p = filedialog.askdirectory("
                "title='Choose a folder for this project')\n"
                "r.destroy(); sys.stdout.write(p or '')\n")
        else:
            code = (
                "import tkinter as tk, sys, json\n"
                "from tkinter import filedialog\n"
                "r = tk.Tk(); r.withdraw(); r.attributes('-topmost', True)\n"
                "ps = filedialog.askopenfilenames("
                "title='Choose documents to sanitize')\n"
                "r.destroy(); sys.stdout.write(json.dumps(list(ps or [])))\n")
        out = subprocess.run([sys.executable, "-c", code],
                             capture_output=True, text=True, timeout=600)
        if out.returncode != 0:
            raise RuntimeError((out.stderr or "").strip()[:300]
                               or f"picker exited {out.returncode}")
        return out.stdout.strip()

    @app.post("/api/pick-folder")
    def pick_folder():
        """Open the native OS folder-picker dialog (server runs locally)."""
        if not _picker_lock.acquire(blocking=False):
            raise HTTPException(409, "a folder picker is already open")
        try:
            path = _run_picker("folder")
            return {"path": path or None}
        except Exception as e:  # noqa: BLE001
            raise HTTPException(
                500, f"folder picker unavailable ({e}); type the path instead")
        finally:
            _picker_lock.release()

    @app.post("/api/pick-files")
    def pick_files():
        """Native OS file-picker (server runs locally) — returns FULL paths,
        which drag-and-drop can't provide."""
        if not _picker_lock.acquire(blocking=False):
            raise HTTPException(409, "a picker is already open")
        try:
            out = _run_picker("files")
            return {"paths": json.loads(out) if out else []}
        except Exception as e:  # noqa: BLE001
            raise HTTPException(
                500, f"file picker unavailable ({e}); drag files instead")
        finally:
            _picker_lock.release()

    @app.get("/api/entities")
    def api_entities():
        return {"catalog": ENTITY_CATALOG}

    # ---- app settings (appearance is client-side; these persist) ------
    from ..config import HOME as _HOME
    _settings_file = _HOME / "settings.json"

    def _load_settings() -> dict:
        try:
            return json.loads(_settings_file.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            return {}

    def _save_settings(data: dict) -> None:
        _settings_file.parent.mkdir(parents=True, exist_ok=True)
        _settings_file.write_text(json.dumps(data, indent=2), encoding="utf-8")

    def _default_docs_root() -> Path:
        docs = Path.home() / "Documents"
        base = docs if docs.is_dir() else Path.home()
        return base / "Sanitized"

    def _safe_folder_name(name: str) -> str:
        import re as _re
        s = _re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", (name or "")).strip()
        return s.rstrip(". ")[:120]

    @app.get("/api/settings")
    def get_settings():
        from ..projects import default_policy as _dp
        st = _load_settings()
        return {
            "default_data_root": st.get("default_data_root")
            or str(_default_docs_root()),
            "default_data_root_is_custom": bool(st.get("default_data_root")),
            "default_policy": st.get("default_policy") or _dp(cfg),
            "update_mode": st.get("update_mode") or "notify",
            "ocr_engine": st.get("ocr_engine") or "auto",
            "ocr_preprocess": st.get("ocr_preprocess", True),
        }

    @app.put("/api/settings")
    def put_settings(payload: dict):
        st = _load_settings()
        if "default_data_root" in payload:
            v = str(payload.get("default_data_root") or "").strip()
            if v:
                st["default_data_root"] = v
            else:
                st.pop("default_data_root", None)
        if isinstance(payload.get("default_policy"), dict):
            st["default_policy"] = payload["default_policy"]
        if payload.get("update_mode") in ("auto", "notify", "manual"):
            st["update_mode"] = payload["update_mode"]
        if payload.get("ocr_engine") in ("auto", "tesseract", "rapidocr"):
            st["ocr_engine"] = payload["ocr_engine"]
        if "ocr_preprocess" in payload:
            st["ocr_preprocess"] = bool(payload["ocr_preprocess"])
        _save_settings(st)
        _apply_ocr_settings(st)
        return {"ok": True}

    def _apply_ocr_settings(st: dict | None = None) -> None:
        st = st if st is not None else _load_settings()
        try:
            from ..convert.ocr import configure_ocr
            configure_ocr(engine=st.get("ocr_engine") or "auto",
                          preprocess=st.get("ocr_preprocess", True))
        except Exception:  # noqa: BLE001
            pass

    # apply saved OCR preferences at startup
    _apply_ocr_settings()

    # ---- projects -----------------------------------------------------
    @app.get("/api/projects")
    def list_projects():
        return {"projects": [p.to_dict() for p in store.list()]}

    @app.post("/api/projects")
    def create_project(payload: dict):
        name = payload.get("name", "")
        data_dir = payload.get("data_dir")
        policy = payload.get("policy")
        # No folder chosen → default to <Documents>\Sanitized\<Project Name>
        # (or the folder set in Settings). Created now so its path is always
        # real for the Connect prompt and processing.
        if not (data_dir and str(data_dir).strip()):
            st = _load_settings()
            base = st.get("default_data_root") or str(_default_docs_root())
            data_dir = str(Path(base) / (_safe_folder_name(name) or "project"))
        if not policy:
            policy = _load_settings().get("default_policy") or None
        try:
            p = store.create(name, data_dir, policy)
        except ValueError as e:
            raise HTTPException(400, str(e))
        except OSError as e:
            raise HTTPException(400, f"Cannot create project folder: {e}")
        try:
            write_workspace_connect(p)   # drop CONNECT.md so any agent can read it
        except Exception:  # noqa: BLE001
            pass
        return p.to_dict()

    @app.get("/api/projects/{pid}")
    def get_project(pid: str):
        p = store.get(pid)
        if not p:
            raise HTTPException(404, "unknown project")
        return p.to_dict()

    @app.put("/api/projects/{pid}")
    def update_project(pid: str, payload: dict):
        p = store.update(pid, payload.get("name"), payload.get("policy"))
        if not p:
            raise HTTPException(404, "unknown project")
        return p.to_dict()

    @app.delete("/api/projects/{pid}")
    def delete_project(pid: str, purge: bool = Query(False)):
        proj = store.get(pid)
        if not proj:
            raise HTTPException(404, "unknown project")
        if pid == "default":
            raise HTTPException(400, "The Default project can't be deleted")
        # close open handles FIRST (Windows won't delete open sqlite files)
        with plock:
            pl = pipelines.pop(pid, None)
        if pl:
            pl.close()
        errors = []
        if purge:
            # workspace: remove only Sanitizer-created artifacts — the folder
            # itself may belong to the user and contain other files
            for name in ("sanitized", "index.db", "index.db-wal",
                         "index.db-shm", "MANIFEST.md", ".mcp.json"):
                p = Path(proj.data_dir) / name
                try:
                    if p.is_dir():
                        shutil.rmtree(p)
                    else:
                        p.unlink(missing_ok=True)
                except Exception as e:  # noqa: BLE001
                    errors.append(f"{name}: {e}")
            try:
                Path(proj.data_dir).rmdir()   # only if now empty
            except OSError:
                pass
            # private storage: originals, staging, vault — all of it
            try:
                shutil.rmtree(proj.private_root, ignore_errors=True)
            except Exception as e:  # noqa: BLE001
                errors.append(f"private: {e}")
        store.delete(pid)
        return {"deleted": pid, "purged": purge, "errors": errors}

    @app.get("/api/projects/{pid}/stats")
    def project_stats(pid: str):
        pipeline, proj = get_pipeline(pid)
        s = pipeline.stats()
        s["project"] = proj.name
        return s

    # ---- staged ingest (durable, per project) -------------------------
    # Staged files live under <project>/staging/<stage_id>/<original name>
    # with optional per-file overrides in .policy.json — so the "Ready to
    # process" list survives project switches and app restarts.
    POLICY_FILE = ".policy.json"

    def _staging_dir(proj) -> Path:
        return proj.staging_dir      # private storage, outside the workspace

    def _staged_entry(d: Path) -> dict | None:
        if not d.is_dir():
            return None
        files = [f for f in d.iterdir()
                 if f.is_file() and f.name != POLICY_FILE]
        if not files:
            return None
        f = files[0]
        item = {"stage_id": d.name, "filename": f.name,
                "size": f.stat().st_size, "path": str(f)}
        pol = d / POLICY_FILE
        if pol.exists():
            try:
                overrides = json.loads(pol.read_text(encoding="utf-8"))
                for k in ("entities", "model", "source_path"):
                    if overrides.get(k):
                        item[k] = overrides[k]
            except Exception:  # noqa: BLE001
                pass
        return item

    @app.get("/api/projects/{pid}/stage")
    def list_staged(pid: str):
        _pipeline, proj = get_pipeline(pid)
        sdir = _staging_dir(proj)
        out = []
        if sdir.exists():
            entries = sorted(sdir.iterdir(), key=lambda p: p.stat().st_mtime)
            for d in entries:
                item = _staged_entry(d)
                if item:
                    item.pop("path", None)
                    out.append(item)
        return {"staged": out}

    @app.post("/api/projects/{pid}/stage")
    async def stage_files(pid: str, files: list[UploadFile] = File(...)):
        _pipeline, proj = get_pipeline(pid)
        sdir = _staging_dir(proj)
        out = []
        with slock:
            for uf in files:
                name = Path(uf.filename).name
                sid = uuid.uuid4().hex[:12]
                sub = sdir / sid
                sub.mkdir(parents=True, exist_ok=True)
                dest = sub / name
                with open(dest, "wb") as fh:
                    shutil.copyfileobj(uf.file, fh)
                out.append({"stage_id": sid, "filename": name,
                            "size": dest.stat().st_size})
        return {"staged": out}

    @app.post("/api/projects/{pid}/stage-paths")
    def stage_paths(pid: str, payload: dict):
        """Stage files by their FULL disk paths (from the native picker),
        remembering where each came from."""
        _pipeline, proj = get_pipeline(pid)
        sdir = _staging_dir(proj)
        out, errors = [], []
        with slock:
            for raw in payload.get("paths") or []:
                src = Path(str(raw))
                if not src.is_file():
                    errors.append(f"{raw}: not found")
                    continue
                sid = uuid.uuid4().hex[:12]
                sub = sdir / sid
                try:
                    sub.mkdir(parents=True, exist_ok=True)
                    dest = sub / src.name
                    shutil.copy2(src, dest)
                    (sub / POLICY_FILE).write_text(
                        json.dumps({"source_path": str(src)}),
                        encoding="utf-8")
                    out.append({"stage_id": sid, "filename": src.name,
                                "size": dest.stat().st_size,
                                "source_path": str(src)})
                except Exception as e:  # noqa: BLE001
                    errors.append(f"{raw}: {e}")
                    shutil.rmtree(sub, ignore_errors=True)
        return {"staged": out, "errors": errors}

    @app.put("/api/projects/{pid}/stage/{sid}")
    def set_staged_policy(pid: str, sid: str, payload: dict):
        """Persist (or clear) per-file overrides for a staged file."""
        _pipeline, proj = get_pipeline(pid)
        d = _staging_dir(proj) / sid
        if not _staged_entry(d):
            raise HTTPException(404, "unknown staged file")
        overrides = {k: payload[k] for k in ("entities", "model")
                     if payload.get(k)}
        pol = d / POLICY_FILE
        with slock:
            # preserve the recorded source location across override edits
            existing = {}
            if pol.exists():
                try:
                    existing = json.loads(pol.read_text(encoding="utf-8"))
                except Exception:  # noqa: BLE001
                    existing = {}
            merged = {k: v for k, v in existing.items() if k == "source_path"}
            merged.update(overrides)
            if merged:
                pol.write_text(json.dumps(merged), encoding="utf-8")
            elif pol.exists():
                pol.unlink()
        return {"stage_id": sid, **overrides}

    @app.delete("/api/projects/{pid}/stage/{sid}")
    def unstage(pid: str, sid: str):
        _pipeline, proj = get_pipeline(pid)
        d = _staging_dir(proj) / sid
        with slock:
            shutil.rmtree(d, ignore_errors=True)
        return {"removed": sid}

    @app.post("/api/projects/{pid}/preview/{sid}")
    def preview_staged(pid: str, sid: str, payload: dict | None = None):
        """Dry-run redaction for one staged file: returns what WOULD be
        redacted (counts + sample matches) without writing to the index. Lets
        the user catch a bad run before it corrupts the workspace."""
        pipeline, proj = get_pipeline(pid)
        if "/" in sid or "\\" in sid or ".." in sid:
            raise HTTPException(400, "bad stage id")
        st = _staged_entry(_staging_dir(proj) / sid)
        if not st:
            raise HTTPException(404, "unknown staged file")
        payload = payload or {}
        entities = payload.get("entities") or st.get("entities")
        model = payload.get("model") or st.get("model")
        try:
            result = pipeline.preview_redactions(
                Path(st["path"]), entities=entities, model=model)
        except Exception as e:  # noqa: BLE001
            raise HTTPException(500, f"preview failed: {e}")
        return {"stage_id": sid, "filename": st["filename"], **result}

    def _run_job(job_id: str, items: list[dict], mode, pipeline: Pipeline):
        try:
            for idx, it in enumerate(items):
                fname = it["filename"]
                jobs.set_progress(job_id, idx, fname, "Starting", 0.0)

                def _cb(stage, frac, _i=idx, _f=fname):
                    jobs.set_progress(job_id, _i, _f, stage, frac)

                try:
                    with write_lock:
                        rep = pipeline.ingest(
                            it["path"], mode=mode,
                            entities=it.get("entities"),
                            model=it.get("model"),
                            source_path=it.get("source_path"),
                            on_progress=_cb,
                        )
                    jobs.add_report(job_id, rep.to_dict())
                    jobs.set_progress(job_id, idx, fname, "Done", 1.0)
                    # remove the staged copy (whole <staging>/<sid> dir) only
                    # once the file is safely processed; a failed file stays
                    # under "Ready to process" so it can be retried
                    shutil.rmtree(Path(it["path"]).parent, ignore_errors=True)
                except Exception as e:  # noqa: BLE001
                    jobs.add_error(job_id, fname, str(e))
                    jobs.set_progress(job_id, idx, fname, "Failed", 1.0)
        finally:
            jobs.finish(job_id)

    @app.post("/api/projects/{pid}/process")
    def process_staged(pid: str, payload: dict):
        pipeline, proj = get_pipeline(pid)
        mode = payload.get("mode") or proj.policy.get("default_mode")
        if mode not in ("reversible", "destructive"):
            raise HTTPException(400, "mode must be 'reversible' or 'destructive'")

        req_items = payload.get("items") or []
        items = []
        sdir = _staging_dir(proj)
        with slock:
            for ri in req_items:
                sid = str(ri.get("stage_id") or "")
                if not sid or "/" in sid or "\\" in sid or ".." in sid:
                    continue
                st = _staged_entry(sdir / sid)
                if not st:
                    continue
                items.append({
                    "path": Path(st["path"]),
                    "filename": st["filename"],
                    # request overrides win; else the persisted .policy.json
                    "entities": (ri["entities"] if ri.get("entities") is not None
                                 else st.get("entities")),
                    "model": ri.get("model") or st.get("model"),
                    "source_path": st.get("source_path"),
                })
        if not items:
            raise HTTPException(400, "no valid staged files to process")

        job_id = jobs.create([i["filename"] for i in items], pid)
        threading.Thread(target=_run_job,
                         args=(job_id, items, mode, pipeline),
                         daemon=True).start()
        return {"job_id": job_id, "total": len(items)}

    @app.get("/api/ingest/status/{job_id}")
    def ingest_status(job_id: str):
        job = jobs.get(job_id)
        if not job:
            raise HTTPException(404, "unknown job")
        return job

    @app.get("/api/projects/{pid}/ingested")
    def project_ingested(pid: str):
        """Previously ingested files; entries whose source file vanished from
        its original location are pruned automatically."""
        pipeline, _ = get_pipeline(pid)
        return {"files": list(reversed(pipeline.source_entries()))}

    # ---- documents / search / unredact (project-scoped) ---------------
    @app.get("/api/projects/{pid}/documents")
    def project_documents(pid: str):
        pipeline, _ = get_pipeline(pid)
        return {"documents": pipeline.list_documents()}

    @app.get("/api/projects/{pid}/documents/{doc_uid}")
    def project_document(pid: str, doc_uid: str):
        pipeline, _ = get_pipeline(pid)
        doc = pipeline.get_document(doc_uid, include_content=True)
        if not doc:
            raise HTTPException(404, "document not found")
        return doc

    @app.delete("/api/projects/{pid}/documents/{doc_uid}")
    def project_delete_doc(pid: str, doc_uid: str,
                           keep_original: bool = Query(False)):
        """Delete a document. By default (Documents tab) the original is
        removed from the project entirely — raw copy, ingest-ledger entry,
        sanitized output and index rows. With keep_original=true (Sanitized
        tab) only the sanitized output + its index rows are removed, leaving
        the original attached so it can be re-sanitized."""
        pipeline, _ = get_pipeline(pid)
        with write_lock:
            if keep_original:
                ok = pipeline.delete_sanitized(doc_uid)
            else:
                ok = pipeline.delete_document(doc_uid)
        if not ok:
            raise HTTPException(404, "document not found")
        return {"deleted": doc_uid, "kept_original": keep_original}

    @app.post("/api/projects/{pid}/documents/{doc_uid}/restage")
    def restage_document(pid: str, doc_uid: str):
        """Re-queue an already-ingested document for processing using the raw
        copy Sanitizer kept at ingest time. Works for ANY file — including
        ones added by drag-drop/browse that never had a disk path — so a doc
        can always be re-sanitized without re-adding it."""
        pipeline, proj = get_pipeline(pid)
        raw_doc_dir = pipeline.raw_dir / doc_uid
        src = None
        if raw_doc_dir.is_dir():
            for p in sorted(raw_doc_dir.iterdir()):
                if p.is_file():
                    src = p
                    break
        if src is None:
            raise HTTPException(
                404, "No stored copy of the original — please re-add the file.")
        sdir = _staging_dir(proj)
        with slock:
            sid = uuid.uuid4().hex[:12]
            sub = sdir / sid
            sub.mkdir(parents=True, exist_ok=True)
            dest = sub / src.name
            shutil.copy2(src, dest)
            (sub / POLICY_FILE).write_text(
                json.dumps({"source_path": ""}), encoding="utf-8")
        return {"staged": [{"stage_id": sid, "filename": src.name,
                            "size": dest.stat().st_size}]}

    @app.post("/api/projects/{pid}/reprocess")
    def reprocess_documents(pid: str, payload: dict):
        """Re-run stored originals with the project's current policy.
        payload: {"doc_uids": [...]} for specific documents, or
        {"outdated": true} for every document not known to match the
        current policy."""
        pipeline, proj = get_pipeline(pid)
        mode = proj.policy.get("default_mode") or "reversible"
        allowed = set(pipeline.reprocess_candidates(only_outdated=False))
        if payload.get("doc_uids"):
            uids = [u for u in payload["doc_uids"] if u in allowed]
        else:
            uids = pipeline.reprocess_candidates(only_outdated=True)
        items = []
        for uid in uids:
            try:
                st = restage_document(pid, uid)["staged"][0]
            except HTTPException:
                continue
            entry = _staged_entry(_staging_dir(proj) / st["stage_id"])
            if entry:
                items.append({"path": Path(entry["path"]),
                              "filename": entry["filename"],
                              "entities": None, "model": None,
                              "source_path": entry.get("source_path")})
        if not items:
            raise HTTPException(400, "nothing to reprocess")
        job_id = jobs.create([i["filename"] for i in items], pid)
        threading.Thread(target=_run_job,
                         args=(job_id, items, mode, pipeline),
                         daemon=True).start()
        return {"job_id": job_id, "total": len(items)}

    @app.get("/api/projects/{pid}/search")
    def project_search(pid: str, q: str = Query(...),
                       limit: int = Query(10, ge=1, le=100)):
        pipeline, _ = get_pipeline(pid)
        hits = pipeline.search(q, limit)
        return {"query": q, "hits": [h.__dict__ for h in hits]}

    # ---- semantic search ----------------------------------------------
    sem_jobs: dict[str, dict] = {}

    @app.get("/api/projects/{pid}/semantic-search")
    def project_semantic_search(pid: str, q: str = Query(...),
                                limit: int = Query(10, ge=1, le=50)):
        pipeline, _ = get_pipeline(pid)
        from ..semantic import available
        if not available():
            raise HTTPException(
                409, "Semantic index isn't set up yet — click "
                     "'Build semantic index' first.")
        try:
            return {"query": q, "hits": pipeline.semantic_search(q, limit)}
        except Exception as e:  # noqa: BLE001
            raise HTTPException(500, f"semantic search failed: {e}")

    @app.post("/api/projects/{pid}/semantic-index")
    def project_semantic_build(pid: str):
        pipeline, _ = get_pipeline(pid)
        st = sem_jobs.setdefault(pid, {})
        if st.get("running"):
            return {"started": False}
        st.update({"running": True, "phase": "starting",
                   "done": 0, "total": 0, "error": ""})

        def run():
            try:
                from .. import semantic
                eng = semantic.status()
                if not (eng["tokenizers"] and eng["onnxruntime"]):
                    raise RuntimeError(
                        "embedding engine components missing "
                        "(tokenizers/onnxruntime)")
                if not eng["model_downloaded"]:
                    st["phase"] = "downloading model (~35 MB, one time)"
                    semantic.download_model(
                        lambda name, d, t: st.update(done=d, total=t))
                st.update(phase="embedding", done=0, total=0)
                with write_lock:
                    res = pipeline.semantic_backfill(
                        progress_cb=lambda d, t: st.update(done=d, total=t))
                st.update(phase="done", **res)
            except Exception as e:  # noqa: BLE001
                st.update(error=str(e), phase="failed")
            finally:
                st["running"] = False

        threading.Thread(target=run, daemon=True).start()
        return {"started": True}

    @app.get("/api/projects/{pid}/semantic-index/status")
    def project_semantic_status(pid: str):
        pipeline, _ = get_pipeline(pid)
        from ..semantic import status as sem_status
        return {"engine": sem_status(),
                "vectors": pipeline._index.vector_stats(),
                "job": sem_jobs.get(pid, {})}

    @app.post("/api/projects/{pid}/unredact")
    def project_unredact(pid: str, payload: dict):
        pipeline, _ = get_pipeline(pid)
        text = payload.get("text", "")
        if not text:
            return {"text": ""}
        try:
            return {"text": pipeline.unredact(text)}
        except Exception as e:  # noqa: BLE001
            raise HTTPException(400, f"un-redaction failed: {e}")

    @app.get("/api/projects/{pid}/file")
    def project_file(pid: str, path: str = Query(...)):
        """Serve a sanitized artifact (image) from the project's data dir."""
        _pipeline, proj = get_pipeline(pid)
        base = proj.sanitized_dir.resolve()
        target = (Path(proj.data_dir) / path).resolve()
        if not str(target).startswith(str(base)) or not target.is_file():
            raise HTTPException(404, "not found")
        return FileResponse(str(target))

    # ---- project folder is self-describing (CONNECT.md) ---------------
    from ..register import write_workspace_connect  # noqa: F401

    # ---- open a project's folder in the OS file explorer --------------
    @app.post("/api/projects/{pid}/open-folder")
    def open_folder(pid: str):
        import os as _os
        import subprocess as _sub
        import sys as _sys
        proj = store.get(pid)
        if not proj:
            raise HTTPException(404, "unknown project")
        path = str(proj.data_dir)
        try:
            if _os.name == "nt":
                _os.startfile(path)  # noqa: S606
            elif _sys.platform == "darwin":
                _sub.Popen(["open", path])
            else:
                _sub.Popen(["xdg-open", path])
        except Exception as e:  # noqa: BLE001
            raise HTTPException(
                400, f"Could not open the folder ({type(e).__name__}).")
        return {"ok": True, "path": path}

    @app.get("/api/health")
    def health():
        return JSONResponse({"ok": True})

    return app


app = create_app()
