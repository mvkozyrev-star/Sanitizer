"""Tests for the SQLite FTS index, chunking and search."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sanitizer.index import Index  # noqa: E402
from sanitizer.index.chunker import chunk_markdown  # noqa: E402


def test_chunker_splits_and_keeps_headings():
    md = "# Intro\n" + ("word " * 400) + "\n\n## Section Two\n" + ("data " * 400)
    chunks = chunk_markdown(md, chunk_chars=500, overlap=50)
    assert len(chunks) >= 3
    headings = {c["heading"] for c in chunks}
    assert "Intro" in headings and "Section Two" in headings
    assert all(c["content"].strip() for c in chunks)


def _add_doc(idx, uid, title, text):
    chunks = chunk_markdown(text, 400, 40)
    idx.upsert_document(
        doc_uid=uid, source_name=f"{uid}.txt", source_ext=".txt", title=title,
        redaction_mode="destructive", sanitized_md_path=f"{uid}.md",
        source_sha256="0" * 64, char_count=len(text),
        entity_counts={"EMAIL_ADDRESS": 1}, warnings=[], chunks=chunks,
    )


def test_index_search_get_delete(tmp_path):
    idx = Index(tmp_path / "index.db")
    _add_doc(idx, "alpha-0001", "Quarterly Plan",
             "The migration to the new warehouse cluster is scheduled for spring.")
    _add_doc(idx, "beta-0002", "Ops Notes",
             "Kubernetes autoscaling reduced our cluster costs significantly.")

    hits = idx.search("cluster", 10)
    assert len(hits) == 2
    uids = {h.doc_uid for h in hits}
    assert {"alpha-0001", "beta-0002"} == uids
    assert any("«cluster»" in h.snippet or "cluster" in h.snippet.lower() for h in hits)

    # targeted search
    hits2 = idx.search("warehouse", 10)
    assert len(hits2) == 1 and hits2[0].doc_uid == "alpha-0001"

    doc = idx.get_document("alpha-0001")
    assert doc and "warehouse" in doc["content"]
    assert doc["entity_counts"] == {"EMAIL_ADDRESS": 1}

    assert idx.delete_document("alpha-0001") is True
    assert idx.search("warehouse", 10) == []
    assert idx.get_document("alpha-0001") is None

    stats = idx.stats()
    assert stats["documents"] == 1
    idx.close()


def test_reingest_replaces(tmp_path):
    idx = Index(tmp_path / "index.db")
    _add_doc(idx, "same-0001", "v1", "original content about penguins")
    _add_doc(idx, "same-0001", "v2", "updated content about walruses")
    assert idx.stats()["documents"] == 1
    assert idx.search("penguins", 5) == []
    assert len(idx.search("walruses", 5)) == 1
    idx.close()
