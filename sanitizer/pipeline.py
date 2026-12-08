"""End-to-end ingestion pipeline (project-aware).

    source file
        -> convert to raw markdown + extract images        (convert/)
        -> OCR drawing/image text, appended to markdown    (convert/ocr.py)
        -> redact text (destructive | reversible)          (sanitize/)
        -> optionally scrub extracted image files          (sanitize/)
        -> write sanitized markdown to disk
        -> chunk + index for FTS search                    (index/)

Because OCR text is appended BEFORE redaction, anything readable inside
drawings (names, phone numbers on title blocks, ...) is sanitized exactly like
body text and lands in the searchable index in redacted form.

RAW artifacts (originals, extracted images, the vault) stay under the
project's data dir and NEVER enter the search index, so anything an LLM can
reach through the index or MCP server is sanitized by construction.
"""
from __future__ import annotations

import hashlib
import json
import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path

from .config import Config, get_config
from .convert import convert_document
from .convert.converter import _strip_page_markers
from .convert.ocr import get_ocr
from .index import Index
from .index.chunker import chunk_markdown
from .sanitize import build_analyzer, redact_text
from .sanitize.image_redactor import redact_image
from .sanitize.vault import Vault


def _slug(name: str) -> str:
    s = re.sub(r"[^a-zA-Z0-9]+", "-", name).strip("-").lower()
    return s or "doc"


def _tesseract_available() -> bool:
    """True only if the Tesseract OCR binary is actually runnable."""
    if shutil.which("tesseract"):
        return True
    try:
        import pytesseract
        pytesseract.get_tesseract_version()
        return True
    except Exception:  # noqa: BLE001
        return False


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(65536), b""):
            h.update(block)
    return h.hexdigest()


class UnreadableDocument(RuntimeError):
    """The document's content could not be read, so it cannot be vouched for
    as sanitized. Ingest stops instead of indexing an unchecked document."""


@dataclass
class IngestReport:
    doc_uid: str
    title: str
    source_name: str
    mode: str
    sanitized_md_path: str
    char_count: int
    chunk_count: int
    entity_counts: dict = field(default_factory=dict)
    images: list = field(default_factory=list)
    images_extracted: int = 0
    images_redacted: int = 0
    ocr_engine: str = ""
    ocr_images_read: int = 0
    ocr_chars: int = 0
    encoding: str = "utf-8"
    artifacts: list = field(default_factory=list)
    warnings: list = field(default_factory=list)
    analyzer_engine: str = ""

    def to_dict(self) -> dict:
        return {
            "doc_uid": self.doc_uid,
            "title": self.title,
            "source_name": self.source_name,
            "mode": self.mode,
            "sanitized_md_path": self.sanitized_md_path,
            "char_count": self.char_count,
            "chunk_count": self.chunk_count,
            "entity_counts": self.entity_counts,
            "images": self.images,
            "images_extracted": self.images_extracted,
            "images_redacted": self.images_redacted,
            "ocr_engine": self.ocr_engine,
            "ocr_images_read": self.ocr_images_read,
            "ocr_chars": self.ocr_chars,
            "encoding": self.encoding,
            "artifacts": self.artifacts,
            "warnings": self.warnings,
            "analyzer_engine": self.analyzer_engine,
        }


_FP_KEYS = ("custom_terms", "ignore_terms", "preserve_engineering",
            "ocr_images", "redact_images", "anonymize_filenames")


def policy_fingerprint(policy: dict, mode: str | None = None,
                       full: bool = True) -> str:
    """Short hash of the settings that decide what a sanitized copy looks
    like. With full=False the entity list and model are left out — used for
    files processed with their own per-file choice of those two."""
    import hashlib
    pol = policy or {}
    data = {k: (sorted(pol.get(k) or []) if k.endswith("_terms")
                else pol.get(k)) for k in _FP_KEYS}
    data["preserve_engineering"] = pol.get("preserve_engineering", True)
    data["mode"] = mode or pol.get("default_mode", "reversible")
    if full:
        data["entities"] = sorted(pol.get("entities") or [])
        data["model"] = pol.get("spacy_model") or "auto"
    blob = json.dumps(data, sort_keys=True, default=str)
    return hashlib.sha1(blob.encode("utf-8")).hexdigest()[:16]


class Pipeline:
    """One Pipeline per project. If no project is given, paths and policy come
    from the global config (the "default" project uses exactly those paths, so
    pre-project data stays visible)."""

    def __init__(self, config: Config | None = None, project=None):
        self.cfg = config or get_config()
        self.project = project
        rc = self.cfg.redaction

        if project is not None:
            project.ensure_dirs()
            self.data_root = Path(project.data_dir)
            self.raw_dir = project.raw_dir
            self.sanitized_dir = project.sanitized_dir
            self.index_db_path = project.index_db
            self.vault_db_path = project.vault_db
            self.vault_key_path = project.vault_key
            self.policy = dict(project.policy)
        else:
            self.cfg.ensure_dirs()
            from .projects import PRIVATE_HOME
            priv = PRIVATE_HOME / "default"
            self.data_root = self.cfg.data_dir
            self.raw_dir = priv / "raw"
            self.sanitized_dir = self.cfg.sanitized_dir
            self.index_db_path = self.cfg.index_db
            self.vault_db_path = priv / "vault.db"
            self.vault_key_path = priv / "vault.key"
            self.raw_dir.mkdir(parents=True, exist_ok=True)
            self.policy = {
                "default_mode": rc.get("default_mode", "reversible"),
                "entities": list(rc.get("entities", [])),
                "ocr_images": True,
                "redact_images": bool(rc.get("redact_images", False)),
            }

        self._index = self._open_index()
        self._vault: Vault | None = None
        try:
            self.sync_with_disk()
        except Exception:  # noqa: BLE001 - never block startup on this
            pass

    def _resolve_model(self, model: str | None = None) -> str | None:
        """Per-file override > project policy > global config > auto."""
        rc = self.cfg.redaction
        m = model or self.policy.get("spacy_model") or rc.get("spacy_model")
        return None if m in (None, "", "auto") else m

    def _get_analyzer(self, model: str | None = None):
        from .sanitize.analyzer import get_analyzer
        return get_analyzer(self.cfg.redaction.get("language", "en"),
                            self._resolve_model(model))

    @property
    def analyzer_engine(self) -> str:
        return getattr(self._get_analyzer(), "engine_name", "unknown")

    def reprocess_candidates(self, only_outdated: bool = True) -> list[str]:
        """Documents that can be re-run from the stored original; by default
        only those whose sanitized copy is not known to match the current
        project policy."""
        return [e["doc_uid"] for e in self.source_entries()
                if e.get("can_reprocess") and e.get("doc_uid")
                and (not only_outdated or e.get("outdated") is not False
                     or not e.get("has_sanitized"))]

    def set_policy(self, policy: dict) -> None:
        self.policy = dict(policy)

    def _get_vault(self) -> Vault:
        if self._vault is None:
            self._vault = Vault(self.vault_db_path, self.vault_key_path)
        return self._vault

    # ------------------------------------------------------------------
    def ingest(self, source: Path, mode: str | None = None,
               entities: list[str] | None = None,
               ocr: bool | None = None,
               scrub_images: bool | None = None,
               model: str | None = None,
               source_path: str | None = None,
               on_progress=None) -> IngestReport:
        """Ingest one file.

        mode/entities/ocr/scrub_images/model default to the project policy;
        pass explicit values to override per file.
        """
        source = Path(source)
        rc = self.cfg.redaction
        pol = self.policy
        analyzer = self._get_analyzer(model)
        mode = mode or pol.get("default_mode", "reversible")
        if mode not in ("reversible", "destructive"):
            raise ValueError(f"Unknown redaction mode: {mode}")
        custom = bool(model) or (
            entities is not None
            and set(entities) != set(pol.get("entities", [])))
        entities = list(entities) if entities is not None \
            else list(pol.get("entities", []))
        do_ocr = pol.get("ocr_images", True) if ocr is None else bool(ocr)
        do_scrub = pol.get("redact_images", False) if scrub_images is None \
            else bool(scrub_images)

        threshold = float(rc.get("score_threshold", 0.35))
        marker = rc.get("destructive_marker", "REDACTED")

        def emit(label, frac):
            if on_progress:
                try:
                    on_progress(label, max(0.0, min(1.0, frac)))
                except Exception:  # noqa: BLE001
                    pass

        sha = _sha256(source)
        vault = self._get_vault() if mode == "reversible" else None
        # Project memory: values already caught in this project's other
        # documents are removed here too, even where the detector alone
        # would miss them (a company named without its "LLC", a name in a
        # signature block). Reversible mode only — destructive mode keeps
        # no record of originals by design.
        known = []
        if vault is not None and pol.get("project_memory", True):
            try:
                known = vault.known_values()
            except Exception:  # noqa: BLE001
                known = []
        known_texts = sorted(_name_terms(
            _KnownSpan(t, v) for t, v in known))

        # Workspace naming: normally a recognizable slug of the filename;
        # with anonymize_filenames the artifacts are doc-<fingerprint> so the
        # AI-ready folder carries no trace of the original name at all.
        if pol.get("anonymize_filenames", False):
            base = f"doc-{sha[:12]}"
            doc_uid = base
        else:
            # File names routinely carry the very data being protected
            # ("Offer Letter - Jane Roe.pdf", "Claim 4455667788.pdf"), and
            # the name becomes a folder and file name inside the AI-visible
            # workspace — so it goes through the same detector first.
            base = _slug(self._safe_stem(source.stem, analyzer, entities,
                                         threshold, pol, known_texts))
            doc_uid = f"{base}-{sha[:8]}"

        raw_doc_dir = self.raw_dir / doc_uid
        raw_img_dir = raw_doc_dir / "images"
        san_doc_dir = self.sanitized_dir / doc_uid
        san_img_dir = san_doc_dir / "images"
        for d in (raw_doc_dir, raw_img_dir, san_doc_dir, san_img_dir):
            d.mkdir(parents=True, exist_ok=True)

        # keep a local copy of the original for provenance (never indexed)
        try:
            shutil.copy2(source, raw_doc_dir / source.name)
        except Exception:  # noqa: BLE001
            pass

        # 1) convert  (0.02 -> 0.12)
        emit("Reading & converting document", 0.02)

        def _conv_cb(done, total):
            if total:
                emit(f"Reading & converting — page {done}/{total}",
                     0.02 + 0.10 * (done / total))

        conv = convert_document(
            source, raw_img_dir, on_progress=_conv_cb,
            min_image_dim=int(rc.get("min_image_dimension", 64)),
            max_images=int(rc.get("max_images_per_doc", 200)),
        )
        warnings = list(conv.warnings)
        imgs = list(conv.images)
        images_extracted = len(imgs)
        emit("Converted to Markdown", 0.12)

        # 2) OCR drawing/image text into the document  (0.12 -> 0.40)
        markdown = conv.markdown
        ocr_engine = ""
        ocr_images_read = 0
        ocr_chars = 0
        ocr_poor: list[str] = []
        # True when every word of the document came from OCR (a scan or a
        # photo): then a zero-detection result needs a warning, see below.
        from .convert.converter import IMAGE_EXTS
        ocr_only = source.suffix.lower() in IMAGE_EXTS
        img_label = "page/image"
        if do_ocr and imgs:
            engine_name, _fn = get_ocr()
            if engine_name is None:
                warnings.append(
                    "OCR is enabled for this project but no OCR engine is "
                    "available (RapidOCR not installed, Tesseract not found) — "
                    "drawing/image text was NOT added to the index.")
            else:
                from .convert.ocr import assess_ocr_text, run_ocr
                ocr_engine = engine_name
                n = len(imgs)
                parts: list[str] = []
                for i, img in enumerate(imgs):
                    emit(f"Reading drawing text (OCR) — {i + 1}/{n}",
                         0.12 + 0.28 * (i / n))
                    text = run_ocr(img).strip()
                    problem = assess_ocr_text(text, img)
                    if problem:
                        ocr_poor.append(f"{img_label} {i + 1}: {problem}")
                    if text:
                        ocr_images_read += 1
                        ocr_chars += len(text)
                        # Heading numbers the drawing instead of echoing the
                        # image filename (which is derived from the SOURCE
                        # file name and would leak it into sanitized output).
                        parts.append(
                            f"## Text in drawing {i + 1} (OCR)\n\n{text}")
                if parts:
                    from .convert.converter import _looks_garbled
                    ocr_block = "\n\n".join(parts)
                    embedded = markdown.strip()
                    # A scanned PDF's pages ARE images, so OCR covers the whole
                    # document and the embedded text layer is just a second
                    # (usually worse) copy of the same thing — keeping both
                    # doubled the noise and the over-redaction. Detect a scan by
                    # length: when the OCR text is a large fraction of the
                    # embedded text, the images are the pages, so keep ONLY the
                    # OCR. For a digital PDF with a few diagrams the OCR text is
                    # a small fraction, so append it as drawing text instead.
                    scanned = (bool(embedded)
                               and len(ocr_block) >= 0.6 * len(embedded))
                    if embedded and (scanned or _looks_garbled(markdown)):
                        ocr_only = True
                        markdown = "# Document text (OCR)\n\n" + ocr_block
                        warnings.append(
                            "Scanned document: replaced the embedded text layer "
                            "with OCR text to avoid a duplicated, lower-quality "
                            "copy.")
                    else:
                        ocr_only = not embedded
                        markdown = (markdown
                                    + "\n\n# Drawing / image text (OCR)\n\n"
                                    + ocr_block)
            if ocr_poor:
                warnings.append(
                    f"Low-quality OCR on {len(ocr_poor)} of {n} "
                    f"page(s)/image(s) — sensitive data in them may NOT have "
                    f"been detected: " + "; ".join(ocr_poor[:20])
                    + ("; …" if len(ocr_poor) > 20 else "")
                    + ". Check them by eye, or rescan/photograph them "
                      "straight-on at higher resolution and process again.")
        emit("Drawing text read" if ocr_images_read else "OCR step done", 0.40)

        # Guard (fail closed): a document whose text could not be read must
        # never be published as a clean "0 PII" result — nothing in it was
        # actually checked. Stop this file with an explicit error instead of
        # writing an empty "sanitized" artifact into the AI-visible workspace.
        if len(_strip_page_markers(markdown)) < 16:
            self._discard_outputs(doc_uid)
            if imgs and not do_ocr:
                raise UnreadableDocument(
                    f"No readable text, and OCR is turned off for this "
                    f"project ({len(imgs)} page/image(s) found — this looks "
                    f"like a scan). Turn on OCR in the policy and process it "
                    f"again. Nothing was added to the workspace.")
            if imgs:
                raise UnreadableDocument(
                    f"No readable text could be extracted from "
                    f"{len(imgs)} page/image(s)"
                    + ("" if ocr_engine else
                       " because no OCR engine is available (install "
                       "Tesseract)")
                    + ". The document was NOT sanitized and nothing was "
                      "added to the workspace.")
            raise UnreadableDocument(
                "No text could be extracted from this document (empty, "
                "corrupt, or an unsupported format). Nothing was added to "
                "the workspace.")

        # 3) redact text  (0.40 -> 0.85)
        def _seg_cb(done, total):
            if total:
                emit(f"Removing sensitive data — segment {done}/{total}",
                     0.40 + 0.45 * (done / total))

        red = redact_text(
            markdown, analyzer,
            entities=entities, score_threshold=threshold,
            mode=mode, destructive_marker=marker, vault=vault,
            max_segment_chars=int(rc.get("max_segment_chars", 100000)),
            known_values=known,
            on_progress=_seg_cb,
            preserve_engineering=bool(pol.get("preserve_engineering", True)),
            custom_terms=pol.get("custom_terms") or [],
            ignore_terms=pol.get("ignore_terms") or [],
        )
        sanitized_md = red.text
        emit("Sensitive data removed", 0.85)

        # The file name was cleaned before the body was read. A client name
        # that the detector cannot see in "ACME_plant_2026_final" on its own
        # IS found in the body ("ACME Industries ... ACME"), so check the
        # name again against every value just removed from this document and
        # rename the workspace folder if anything in it matches.
        if not pol.get("anonymize_filenames", False):
            body_values = sorted(_name_terms(red.spans))
            new_base = _slug(self._safe_stem(
                source.stem, analyzer, entities, threshold, pol,
                known_texts + body_values))
            if new_base != base:
                new_uid = f"{new_base}-{sha[:8]}"
                new_raw = self.raw_dir / new_uid
                new_san = self.sanitized_dir / new_uid
                for old_d, new_d in ((raw_doc_dir, new_raw),
                                     (san_doc_dir, new_san)):
                    if new_d.exists():
                        shutil.rmtree(new_d, ignore_errors=True)
                    shutil.move(str(old_d), str(new_d))
                imgs = [new_raw / Path(i).relative_to(raw_doc_dir)
                        for i in imgs]
                self._index.delete_document(doc_uid)
                base, doc_uid = new_base, new_uid
                raw_doc_dir, raw_img_dir = new_raw, new_raw / "images"
                san_doc_dir, san_img_dir = new_san, new_san / "images"

        # A scan that comes back with nothing to redact is far more often an
        # OCR miss (a photo of a monitor, a skewed fax) than a clean page.
        # Never let that pass as "0 PII" without saying so.
        if ocr_only and not red.entity_counts:
            warnings.append(
                "No sensitive data was found, and all of this document's "
                "text came from OCR. On a scan or photo that usually means "
                "the text was not read well, not that the page is clean — "
                "check the original by eye before sharing it.")

        # The same file processed earlier under a different id (the naming
        # rule, the anonymize option or the project's known names changed):
        # replace it, don't duplicate. Done only now, once the source has
        # been copied and read — on a re-run the source IS the old copy.
        for old in self._ledger_load():
            if old.get("sha256") == sha and old.get("doc_uid") not in (
                    None, doc_uid):
                self.delete_document(old["doc_uid"])

        # Title must come from SANITIZED text (raw first lines may contain
        # PII); never fall back to the source file name.
        from .convert.converter import _guess_title
        title = _guess_title(sanitized_md, Path(base))

        # 4) optional local image scrubbing  (0.85 -> 0.95)
        from .sanitize.image_redactor import scrub_available
        image_records = []
        if do_scrub and images_extracted:
            can_scrub, _scrub_engine = scrub_available()
            if not can_scrub:
                warnings.append(
                    "Image scrubbing is on but no scrubbing engine is "
                    f"available — {images_extracted} image(s) were extracted "
                    "locally but not scrubbed.")
            else:
                n_img = len(imgs)
                for i, img in enumerate(imgs):
                    emit(f"Scrubbing images — {i + 1}/{n_img}",
                         0.85 + 0.10 * (i / max(1, n_img)))
                    # numbered, never the source-derived image file name
                    dst = san_img_dir / f"image-{i + 1:04d}.png"
                    res = redact_image(
                        img, dst, entities=entities,
                        score_threshold=threshold,
                        # boxes go over everything the TEXT pass removed
                        # (custom terms, project memory, propagated names),
                        # not only what the image detector finds by itself
                        deny_terms=sorted(
                            {sp.text for sp in red.spans if sp.text}
                            | set(pol.get("custom_terms") or [])))
                    if res.warning:
                        warnings.append(res.warning)
                    if not res.redacted:
                        # fail closed: an image that could not be scrubbed
                        # stays private; it never enters the workspace
                        continue
                    rel = res.output_path.relative_to(self.data_root).as_posix()
                    image_records.append({
                        "path": rel,
                        "redacted": res.redacted,
                        "entities": res.entities,
                        "warning": res.warning,
                    })
        emit("Images processed", 0.95)

        # 5) write sanitized markdown (+ header)
        header = _md_header(source.name, doc_uid, mode, red.entity_counts)
        md_path = san_doc_dir / f"{base}.md"
        md_path.write_text(header + sanitized_md, encoding="utf-8")
        artifacts = [md_path.relative_to(self.data_root).as_posix()]

        # 5b) flat CSV artifacts (line-oriented, greppable; same vault ->
        # identical tokens across every file in the project)
        if conv.sheets:
            emit("Writing flat CSV artifacts", 0.955)
            multi = len(conv.sheets) > 1
            for sheet_name, csv_text in conv.sheets.items():
                red_s = redact_text(
                    csv_text, analyzer,
                    entities=entities, score_threshold=threshold,
                    mode=mode, destructive_marker=marker, vault=vault,
                    max_segment_chars=int(rc.get("max_segment_chars", 100000)),
                    preserve_engineering=bool(
                        pol.get("preserve_engineering", True)),
                    custom_terms=pol.get("custom_terms") or [],
                    ignore_terms=pol.get("ignore_terms") or [],
                )
                # a sheet name is a file name in the workspace: it gets the
                # same check as the document name ("ACME Plant 7" tab)
                sheet_slug = _slug(self._safe_stem(
                    sheet_name, analyzer, entities, threshold, pol,
                    known_texts + sorted(_name_terms(red.spans))))
                if multi and sheet_slug != base:
                    csv_name = f"{base}__{sheet_slug}.csv"
                    k = 2
                    while (san_doc_dir / csv_name).exists():
                        csv_name = f"{base}__{sheet_slug}-{k}.csv"
                        k += 1
                else:
                    csv_name = f"{base}.csv"
                csv_path = san_doc_dir / csv_name
                csv_path.write_text(red_s.text, encoding="utf-8")
                artifacts.append(
                    csv_path.relative_to(self.data_root).as_posix())

        # 5c) sidecar metadata (feeds MANIFEST.md)
        meta = {
            "doc_uid": doc_uid,
            "source_sha256": sha,
            "mode": mode,
            "source_encoding": conv.encoding,
            "conversion_engine": conv.engine,
            "analyzer_engine": getattr(analyzer, "engine_name", "unknown"),
            "ocr_engine": ocr_engine,
            "artifacts": artifacts,
        }
        (san_doc_dir / "meta.json").write_text(
            json.dumps(meta, indent=2), encoding="utf-8")

        # 6) chunk + index  (0.95 -> 1.0)
        emit("Indexing for search", 0.96)
        chunks = chunk_markdown(
            sanitized_md,
            int(self.cfg.index.get("chunk_chars", 1200)),
            int(self.cfg.index.get("chunk_overlap", 150)),
        )
        doc_id = self._index.upsert_document(
            doc_uid=doc_uid,
            # workspace index must not carry the original filename — the
            # sanitized artifact name is the document's public identity
            source_name=md_path.name,
            source_ext=source.suffix.lower(),
            title=title,
            redaction_mode=mode,
            sanitized_md_path=md_path.relative_to(self.data_root).as_posix(),
            source_sha256=sha,
            char_count=len(sanitized_md),
            entity_counts=red.entity_counts,
            warnings=warnings,
            chunks=chunks,
            images=image_records,
        )
        # 7) semantic embeddings (0.96 -> 0.99), if the engine is ready
        if pol.get("semantic_index", True):
            try:
                from . import semantic
                if semantic.available():
                    mine = [m for m in self._index.chunks_without_vectors()
                            if m["document_id"] == doc_id]
                    n = len(mine)
                    for i in range(0, n, 64):
                        part = mine[i:i + 64]
                        emit(f"Semantic embeddings — {min(i + 64, n)}/{n}",
                             0.96 + 0.03 * (min(i + 64, n) / max(1, n)))
                        vecs = semantic.embed_texts(
                            [p["content"] for p in part])
                        self._index.add_vectors(
                            [(p["chunk_id"], p["document_id"],
                              vecs[j].tobytes())
                             for j, p in enumerate(part)],
                            semantic.MODEL_NAME)
                else:
                    warnings.append(
                        "Semantic index skipped — engine not set up yet "
                        "(build it once from the Search tab).")
            except Exception as e:  # noqa: BLE001
                warnings.append(f"Semantic embedding failed: {e}")

        try:
            self.write_manifest()
        except Exception as e:  # noqa: BLE001
            warnings.append(f"MANIFEST.md update failed: {e}")
        try:
            self._ledger_update({
                "doc_uid": doc_uid,
                "source_name": source.name,
                "source_path": source_path,   # None for browser uploads
                "sha256": sha,
                "ingested_at": __import__("datetime").datetime.now()
                .strftime("%Y-%m-%d %H:%M"),
                # what this copy was sanitized with, so a later policy
                # change can be noticed and a re-run offered
                "policy_fp": policy_fingerprint(pol, mode, not custom),
                "custom": custom,
            })
        except Exception:  # noqa: BLE001
            pass
        emit("Done", 1.0)

        return IngestReport(
            doc_uid=doc_uid, title=title, source_name=source.name,
            mode=mode, sanitized_md_path=str(md_path),
            char_count=len(sanitized_md), chunk_count=len(chunks),
            entity_counts=red.entity_counts, images=image_records,
            images_extracted=images_extracted, images_redacted=len(image_records),
            ocr_engine=ocr_engine, ocr_images_read=ocr_images_read,
            ocr_chars=ocr_chars,
            encoding=conv.encoding, artifacts=artifacts,
            warnings=warnings,
            analyzer_engine=getattr(analyzer, "engine_name", "unknown"),
        )

    # ------------------------------------------------------------------
    def _safe_stem(self, stem: str, analyzer, entities, threshold,
                   pol, extra_terms=None) -> str:
        """The file name with anything the policy would redact removed.

        extra_terms: values known to be sensitive in this project or this
        document (removed from the name too). Only those that occur in the
        name are passed on, so a large project vault stays cheap here."""
        text = re.sub(r"[_\-=+.]+", " ", stem).strip()
        if not text:
            return "doc"
        flat = " " + " ".join(re.sub(r"[_\-=+.]+", " ", text).split()).lower() + " "
        hits = []
        for t in extra_terms or []:
            t = " ".join(re.sub(r"[_\-=+.]+", " ", str(t)).split())
            if len(t) >= 2 and t.lower() in flat:
                hits.append(t)
        try:
            red = redact_text(
                text, analyzer, entities=entities, score_threshold=threshold,
                mode="destructive", destructive_marker="X", vault=None,
                preserve_engineering=False,
                custom_terms=list(pol.get("custom_terms") or []) + hits,
                ignore_terms=pol.get("ignore_terms") or [])
            cleaned = re.sub(r"\[X:[A-Z_]+\]", " ", red.text)
            # ids glued to a word ("ESDocID161344633") have no boundary for
            # the detector to anchor on — drop any long digit run outright
            cleaned = re.sub(r"\d{6,}", " ", cleaned)
        except Exception:  # noqa: BLE001 - never leak the name on failure
            return "doc"
        return cleaned.strip() or "doc"

    def _discard_outputs(self, doc_uid: str) -> None:
        """Remove the AI-visible folder of a document that failed ingest (the
        private raw copy is kept so it can be re-processed)."""
        d = self.sanitized_dir / doc_uid
        try:
            if d.exists():
                shutil.rmtree(d, ignore_errors=True)
            self._index.delete_document(doc_uid)
        except Exception:  # noqa: BLE001
            pass

    def search(self, query: str, limit: int = 10):
        return self._index.search(query, limit)

    def semantic_search(self, query: str, limit: int = 10) -> list[dict]:
        from . import semantic
        if not semantic.available():
            raise RuntimeError("semantic engine not ready")
        return self._index.semantic_search(semantic.embed_query(query), limit)

    def semantic_backfill(self, progress_cb=None, batch: int = 64) -> dict:
        """Embed every chunk that doesn't have a vector yet."""
        from . import semantic
        missing = self._index.chunks_without_vectors()
        total, done = len(missing), 0
        for i in range(0, total, batch):
            part = missing[i:i + batch]
            vecs = semantic.embed_texts([p["content"] for p in part])
            self._index.add_vectors(
                [(p["chunk_id"], p["document_id"], vecs[j].tobytes())
                 for j, p in enumerate(part)], semantic.MODEL_NAME)
            done += len(part)
            if progress_cb:
                progress_cb(done, total)
        return {"embedded": done, **self._index.vector_stats()}

    def list_documents(self):
        return self._index.list_documents()

    def _open_index(self) -> Index:
        """Open the search index; a file that is not a usable database (a
        damaged index in a folder that was added as a project) is set aside
        and rebuilt from the sanitized files instead of breaking the project."""
        import sqlite3
        try:
            idx = Index(self.index_db_path)
            idx.stats()
            return idx
        except sqlite3.DatabaseError:
            stamp = __import__("datetime").datetime.now().strftime("%Y%m%d-%H%M%S")
            for ext in ("", "-wal", "-shm"):
                f = Path(str(self.index_db_path) + ext)
                try:
                    if f.exists():
                        f.replace(f.with_name(f"{f.name}.damaged-{stamp}"))
                except OSError:
                    pass
            return Index(self.index_db_path)

    def sync_with_disk(self) -> tuple[int, int]:
        """Make the index agree with the sanitized folder: forget documents
        whose files are gone, list documents that are on disk but unknown.
        Returns (forgotten, added)."""
        forgotten = 0
        if self.sanitized_dir.is_dir():
            for d in self._index.list_documents():
                rel = d.get("sanitized_md_path") or ""
                if rel and not (self.data_root / rel).exists() \
                        and not (self.sanitized_dir / d["doc_uid"]).is_dir():
                    self._index.delete_document(d["doc_uid"])
                    forgotten += 1
        added = self.adopt_existing()
        if forgotten and not added:
            try:
                self.write_manifest()
            except Exception:  # noqa: BLE001
                pass
        return forgotten, added

    def adopt_existing(self) -> int:
        """List sanitized documents that are on disk but not in the index.

        Happens when an existing workspace folder is added as a project and
        its index.db is missing, empty or from elsewhere. Only already
        SANITIZED text is read (sanitized/<doc>/*.md); nothing is re-processed.
        Returns the number of documents added."""
        if not self.sanitized_dir.is_dir():
            return 0
        known = {d["doc_uid"] for d in self._index.list_documents()}
        added = 0
        for d in sorted(self.sanitized_dir.iterdir()):
            mp = d / "meta.json"
            if not d.is_dir() or d.name in known or not mp.exists():
                continue
            try:
                meta = json.loads(mp.read_text(encoding="utf-8"))
            except Exception:  # noqa: BLE001
                meta = {}
            mds = sorted(d.glob("*.md"))
            if not mds:
                continue
            md_path = mds[0]
            text = md_path.read_text(encoding="utf-8", errors="replace")
            mode, counts = meta.get("mode") or "", {}
            head = re.match(
                r"<!-- Sanitized by Sanitizer \|[^>]*?mode: (\w+)"
                r"[^>]*?redactions: \d+(?: \(([^)]*)\))?", text)
            if head:
                mode = mode or head.group(1)
                for part in (head.group(2) or "").split(","):
                    k, _, v = part.strip().partition(":")
                    if k and v.strip().isdigit():
                        counts[k] = int(v)
            chunks = chunk_markdown(
                text,
                int(self.cfg.index.get("chunk_chars", 1200)),
                int(self.cfg.index.get("chunk_overlap", 150)),
            )
            self._index.upsert_document(
                doc_uid=d.name,
                source_name=md_path.name,
                source_ext="",
                title=next((ln.lstrip("# ").strip()[:120]
                            for ln in text.splitlines()
                            if ln.strip() and not ln.lstrip().startswith(
                                ("<!--", "====="))), md_path.stem),
                redaction_mode=mode or "reversible",
                sanitized_md_path=md_path.relative_to(self.data_root).as_posix(),
                source_sha256=str(meta.get("source_sha256") or ""),
                char_count=len(text),
                entity_counts=counts,
                warnings=["Added from an existing folder: the original file "
                          "and its un-redaction vault are not in this project."],
                chunks=chunks,
                images=[],
            )
            added += 1
        if added:
            try:
                self.write_manifest()
            except Exception:  # noqa: BLE001
                pass
        return added

    def get_document(self, doc_uid: str, include_content: bool = True):
        return self._index.get_document(doc_uid, include_content)

    def preview_redactions(self, source, entities: list[str] | None = None,
                           model: str | None = None, max_samples: int = 40):
        """Dry run: convert + detect and return what WOULD be redacted, without
        writing anything to the index, ledger, or sanitized store. Image OCR is
        skipped for speed, so counts cover the text/form layer only. Samples
        include the original matched text so the user can spot false positives
        (e.g. a stray number caught as MONEY) before committing a real run."""
        import tempfile
        source = Path(source)
        rc = self.cfg.redaction
        pol = self.policy
        analyzer = self._get_analyzer(model)
        entities = list(entities) if entities is not None \
            else list(pol.get("entities", []))
        threshold = float(rc.get("score_threshold", 0.35))
        with tempfile.TemporaryDirectory() as tmp:
            conv = convert_document(
                source, Path(tmp),
                min_image_dim=int(rc.get("min_image_dimension", 64)),
                max_images=int(rc.get("max_images_per_doc", 200)),
            )
        markdown = conv.markdown or ""
        red = redact_text(
            markdown, analyzer,
            entities=entities, score_threshold=threshold,
            mode="destructive", destructive_marker="X", vault=None,
            max_segment_chars=int(rc.get("max_segment_chars", 100000)),
            preserve_engineering=bool(pol.get("preserve_engineering", True)),
            custom_terms=pol.get("custom_terms") or [],
            ignore_terms=pol.get("ignore_terms") or [],
        )
        samples: list[dict] = []
        seen: set = set()
        for s in red.spans:
            key = (s.entity_type, s.text)
            if key in seen:
                continue
            seen.add(key)
            samples.append({"entity": s.entity_type, "text": s.text})
            if len(samples) >= max_samples:
                break
        return {
            "counts": red.entity_counts,
            "total": int(sum(red.entity_counts.values())),
            "samples": samples,
            "chars": len(markdown),
            "ocr_skipped": bool(conv.images),
        }

    # ---- ingest ledger (private): which sources went in, and from where --
    def _ledger_file(self) -> Path:
        return self.raw_dir.parent / "ingested.json"

    def _ledger_load(self) -> list[dict]:
        try:
            return json.loads(self._ledger_file().read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            return []

    def _ledger_save(self, entries: list[dict]) -> None:
        try:
            self._ledger_file().parent.mkdir(parents=True, exist_ok=True)
            self._ledger_file().write_text(
                json.dumps(entries, indent=1), encoding="utf-8")
        except Exception:  # noqa: BLE001
            pass

    def _ledger_update(self, entry: dict) -> None:
        entries = [e for e in self._ledger_load()
                   if e.get("doc_uid") != entry["doc_uid"]]
        entries.append(entry)
        self._ledger_save(entries)

    def ledger_entries(self, prune_missing: bool = True) -> list[dict]:
        """Previously ingested files. Entries whose recorded source path no
        longer exists on disk are dropped (uploads without a path stay)."""
        entries = self._ledger_load()
        if not prune_missing:
            return entries
        kept, changed = [], False
        for e in entries:
            sp = e.get("source_path")
            if sp and not Path(sp).exists():
                changed = True
                continue
            kept.append(e)
        if changed:
            self._ledger_save(kept)
        return kept

    def source_entries(self) -> list[dict]:
        """Everything the Documents tab lists: ingested sources (ledger) with
        their current state, plus sanitized documents that exist in the
        workspace without an original in this project (an existing folder
        that was added as a project)."""
        docs = {d["doc_uid"]: d for d in self._index.list_documents()}
        out, seen = [], set()
        for e in self.ledger_entries():
            e = dict(e)
            uid = e.get("doc_uid") or ""
            seen.add(uid)
            raw = self.raw_dir / uid
            e["has_sanitized"] = uid in docs
            # True/False when known; None for copies made before the
            # fingerprint was recorded
            fp = e.pop("policy_fp", None)
            e["custom"] = bool(e.get("custom"))
            e["outdated"] = None if not fp else (
                e["has_sanitized"] and fp != policy_fingerprint(
                    self.policy, None, not e["custom"]))
            e["can_reprocess"] = bool(uid) and raw.is_dir() and any(
                f.is_file() for f in raw.iterdir())
            out.append(e)
        for uid, d in docs.items():
            if uid in seen:
                continue
            raw = self.raw_dir / uid
            out.append({
                "doc_uid": uid, "source_name": d.get("source_name") or uid,
                "source_path": None, "ingested_at": "",
                "has_sanitized": True, "adopted": True,
                "can_reprocess": raw.is_dir() and any(
                    f.is_file() for f in raw.iterdir()),
            })
        return out

    def delete_document(self, doc_uid: str) -> bool:
        """Remove a document everywhere it might live. Idempotent: succeeds if
        it removed ANYTHING (sanitized/raw files, the ledger entry, or the
        index row). The ingested list is driven by the ledger, so dropping that
        entry is a successful removal even when the search index has drifted out
        of sync and no longer has the doc_uid."""
        removed = False
        for base in (self.sanitized_dir, self.raw_dir):
            d = base / doc_uid
            if d.exists():
                shutil.rmtree(d, ignore_errors=True)
                removed = True
        before = self._ledger_load()
        after = [e for e in before if e.get("doc_uid") != doc_uid]
        if len(after) != len(before):
            self._ledger_save(after)
            removed = True
        if self._index.delete_document(doc_uid):
            removed = True
        try:
            self.write_manifest()
        except Exception:  # noqa: BLE001
            pass
        return removed

    def delete_sanitized(self, doc_uid: str) -> bool:
        """Remove ONLY the sanitized output for a document — the sanitized
        folder plus its rows in the search index — while keeping the original
        attached to the project. The raw copy and the ingest-ledger entry stay,
        so the document still appears under the Documents tab and can be
        re-sanitized. Idempotent: succeeds if it removed anything."""
        removed = False
        d = self.sanitized_dir / doc_uid
        if d.exists():
            shutil.rmtree(d, ignore_errors=True)
            removed = True
        if self._index.delete_document(doc_uid):
            removed = True
        try:
            self.write_manifest()
        except Exception:  # noqa: BLE001
            pass
        return removed

    def write_manifest(self) -> Path:
        """Regenerate MANIFEST.md at the workspace root — one line per file:
        what it is, where it came from, content fingerprint, row/char count,
        encoding. This is the first thing an AI assistant should read."""
        docs = self._index.list_documents()
        name = self.project.name if self.project else "Default"
        lines = [
            f"# MANIFEST — Sanitizer workspace \"{name}\"",
            "",
            "Every file below is SANITIZED: sensitive data was removed or replaced",
            "before indexing. Placeholder tokens like [PERSON_17] are STABLE across",
            "all files in this workspace (same token = same original value), so",
            "identifiers can be cross-referenced between files. [REDACTED:TYPE]",
            "markers (destructive mode) are not cross-referenceable.",
            "All files are UTF-8; 'source-encoding' notes the original encoding",
            "where it differed, and 'content-sha256' fingerprints the source",
            "content (use it for version identity). Text extracted from PDFs carries",
            "'===== PAGE n =====' markers for citable grep hits. Nothing is",
            "normalized: typos, blank fields, and inconsistencies in the source",
            "are preserved verbatim — treat them as data.",
            "",
            "AI agents: CONNECT.md in this folder explains how to query this",
            "workspace — use the Sanitizer MCP tools first; direct SQLite access",
            "is a fallback only.",
            "",
            "## Files",
            "",
        ]
        for d in docs:
            uid = d["doc_uid"]
            meta = {}
            mp = self.sanitized_dir / uid / "meta.json"
            if mp.exists():
                try:
                    meta = json.loads(mp.read_text(encoding="utf-8"))
                except Exception:  # noqa: BLE001
                    meta = {}
            total = sum((d.get("entity_counts") or {}).values())
            sha12 = (meta.get("source_sha256") or "")[:12] or "unknown"
            enc = meta.get("source_encoding", "utf-8")
            arts = meta.get("artifacts") or [f"sanitized/{uid}"]
            main = arts[0]
            lines.append(
                f"- {main} | content-sha256: {sha12} | "
                f"ingested: {d.get('created_at', '?')} | mode: "
                f"{d.get('redaction_mode', '?')} | chars: {d.get('char_count', 0)} | "
                f"source-encoding: {enc} | redactions: {total}")
            for a in arts[1:]:
                lines.append(
                    f"- {a} | flat CSV companion of {Path(main).name} | "
                    f"content-sha256: {sha12} | same tokens as the .md")
        lines += [
            "",
            "## index.db (SQLite, secondary representation)",
            "",
            "Same sanitized content, chunked for full-text search. Tables:",
            "- documents(id, doc_uid, source_name, source_ext, title,",
            "  redaction_mode, sanitized_md_path, source_sha256, char_count,",
            "  entity_counts_json, warnings_json, created_at)",
            "- chunks(id, document_id, chunk_index, heading, content)",
            "- images(id, document_id, path, redacted, entities_json, warning)",
            "- chunks_fts: FTS5 over chunks(content, heading) — query with MATCH.",
            "",
            "This folder contains ONLY sanitized material and is safe to open",
            "as an AI workspace. Originals, staged files, and the un-redaction",
            "vault are stored in Sanitizer's private storage, outside this",
            "folder, and are not reachable from here.",
        ]
        path = self.data_root / "MANIFEST.md"
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return path

    def unredact(self, text: str) -> str:
        """Reverse tokens -> originals (reversible mode only). Local use only."""
        return self._get_vault().unredact(text)

    def stats(self) -> dict:
        s = self._index.stats()
        s["analyzer_engine"] = self.analyzer_engine
        return s

    def close(self) -> None:
        self._index.close()
        if self._vault:
            self._vault.close()


# Words that make up company names without identifying one
_NAME_GLUE = frozenset("""
the and of for inc llc ltd corp corporation company co plc gmbh group
industries holdings international services systems partners associates
mr mrs ms dr jr sr
""".split())


@dataclass
class _KnownSpan:
    entity_type: str
    text: str


def _name_terms(spans) -> set:
    """Values removed from a document, plus the single words of its person
    and company names: a file name carries "ACME" or "Hiddenfield" alone far
    more often than the full "ACME Industries LLC"."""
    out = set()
    for sp in spans:
        if not sp.text:
            continue
        out.add(sp.text)
        if sp.entity_type in ("PERSON", "ORGANIZATION", "CUSTOM_TERM"):
            for w in re.findall(r"[^\W\d_]{3,}", sp.text):
                if w.lower() not in _NAME_GLUE:
                    out.add(w)
    return out


def _md_header(source_name: str, doc_uid: str, mode: str, counts: dict) -> str:
    # NOTE: no original filename here — this header travels with the workspace.
    total = sum(counts.values())
    parts = ", ".join(f"{k}:{v}" for k, v in sorted(counts.items())) or "none"
    return (
        f"<!-- Sanitized by Sanitizer | uid: {doc_uid} "
        f"| mode: {mode} | redactions: {total} ({parts}) -->\n\n"
    )
