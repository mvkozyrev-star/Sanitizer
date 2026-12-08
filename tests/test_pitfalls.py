"""Four field-reported pitfalls of document sanitizers, each pinned by a test.

1. Redaction must remove the text/OCR layer, not just paint over pixels.
2. Headers, footers, metadata and file names leak client names.
3. Reversible tokens must mean the same thing in every file of a project.
4. A bad scan (photo of a monitor) must not silently yield "0 PII".
"""
import io
import sys
import zipfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sanitizer.config import load_config  # noqa: E402
from sanitizer.pipeline import Pipeline  # noqa: E402
from sanitizer.projects import Project, default_policy  # noqa: E402


@pytest.fixture()
def pipeline(tmp_path):
    cfg = load_config()
    proj = Project(id="t", name="T", data_dir=str(tmp_path / "ws"),
                   policy=default_policy(cfg),
                   private_dir=str(tmp_path / "private"))
    proj.policy["semantic_index"] = False
    p = Pipeline(cfg, project=proj)
    if not p.analyzer_engine.startswith("presidio"):
        p.close()
        pytest.skip("Presidio/spaCy not installed")
    yield p
    p.close()


def _workspace_blob(p) -> str:
    """Every file name and every byte of text the AI side can reach."""
    parts = []
    for f in Path(p.data_root).rglob("*"):
        parts.append(str(f.relative_to(p.data_root)))
        if f.is_file() and f.suffix in (".md", ".csv", ".json", ".txt"):
            parts.append(f.read_text(encoding="utf-8", errors="replace"))
    for d in p.list_documents():
        parts.append(str(d))
    return "\n".join(parts).lower()


def _minimal_pdf(path: Path) -> None:
    """A one-page PDF built by hand: a visible line, an INVISIBLE text line
    (render mode 3 — what OCR software lays under a scan), and a name with a
    black rectangle painted over it (a fake "redaction")."""
    content = (
        b"BT /F1 12 Tf 72 760 Td (Pump replacement contract) Tj ET\n"
        b"BT 3 Tr /F1 12 Tf 72 700 Td "
        b"(Contact Margaret Hiddenfield at 919-555-0177) Tj ET\n"
        b"BT /F1 12 Tf 72 650 Td (Approved by Thomas Blackwood) Tj ET\n"
        b"0 0 0 rg 70 645 220 18 re f\n")
    objs = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
        b"/Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length %d >>\nstream\n" % len(content) + content
        + b"endstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Author (Peter Pdfauthor) /Title (Globex secret title) >>",
    ]
    out = io.BytesIO()
    out.write(b"%PDF-1.4\n")
    offsets = []
    for i, body in enumerate(objs, 1):
        offsets.append(out.tell())
        out.write(b"%d 0 obj\n" % i + body + b"\nendobj\n")
    xref = out.tell()
    out.write(b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1))
    for off in offsets:
        out.write(b"%010d 00000 n \n" % off)
    out.write(b"trailer\n<< /Size %d /Root 1 0 R /Info 6 0 R >>\n"
              b"startxref\n%d\n%%%%EOF\n" % (len(objs) + 1, xref))
    path.write_bytes(out.getvalue())


# ---------------------------------------------------------------- 1 --------
def test_hidden_text_layer_and_painted_over_text_are_redacted(pipeline,
                                                              tmp_path):
    src = tmp_path / "contract.pdf"
    _minimal_pdf(src)
    rep = pipeline.ingest(src, mode="destructive", ocr=False)
    blob = _workspace_blob(pipeline)
    # text an eye cannot see (invisible layer, under a black box) is still
    # text: it is read and redacted like any other
    for secret in ("hiddenfield", "555-0177", "blackwood"):
        assert secret not in blob, secret
    # the PDF document info is never carried over
    assert "pdfauthor" not in blob and "globex" not in blob
    # the workspace holds regenerated text, never a copy of the PDF itself
    assert not list(Path(pipeline.data_root).rglob("*.pdf"))
    assert rep.entity_counts


def test_unscrubbable_image_never_enters_workspace(pipeline, tmp_path,
                                                   monkeypatch):
    from PIL import Image
    from sanitizer.sanitize import image_redactor
    monkeypatch.setattr(image_redactor, "_get_engine", lambda: (None, None))
    src = image_redactor.ImageRedactionResult  # noqa: F841 (import check)
    img = tmp_path / "badge.png"
    Image.new("RGB", (400, 400), "white").save(img)
    res = image_redactor.redact_image(img, tmp_path / "out" / "x.png")
    assert not res.redacted and res.output_path is None
    assert not (tmp_path / "out" / "x.png").exists()


def test_scrubbed_image_carries_no_metadata(tmp_path):
    from PIL import Image, PngImagePlugin
    from sanitizer.sanitize.image_redactor import clean_pixels
    info = PngImagePlugin.PngInfo()
    info.add_text("Author", "Margaret Hiddenfield")
    src = tmp_path / "in.png"
    Image.new("RGB", (50, 50), "white").save(src, pnginfo=info)
    with Image.open(src) as im:
        assert im.info.get("Author")
        out = tmp_path / "out.png"
        clean_pixels(im).save(out, format="PNG")
    assert b"Hiddenfield" not in out.read_bytes()


# ---------------------------------------------------------------- 2 --------
def _docx_with_header_footer(path: Path) -> None:
    import docx
    d = docx.Document()
    d.core_properties.author = "Jane Metaauthor"
    d.core_properties.title = "Initech confidential"
    d.sections[0].header.paragraphs[0].text = (
        "Prepared for Globex Corporation - Plant 7")
    d.sections[0].footer.paragraphs[0].text = (
        "Contact Robert Footerman, 919-555-0143")
    d.add_paragraph("Replace the feed pump and the two isolation valves.")
    d.save(path)


def test_docx_headers_footers_are_read_and_redacted(pipeline, tmp_path):
    pytest.importorskip("docx")
    from sanitizer.convert import convert_document
    src = tmp_path / "spec.docx"
    _docx_with_header_footer(src)
    conv = convert_document(src, tmp_path / "img")
    # MarkItDown alone drops these; they must reach the redactor
    assert "Globex Corporation" in conv.markdown
    assert "Footerman" in conv.markdown
    pipeline.ingest(src, mode="reversible")
    blob = _workspace_blob(pipeline)
    for secret in ("globex", "footerman", "555-0143",
                   "metaauthor", "initech"):
        assert secret not in blob, secret
    assert "feed pump" in blob   # the body itself survives


def test_xlsx_page_header_and_notes_are_read(tmp_path):
    openpyxl = pytest.importorskip("openpyxl")
    from openpyxl.comments import Comment
    from sanitizer.convert import convert_document
    wb = openpyxl.Workbook()
    ws = wb.active
    ws["A1"] = "Tag"
    ws["A1"].comment = Comment("Checked by Wilma Cellnote", "x")
    ws.oddHeader.center.text = "Globex Corporation &P"
    src = tmp_path / "io.xlsx"
    wb.save(src)
    md = convert_document(src, tmp_path / "img").markdown
    assert "Globex Corporation" in md
    assert "Wilma Cellnote" in md


def test_file_name_loses_names_found_in_the_body(pipeline, tmp_path):
    # "ACME" alone in a file name is invisible to any detector; the body
    # says who ACME is, so the name must not survive into the workspace.
    src = tmp_path / "ACME_plant_2026_final.txt"
    src.write_text("Prepared for ACME Industries LLC by Margaret "
                   "Hiddenfield. Replace the feed pump.\n", encoding="utf-8")
    rep = pipeline.ingest(src, mode="reversible")
    assert "acme" not in rep.doc_uid
    assert "plant" in rep.doc_uid
    blob = _workspace_blob(pipeline)
    assert "acme" not in blob and "hiddenfield" not in blob
    # the private original is kept under the new id, so it can be re-run
    kept = pipeline.raw_dir / rep.doc_uid / src.name
    assert kept.exists()
    # a second file that only names ACME in its title is cleaned too: the
    # project now knows the name
    other = tmp_path / "ACME_pump_curve.txt"
    other.write_text("Pump curve for unit 3, flow 120 gpm.\n",
                     encoding="utf-8")
    assert "acme" not in pipeline.ingest(other, mode="reversible").doc_uid
    # re-running from the stored original works and does not duplicate
    again = pipeline.ingest(kept, mode="reversible")
    assert again.doc_uid == rep.doc_uid
    assert len(pipeline.list_documents()) == 2


def test_sheet_names_are_sanitized(pipeline, tmp_path):
    openpyxl = pytest.importorskip("openpyxl")
    wb = openpyxl.Workbook()
    wb.active.title = "Summary"
    wb.active["A1"] = "Prepared for Globex Corporation"
    ws = wb.create_sheet("Globex IO list")
    ws["A1"] = "PT-101"
    src = tmp_path / "io.xlsx"
    wb.save(src)
    pipeline.ingest(src, mode="reversible")
    names = [f.name.lower() for f in Path(pipeline.data_root).rglob("*.csv")]
    assert names and not any("globex" in n for n in names), names


# ---------------------------------------------------------------- 3 --------
def test_tokens_are_stable_across_files_and_reruns(pipeline, tmp_path):
    a = tmp_path / "a.txt"
    b = tmp_path / "b.txt"
    a.write_text("Supplier: Initech Corporation. Buyer: Globex Corporation.\n"
                 "Signed by Margaret Hiddenfield.\n", encoding="utf-8")
    # opposite order, different case and spacing
    b.write_text("GLOBEX  CORPORATION wrote to Initech Corporation. "
                 "Margaret Hiddenfield replied.\n", encoding="utf-8")
    ra = pipeline.ingest(a, mode="reversible")
    rb = pipeline.ingest(b, mode="reversible")

    def tokens(rep):
        txt = Path(rep.sanitized_md_path).read_text(encoding="utf-8")
        import re
        return re.findall(r"\[[A-Z_]+_\d+\]", txt.split("-->", 1)[1])

    ta, tb = tokens(ra), tokens(rb)
    v = pipeline._get_vault()
    map_a = {t: v.resolve(t).lower() for t in ta}
    map_b = {t: " ".join(v.resolve(t).lower().split()) for t in tb}
    # one value -> one token, whichever file and order it appears in
    inv = {}
    for t, val in list(map_a.items()) + list(map_b.items()):
        val = " ".join(val.split())
        inv.setdefault(val, set()).add(t)
    assert all(len(ts) == 1 for ts in inv.values()), inv
    # re-running a file keeps its tokens exactly
    again = pipeline.ingest(a, mode="reversible")
    assert tokens(again) == ta


def test_same_value_keeps_its_token_when_its_type_changes(tmp_path):
    from sanitizer.sanitize.vault import Vault
    v = Vault(tmp_path / "v.db", tmp_path / "v.key")
    t1 = v.get_or_create_token("ORGANIZATION", "Globex Corporation")
    # later the user adds it as an always-redact term, or NER calls it a
    # PERSON on a noisy page: still the same party, still the same token
    assert v.get_or_create_token("CUSTOM_TERM", "globex  corporation") == t1
    assert v.get_or_create_token("PERSON", "Globex Corporation") == t1
    assert v.get_or_create_token("ORGANIZATION", "Initech") != t1
    v.close()


# ---------------------------------------------------------------- 4 --------
def test_ocr_quality_check(tmp_path):
    from PIL import Image
    from sanitizer.convert.ocr import assess_ocr_text
    page = tmp_path / "page.png"
    Image.new("RGB", (1200, 1600), "white").save(page)
    logo = tmp_path / "logo.png"
    Image.new("RGB", (120, 60), "white").save(logo)
    assert assess_ocr_text("", page) == "no readable text"
    assert "almost no" in assess_ocr_text("|| ~ 4", page)
    assert "garbled" in assess_ocr_text(
        "Rlvx qwtz mnpq Xkcd brrt vvfl zzqp Lmnq trqx hjkl", page)
    assert assess_ocr_text(
        "The contractor shall replace the feed pump and both isolation "
        "valves before the plant restarts.", page) is None
    assert assess_ocr_text("", logo) is None   # small images: no noise


def test_photo_of_monitor_warns_instead_of_silent_zero(pipeline, tmp_path,
                                                       monkeypatch):
    from PIL import Image
    src = tmp_path / "monitor_photo.jpg"
    Image.new("RGB", (1600, 1200), (40, 40, 60)).save(src)
    soup = "rlvx qwtz mnpq xkcd brrt vvfl zzqp lmnq trqx hjkl"
    monkeypatch.setattr("sanitizer.pipeline.get_ocr",
                        lambda: ("fake", lambda p: soup))
    monkeypatch.setattr("sanitizer.convert.ocr.run_ocr", lambda p: soup)
    monkeypatch.setattr("sanitizer.convert.converter._ocr_image",
                        lambda p: soup)
    rep = pipeline.ingest(src, mode="destructive", ocr=True)
    text = " ".join(rep.warnings).lower()
    assert "low-quality ocr" in text and "garbled" in text
    assert "no sensitive data was found" in text
