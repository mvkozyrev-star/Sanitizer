"""Pipeline-level guarantees: fail closed, and no source-name leaks."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sanitizer.config import load_config  # noqa: E402
from sanitizer.pipeline import Pipeline, UnreadableDocument  # noqa: E402
from sanitizer.projects import Project, default_policy  # noqa: E402


@pytest.fixture()
def pipeline(tmp_path):
    cfg = load_config()
    proj = Project(id="t", name="T", data_dir=str(tmp_path / "ws"),
                   policy=default_policy(cfg),
                   private_dir=str(tmp_path / "private"))
    proj.policy["semantic_index"] = False
    p = Pipeline(cfg, project=proj)
    yield p
    p.close()


def _workspace_files(p):
    return [f for f in Path(p.data_root).rglob("*") if f.is_file()]


def test_unreadable_document_fails_closed(pipeline, tmp_path):
    src = tmp_path / "empty.txt"
    src.write_text("   \n", encoding="utf-8")
    with pytest.raises(UnreadableDocument):
        pipeline.ingest(src, mode="destructive")
    assert pipeline.list_documents() == []
    assert not any(f.suffix == ".md" and "sanitized" in f.parts
                   for f in _workspace_files(pipeline))


def test_image_without_ocr_fails_closed(pipeline, tmp_path, monkeypatch):
    from PIL import Image
    src = tmp_path / "scan.png"
    Image.new("RGB", (200, 200), "white").save(src)
    monkeypatch.setattr("sanitizer.pipeline.get_ocr", lambda: (None, None))
    monkeypatch.setattr("sanitizer.convert.converter._ocr_image",
                        lambda p: "")
    with pytest.raises(UnreadableDocument):
        pipeline.ingest(src, mode="destructive")
    assert pipeline.list_documents() == []


def test_filename_pii_never_reaches_workspace(pipeline, tmp_path):
    if not pipeline.analyzer_engine.startswith("presidio"):
        pytest.skip("Presidio/spaCy not installed")
    src = tmp_path / "=ESDocID161344633-=Offer Letter - Daniel O'Connor - acct 4455667788.txt"
    src.write_text("Dear Daniel O'Connor, your salary is $130,000.\n",
                   encoding="utf-8")
    rep = pipeline.ingest(src, mode="destructive")
    assert "offer-letter" in rep.doc_uid
    blob = " ".join(str(f).lower() for f in _workspace_files(pipeline))
    blob += " ".join(f.read_text(encoding="utf-8", errors="ignore").lower()
                     for f in _workspace_files(pipeline)
                     if f.suffix in (".md", ".json"))
    for secret in ("connor", "daniel", "4455667788", "161344633"):
        assert secret not in blob


def test_reprocessing_replaces_instead_of_duplicating(pipeline, tmp_path):
    src = tmp_path / "notes.txt"
    src.write_text("Call 415-555-2671 about the invoice.\n", encoding="utf-8")
    pipeline.ingest(src, mode="destructive")
    pipeline.policy["anonymize_filenames"] = True
    pipeline.ingest(src, mode="destructive")
    assert len(pipeline.list_documents()) == 1


def test_existing_workspace_is_recognised(tmp_path):
    """Adding an existing sanitized folder as a project lists its files —
    whether the user picks the workspace root or its inner 'sanitized'."""
    from sanitizer.projects import workspace_root
    cfg = load_config()
    ws = tmp_path / "Old Project"
    doc = ws / "sanitized" / "offer-letter-1a2b3c4d"
    doc.mkdir(parents=True)
    (doc / "offer-letter.md").write_text(
        "<!-- Sanitized by Sanitizer | uid: offer-letter-1a2b3c4d | mode: "
        "destructive | redactions: 3 (PERSON:2, MONEY:1) -->\n\n"
        "Dear [REDACTED:PERSON], your salary is [REDACTED:MONEY].\n",
        encoding="utf-8")
    (doc / "meta.json").write_text(
        '{"doc_uid": "offer-letter-1a2b3c4d", "mode": "destructive", '
        '"source_sha256": "1a2b3c4d"}', encoding="utf-8")

    assert workspace_root(ws / "sanitized") == ws
    assert workspace_root(ws) == ws

    proj = Project(id="old", name="Old", data_dir=str(workspace_root(ws / "sanitized")),
                   policy=default_policy(cfg),
                   private_dir=str(tmp_path / "private"))
    p = Pipeline(cfg, project=proj)
    try:
        docs = p.list_documents()
        assert [d["doc_uid"] for d in docs] == ["offer-letter-1a2b3c4d"]
        assert docs[0]["entity_counts"] == {"PERSON": 2, "MONEY": 1}
        assert docs[0]["redaction_mode"] == "destructive"
        assert p.search("salary")            # searchable straight away
        assert p.adopt_existing() == 0       # idempotent
        assert not (ws / "sanitized" / "sanitized").exists()
    finally:
        p.close()


def test_documents_tab_entries_and_duplicate_folder(tmp_path, monkeypatch):
    from sanitizer.projects import ProjectStore
    cfg = load_config()
    proj = Project(id="s", name="S", data_dir=str(tmp_path / "ws"),
                   policy=default_policy(cfg),
                   private_dir=str(tmp_path / "private"))
    proj.policy["semantic_index"] = False
    p = Pipeline(cfg, project=proj)
    try:
        src = tmp_path / "note.txt"
        src.write_text("Meeting notes about the pump schedule.\n", encoding="utf-8")
        rep = p.ingest(src, mode="destructive")
        e = [x for x in p.source_entries() if x["doc_uid"] == rep.doc_uid][0]
        assert e["has_sanitized"] and e["can_reprocess"] and not e.get("adopted")
        p.delete_sanitized(rep.doc_uid)
        e = [x for x in p.source_entries() if x["doc_uid"] == rep.doc_uid][0]
        assert not e["has_sanitized"] and e["can_reprocess"]
    finally:
        p.close()


def test_policy_change_marks_documents_outdated(pipeline, tmp_path):
    from sanitizer.pipeline import policy_fingerprint
    p = pipeline
    src = tmp_path / "note.txt"
    src.write_text("Contact John Whitfield at 212-555-0142.", encoding="utf-8")
    p.ingest(src)
    e = p.source_entries()[0]
    assert e["outdated"] is False and e["custom"] is False
    assert "policy_fp" not in e

    pol = dict(p.policy)
    pol["custom_terms"] = ["Project Falcon"]
    p.set_policy(pol)
    assert p.source_entries()[0]["outdated"] is True
    assert p.reprocess_candidates() == [e["doc_uid"]]

    p.ingest(src)
    assert p.source_entries()[0]["outdated"] is False
    assert p.reprocess_candidates() == []

    # a file with its own entity choice ignores project entity changes,
    # but still follows the other settings
    p.ingest(src, entities=["PERSON"])
    assert p.source_entries()[0]["custom"] is True
    pol2 = dict(pol); pol2["entities"] = ["PERSON", "PHONE_NUMBER"]
    p.set_policy(pol2)
    assert p.source_entries()[0]["outdated"] is False
    pol3 = dict(pol2); pol3["ignore_terms"] = ["Falcon"]
    p.set_policy(pol3)
    assert p.source_entries()[0]["outdated"] is True
    assert policy_fingerprint(pol3) != policy_fingerprint(pol2)


def _store(tmp_path, monkeypatch):
    import sanitizer.projects as pj
    monkeypatch.setattr(pj, "PRIVATE_HOME", tmp_path / "private")
    cfg = load_config()
    monkeypatch.setitem(cfg.raw, "data_dir", str(tmp_path / "appdata"))
    return cfg, pj.ProjectStore(cfg)


def test_existing_folder_edge_cases(tmp_path, monkeypatch):
    """A fresh install pointed at folders left by an earlier one."""
    import shutil
    cfg, store = _store(tmp_path, monkeypatch)
    first = store.create("First", str(tmp_path / "ws"))
    assert first.private_dir
    p = Pipeline(cfg, project=first)
    src = tmp_path / "memo.txt"
    src.write_text("Memo to Sarah Lindqvist, SSN 123-45-6789.", encoding="utf-8")
    p.ingest(src)
    uid = p.source_entries()[0]["doc_uid"]
    p.close()

    # the inner folder of a workspace that already has a project
    with pytest.raises(ValueError):
        store.create("Inner", str(tmp_path / "ws" / "sanitized"))

    # documents deleted by hand: the index must not keep listing them
    gone = tmp_path / "gone"
    shutil.copytree(tmp_path / "ws", gone)
    shutil.rmtree(gone / "sanitized" / uid)
    g = Pipeline(cfg, project=store.create("Gone", str(gone)))
    assert g.list_documents() == [] and g.source_entries() == []
    assert g.search("Memo") == []
    g.close()

    # a file that is not a database where the index should be
    bad = tmp_path / "bad"
    shutil.copytree(tmp_path / "ws", bad)
    for f in bad.glob("index.db*"):
        f.unlink()
    (bad / "index.db").write_bytes(b"not a database" * 100)
    b = Pipeline(cfg, project=store.create("Bad", str(bad)))
    assert [d["doc_uid"] for d in b.list_documents()] == [uid]
    assert list(bad.glob("index.db.damaged-*"))
    b.close()

    # leftovers inside "sanitized" from a project once pointed at it
    junk = tmp_path / "junk"
    shutil.copytree(tmp_path / "ws", junk)
    for f in junk.glob("index.db*"):
        f.unlink()
    (junk / "sanitized" / "sanitized").mkdir()
    (junk / "sanitized" / "CONNECT.md").write_text("x", encoding="utf-8")
    (junk / "CONNECT.md").write_text("x", encoding="utf-8")
    jp = store.create("Junk", str(junk / "sanitized"))
    assert Path(jp.data_dir) == junk
    assert not (junk / "sanitized" / "sanitized").exists()
    assert not (junk / "sanitized" / "CONNECT.md").exists()
    j = Pipeline(cfg, project=jp)
    e = j.source_entries()
    assert len(e) == 1 and e[0]["adopted"] and not e[0]["can_reprocess"]
    assert j.reprocess_candidates() == []
    # adding the source again turns it into a normal, reprocessable document
    j.ingest(src)
    e = j.source_entries()
    assert len(e) == 1 and e[0]["can_reprocess"] and not e[0].get("adopted")
    # a deleted sanitized copy is picked up by "reprocess everything"
    j.delete_sanitized(uid)
    assert j.reprocess_candidates() == [uid]
    j.close()
