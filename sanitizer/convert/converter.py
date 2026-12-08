"""Convert source documents to Markdown and extract embedded images.

Design goals:
  * Handle the common office/PDF/image formats.
  * Degrade gracefully when an optional engine (Tesseract OCR, a specific
    parser) is missing — never hard-fail the whole ingest.
  * Return raw (UN-sanitized) markdown + image paths. Sanitization happens
    in a separate stage so this module stays dumb about PII.

Image extraction strategy per type:
  * PDF   -> pypdfium2 (PDFium) extracts embedded raster images.
  * DOCX/PPTX/XLSX -> images live under the zip's media folder; copy them.
  * Image files -> the file itself is the image; markdown = OCR text.
"""
from __future__ import annotations

import re
import shutil
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

SUPPORTED_EXTS = {
    ".pdf", ".docx", ".doc", ".pptx", ".ppt", ".xlsx", ".xls",
    ".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".gif",
    ".html", ".htm", ".txt", ".md", ".csv", ".json", ".rtf", ".epub",
}

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".gif"}
ZIP_OFFICE_EXTS = {".docx", ".pptx", ".xlsx"}


@dataclass
class ConversionResult:
    title: str
    markdown: str
    images: list[Path] = field(default_factory=list)   # extracted image files
    warnings: list[str] = field(default_factory=list)
    engine: str = ""
    encoding: str = "utf-8"                       # detected source encoding
    sheets: dict = field(default_factory=dict)    # sheet name -> flat CSV text


def _read_text_smart(path: Path) -> tuple[str, str]:
    """Decode a text file, detecting the real encoding.

    RSLogix CSVs are often latin-1; FactoryTalk .par files are UTF-16. Reading
    those as UTF-8 silently corrupts identifiers, so: BOM first, strict UTF-8
    next, charset detection after that, latin-1 as last resort. Returns
    (text, encoding_name); all outputs are written back as UTF-8.
    """
    data = path.read_bytes()
    if data.startswith(b"\xff\xfe") or data.startswith(b"\xfe\xff"):
        return data.decode("utf-16"), "utf-16"
    if data.startswith(b"\xef\xbb\xbf"):
        return data.decode("utf-8-sig"), "utf-8-sig"
    try:
        return data.decode("utf-8"), "utf-8"
    except UnicodeDecodeError:
        pass
    try:
        from charset_normalizer import from_bytes
        best = from_bytes(data).best()
        if best and best.encoding:
            return str(best), best.encoding
    except Exception:  # noqa: BLE001
        pass
    return data.decode("latin-1", errors="replace"), "latin-1"


def _xlsx_sheets_csv(source: Path) -> dict[str, str]:
    """Every sheet of a workbook as flat CSV text (blank cells preserved)."""
    import csv
    import io
    from openpyxl import load_workbook

    wb = load_workbook(source, read_only=True, data_only=True)
    out: dict[str, str] = {}
    try:
        for ws in wb.worksheets:
            buf = io.StringIO()
            w = csv.writer(buf, lineterminator="\n")
            for row in ws.iter_rows(values_only=True):
                w.writerow(["" if v is None else v for v in row])
            out[ws.title] = buf.getvalue()
    finally:
        wb.close()
    return out


def convert_document(source: Path, images_out_dir: Path,
                     on_progress=None, *,
                     min_image_dim: int = 64,
                     max_images: int = 200) -> ConversionResult:
    """Convert *source* to markdown; write extracted images into *images_out_dir*.

    on_progress(done, total) is called during PDF text extraction (per page).
    Only images at least *min_image_dim* px on both sides are extracted (tiny
    decorative fragments can't hold readable PII), capped at *max_images*.
    """
    source = Path(source)
    images_out_dir = Path(images_out_dir)
    ext = source.suffix.lower()
    images_out_dir.mkdir(parents=True, exist_ok=True)
    warnings: list[str] = []

    if ext not in SUPPORTED_EXTS:
        warnings.append(f"Unrecognized extension '{ext}'; attempting best-effort text read.")

    # 1) Markdown text ----------------------------------------------------
    markdown, engine, w, encoding = _to_markdown(source, ext, on_progress)
    warnings.extend(w)

    # 1a) text the Markdown engine leaves out ----------------------------
    # MarkItDown (mammoth) drops Word headers, footers and comments, and
    # Excel page headers/footers and cell notes. That is exactly where a
    # client or plant name tends to live ("ACME Industries - Plant 7" on
    # every page). Dropping it is not a leak by itself, but then the name is
    # never learned, so it survives wherever else it is written. Pull that
    # text in so it is checked (and remembered) like the body.
    if ext in {".docx", ".xlsx", ".xlsm", ".pptx"}:
        try:
            side = _office_side_text(source, markdown)
            if side:
                markdown = (markdown.rstrip() + "\n\n"
                            "# Headers, footers, comments and notes\n\n"
                            + side + "\n")
        except Exception as e:  # noqa: BLE001
            warnings.append(f"Header/footer extraction failed: {e}")

    # 1b) flat CSV sheets (line-oriented artifacts for AI grep access) ----
    sheets: dict[str, str] = {}
    if ext == ".csv":
        sheets[source.stem] = markdown          # csv passes through as-is
    elif ext in {".xlsx", ".xlsm"}:
        try:
            sheets = _xlsx_sheets_csv(source)
        except Exception as e:  # noqa: BLE001
            warnings.append(f"Sheet-to-CSV extraction failed: {e}")

    # 2) Images -----------------------------------------------------------
    images: list[Path] = []
    try:
        if ext == ".pdf":
            images, imeta = _extract_pdf_images(
                source, images_out_dir, min_dim=min_image_dim, max_images=max_images)
            if imeta["skipped_small"]:
                warnings.append(
                    f"Skipped {imeta['skipped_small']} tiny/mask images "
                    f"(< {min_image_dim}px) that can't contain readable PII; "
                    f"extracted {imeta['extracted']} of {imeta['found']}.")
            if imeta["capped"]:
                warnings.append(
                    f"Image cap reached: only the first {max_images} qualifying "
                    f"images were redacted (raise max_images_per_doc to change).")
            # Scanned / image-only PDF: no real text AND no extractable page
            # image. Render the pages so OCR has something to read, otherwise
            # the document comes out silently empty.
            if not images and len(_strip_page_markers(markdown)) < 64:
                rendered = _render_pdf_pages(
                    source, images_out_dir, max_pages=max_images)
                if rendered:
                    images = rendered
                    warnings.append(
                        f"Document has no embedded text or images — rendered "
                        f"{len(rendered)} page(s) to images for OCR (this looks "
                        f"like a scanned document; OCR must be enabled to read "
                        f"it).")
        elif ext in ZIP_OFFICE_EXTS:
            images = _extract_zip_media(source, images_out_dir, max_images=max_images)
        elif ext in IMAGE_EXTS:
            dest = images_out_dir / source.name
            shutil.copy2(source, dest)
            images = [dest]
            if not markdown.strip():
                ocr = _ocr_image(dest)
                if ocr:
                    markdown = ocr
                    engine = engine or "tesseract-ocr"
    except Exception as e:  # noqa: BLE001 - image extraction must never kill ingest
        warnings.append(f"Image extraction failed: {e}")

    title = _guess_title(markdown, source)
    return ConversionResult(
        title=title, markdown=markdown, images=images,
        warnings=warnings, engine=engine, encoding=encoding, sheets=sheets,
    )


# ----------------------------------------------------------------------
#  Markdown extraction
# ----------------------------------------------------------------------
def _to_markdown(source: Path, ext: str,
                 on_progress=None) -> tuple[str, str, list[str], str]:
    """Returns (text, engine, warnings, detected_source_encoding)."""
    warnings: list[str] = []

    # Plain text-ish formats: read directly with encoding detection.
    if ext in {".txt", ".md", ".csv", ".json", ".par"}:
        try:
            if on_progress:
                on_progress(1, 1)
            text, enc = _read_text_smart(source)
            if enc not in ("utf-8", "utf-8-sig"):
                warnings.append(f"Source encoding was {enc}; converted to UTF-8.")
            return text, "text", warnings, enc
        except Exception as e:  # noqa: BLE001
            warnings.append(f"Direct read failed: {e}")

    # PDFs: pdfium FIRST — it extracts text 10-50x faster than pdfminer
    # (which MarkItDown uses) and streams page-by-page for live progress.
    # We only fall back to MarkItDown if a PDF yields little/no text (scanned).
    if ext == ".pdf":
        text, w = _pdf_text_pdfium(source, on_progress)
        warnings.extend(w)
        # AcroForm field values live in a separate annotation layer that the
        # positional text extractor dumps away from their labels (so a form
        # reads "Pay Rate:" blank up top and "60.00" orphaned far below). Pull
        # the form fields out properly and append them as paired label: value
        # lines — this is what keeps "Zip: 27127" and "Pay Rate: 60.00"
        # together so the recognizers (and the AI) can use the pairing.
        form = _pdf_form_fields(source)
        if form:
            text = (text + "\n\n" + form) if text.strip() else form
        if len(text.strip()) >= 20:
            return text, "pdfium", warnings, "utf-8"
        warnings.append("PDF had little extractable text (scanned?); trying MarkItDown/OCR.")

    # Image files carry no text layer: their text comes from OCR only.
    # (MarkItDown would return EXIF metadata, and the raw-bytes fallback
    # below would "extract" binary garbage — either would make an unread
    # scan look like a document that had been checked.)
    if ext in IMAGE_EXTS:
        if on_progress:
            on_progress(1, 1)
        return "", "", warnings, "utf-8"

    # MarkItDown handles docx/pptx/xlsx/html/epub/... (and scanned-PDF fallback).
    try:
        from markitdown import MarkItDown

        md = MarkItDown()
        result = md.convert(str(source))
        text = getattr(result, "text_content", None) or getattr(result, "markdown", "")
        if on_progress:
            on_progress(1, 1)
        if text and text.strip():
            return text, "markitdown", warnings, "utf-8"
        warnings.append("MarkItDown returned empty content; trying fallback.")
    except Exception as e:  # noqa: BLE001
        warnings.append(f"MarkItDown unavailable/failed: {e}")

    # Last resort: raw bytes decoded loosely — but only if the file actually
    # IS text. Decoding a binary file (a scan, an unsupported format) yields
    # garbage that would be indexed as if it were the checked document.
    try:
        head = source.read_bytes()[:8192]
        if ext == ".pdf" or b"\x00" in head or (head and sum(
                b < 9 or 13 < b < 32 for b in head) > 0.05 * len(head)):
            warnings.append("No text layer could be extracted.")
            return "", "none", warnings, "utf-8"
        text, enc = _read_text_smart(source)
        return text, "raw", warnings, enc
    except Exception as e:  # noqa: BLE001
        warnings.append(f"Could not extract any text: {e}")
        return "", "none", warnings, "utf-8"


def _pdf_decode(x) -> str:
    """Decode a PDF string/name object to text (handles UTF-16 BOM and names)."""
    if x is None:
        return ""
    if isinstance(x, bytes):
        if x[:2] in (b"\xfe\xff", b"\xff\xfe"):
            try:
                return x.decode("utf-16").strip()
            except Exception:  # noqa: BLE001
                pass
        try:
            return x.decode("utf-8").strip()
        except Exception:  # noqa: BLE001
            return x.decode("latin-1", "replace").strip()
    try:
        from pdfminer.psparser import PSLiteral
        if isinstance(x, PSLiteral):
            return str(x.name).strip()
    except Exception:  # noqa: BLE001
        pass
    return str(x).strip()


def _pdf_form_fields(source: Path) -> str:
    """Extract AcroForm fields as paired 'label: value' lines using pdfminer
    (bundled, MIT-licensed — no AGPL dependency).

    Positional PDF text extraction scatters form field *values* away from their
    *labels*; reading the form dictionary keeps them paired regardless of page
    layout. Hierarchical fields are flattened to 'Parent.Child'. Only filled
    fields are emitted. Returns '' when pdfminer is missing or there's no form.
    """
    try:
        from pdfminer.pdfdocument import PDFDocument
        from pdfminer.pdfparser import PDFParser
        from pdfminer.pdftypes import resolve1
    except Exception:  # noqa: BLE001
        return ""
    lines: list[str] = []
    seen: set[str] = set()

    def walk(ref, prefix):
        try:
            f = resolve1(ref)
        except Exception:  # noqa: BLE001
            return
        if not isinstance(f, dict):
            return
        name = _pdf_decode(f.get("T"))
        full = (prefix + "." + name) if (prefix and name) else (name or prefix)
        # A field can carry BOTH its value (V) and Kids (its widget
        # annotations), so read the value HERE rather than only at leaves.
        try:
            val = resolve1(f.get("V"))
        except Exception:  # noqa: BLE001
            val = f.get("V")
        label, value = (full or name).strip(), _pdf_decode(val)
        if value and label:
            key = f"{label}={value}"
            if key not in seen:
                seen.add(key)
                lines.append(f"- {label}: {value}")
        # Recurse only into true sub-fields (kids with their own name T) —
        # skip the widget-only kids that just position the field on the page.
        try:
            for k in resolve1(f.get("Kids")) or []:
                kf = resolve1(k)
                if isinstance(kf, dict) and kf.get("T") is not None:
                    walk(k, full)
        except Exception:  # noqa: BLE001
            pass

    try:
        with open(source, "rb") as fh:
            doc = PDFDocument(PDFParser(fh))
            root = resolve1(doc.catalog)
            acro = resolve1(root.get("AcroForm")) if isinstance(root, dict) else None
            fields = resolve1(acro.get("Fields")) if isinstance(acro, dict) else None
            for ref in fields or []:
                walk(ref, "")
    except Exception:  # noqa: BLE001
        return ""
    if not lines:
        return ""
    return "## Form fields\n\n" + "\n".join(lines)


def _looks_garbled(text: str, sample: int = 8000) -> bool:
    """Heuristic: does this extracted text look like broken OCR / a bad text
    layer rather than real prose? Conservative — only fires on strong signals,
    so clean technical text (tag names, part numbers) is never flagged.

    Signals: too few alphabetic tokens contain a vowel, or too many tokens have
    long consonant runs (classic OCR garble like 'cartxiCi', 'LOAHIHtChecfc').
    """
    import re as _re
    s = _re.sub(r"=====[^\n]*=====", " ", text[:sample])
    toks = _re.findall(r"[A-Za-z]{3,}", s)
    if len(toks) < 40:
        return False
    vowel = sum(1 for t in toks if _re.search(r"[aeiouy]", t.lower()))
    weird = sum(1 for t in toks
                if _re.search(r"[bcdfghjklmnpqrstvwxz]{4,}", t.lower()))
    return (vowel / len(toks) < 0.62) or (weird / len(toks) > 0.28)


def _pdf_text_pdfium(source: Path, on_progress=None) -> tuple[str, list[str]]:
    """Fast page-by-page PDF text extraction via pypdfium2 (PDFium engine,
    permissive license), with progress."""
    warnings: list[str] = []
    try:
        import pypdfium2 as pdfium
    except Exception as e:  # noqa: BLE001
        warnings.append(f"pypdfium2 unavailable: {e}")
        return "", warnings
    try:
        parts: list[str] = []
        pdf = pdfium.PdfDocument(str(source))
        try:
            n = len(pdf)
            for i in range(n):
                page = pdf[i]
                tp = page.get_textpage()
                try:
                    # Page markers make every grep hit citable ("PAGE 450").
                    parts.append(f"===== PAGE {i + 1} =====\n"
                                 + tp.get_text_bounded())
                finally:
                    tp.close()
                    page.close()
                if on_progress:
                    on_progress(i + 1, n)
        finally:
            pdf.close()
        return "\n\n".join(parts).strip(), warnings
    except Exception as e:  # noqa: BLE001
        warnings.append(f"PDF text extraction failed: {e}")
        return "", warnings


def _strip_page_markers(md: str) -> str:
    """Drop the '===== PAGE n =====' citation markers so the remaining text
    can be measured — a scanned PDF has markers but no actual text."""
    return re.sub(r"=====\s*PAGE\s+\d+\s*=====", "", md or "").strip()


def _render_pdf_pages(source: Path, out_dir: Path, *,
                      max_pages: int = 200, scale: float = 2.78) -> list[Path]:
    """Render each PDF page to a PNG for OCR.

    Last-resort path for scanned / image-only PDFs whose pages are not stored
    as extractable image objects (they may be drawn via content streams or an
    encoding PDFium won't hand back as a bitmap). scale 2.78 ≈ 200 DPI
    (72 * 2.78). Without this, a pure scan yields neither text nor images and
    comes out silently empty.
    """
    try:
        import pypdfium2 as pdfium
    except Exception:  # noqa: BLE001
        return []
    saved: list[Path] = []
    stem = source.stem
    try:
        pdf = pdfium.PdfDocument(str(source))
        try:
            n = min(len(pdf), max_pages)
            for i in range(n):
                page = pdf[i]
                try:
                    pil = page.render(scale=scale).to_pil()
                    if pil.mode not in ("RGB", "L"):
                        pil = pil.convert("RGB")
                    dest = out_dir / f"{stem}_page{i + 1:04d}.png"
                    pil.save(dest)
                    saved.append(dest)
                finally:
                    page.close()
        finally:
            pdf.close()
    except Exception:  # noqa: BLE001 - rendering must never kill ingest
        return saved
    return saved


# ----------------------------------------------------------------------
#  Image extraction
# ----------------------------------------------------------------------
def _extract_pdf_images(source: Path, out_dir: Path, *,
                        min_dim: int = 64, max_images: int = 200):
    """Extract embedded raster images worth redacting.

    Drawing-heavy PDFs reference tens of thousands of tiny image fragments
    (hatch tiles, stipple patterns, 1-bit masks). None can hold readable text,
    so we skip anything smaller than *min_dim* on either side or stored at 1
    bit-per-pixel, and cap the total at *max_images*. Filtering uses the cheap
    image metadata and never decodes pixels for a rejected image; duplicates
    (the same image placed on many pages) are dropped by content hash.
    """
    import hashlib

    import pypdfium2 as pdfium
    import pypdfium2.raw as pdfium_c

    saved: list[Path] = []
    stem = source.stem
    found = skipped_small = 0
    capped = False
    seen: set[str] = set()
    pdf = pdfium.PdfDocument(str(source))
    try:
        for page_index in range(len(pdf)):
            page = pdf[page_index]
            try:
                for obj in page.get_objects(
                        filter=(pdfium_c.FPDF_PAGEOBJ_IMAGE,)):
                    found += 1
                    try:
                        m = obj.get_metadata()
                        width, height = m.width or 0, m.height or 0
                        bpp = m.bits_per_pixel or 0
                    except Exception:  # noqa: BLE001
                        continue
                    # Tiny fragment -> cannot carry readable text. NOTE: 1-bit
                    # depth was previously skipped as a "mask", but full-page
                    # SCANNED documents are almost always 1-bit bilevel (CCITT
                    # G4 / JBIG2) — that rule silently dropped every page of a
                    # scanned book, producing an empty document. The size gate
                    # below still removes stipple tiles and small mask
                    # fragments regardless of bit depth.
                    if (0 < width < min_dim) or (0 < height < min_dim):
                        skipped_small += 1
                        continue
                    if len(saved) >= max_images:
                        capped = True
                        continue  # keep counting `found`, but stop extracting
                    try:
                        pil = obj.get_bitmap(render=False).to_pil()
                        if pil.mode not in ("RGB", "L"):
                            pil = pil.convert("RGB")
                        digest = hashlib.sha1(pil.tobytes()).hexdigest()
                        if digest in seen:  # same image reused on other pages
                            found -= 1
                            continue
                        seen.add(digest)
                        dest = (out_dir /
                                f"{stem}_p{page_index + 1}_i{digest[:8]}.png")
                        pil.save(dest)
                        saved.append(dest)
                    except Exception:  # noqa: BLE001
                        continue
            finally:
                page.close()
    finally:
        pdf.close()
    meta = {"found": found, "extracted": len(saved),
            "skipped_small": skipped_small, "capped": capped}
    return saved, meta


def _extract_zip_media(source: Path, out_dir: Path, *,
                       max_images: int = 200) -> list[Path]:
    """Office formats are zip archives; images live under */media/."""
    saved: list[Path] = []
    stem = source.stem
    with zipfile.ZipFile(source) as zf:
        for name in zf.namelist():
            if len(saved) >= max_images:
                break
            lower = name.lower()
            if "/media/" in lower and Path(lower).suffix in IMAGE_EXTS:
                data = zf.read(name)
                dest = out_dir / f"{stem}_{Path(name).name}"
                # avoid clobbering same-named media across parts
                i = 1
                while dest.exists():
                    dest = out_dir / f"{stem}_{i}_{Path(name).name}"
                    i += 1
                dest.write_bytes(data)
                saved.append(dest)
    return saved


_W_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_A_NS = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
_S_NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
_XL_HF = re.compile(r"&(?:\d+|[LCRPNDTZFAGHEBISUXY]|\"[^\"]*\"|K[0-9A-Fa-f]{6})")


def _norm_cmp(t: str) -> str:
    return re.sub(r"[^0-9a-z]+", "", t.lower())


def _office_side_text(source: Path, markdown: str) -> str:
    """Text of an Office file that the Markdown conversion did not include:
    Word headers/footers/comments/text boxes, Excel page headers/footers
    and cell notes, PowerPoint text the slide dump missed. Paragraphs that
    already appear in *markdown* are skipped, so nothing is duplicated."""
    import xml.etree.ElementTree as ET

    have = _norm_cmp(markdown)
    seen: set[str] = set()
    out: list[str] = []

    def add(text: str) -> None:
        text = " ".join(text.split())
        key = _norm_cmp(text)
        if len(key) < 2 or key in seen or key in have:
            return
        seen.add(key)
        out.append(text)

    with zipfile.ZipFile(source) as zf:
        names = zf.namelist()
        for name in names:
            low = name.lower()
            if not low.endswith(".xml"):
                continue
            if low.startswith("word/") and (
                    low == "word/document.xml"
                    or re.match(r"word/(header|footer)\d*\.xml$", low)
                    or low in ("word/comments.xml", "word/footnotes.xml",
                               "word/endnotes.xml")):
                root = ET.fromstring(zf.read(name))
                for para in root.iter(_W_NS + "p"):
                    # a text box nested in a paragraph is also visited as
                    # its own paragraph; duplicates are dropped by add()
                    add("".join(t.text or "" for t in para.iter(_W_NS + "t")))
            elif re.match(r"xl/worksheets/sheet\d*\.xml$", low):
                root = ET.fromstring(zf.read(name))
                for hf in root.iter(_S_NS + "headerFooter"):
                    for part in hf:
                        if part.text:
                            add(_XL_HF.sub(" ", part.text))
            elif re.match(r"xl/(comments\d*|comments/comment\d*|threadedcomments/.*)\.xml$", low):
                root = ET.fromstring(zf.read(name))
                for el in root.iter():
                    if el.tag.endswith("}t") or el.tag.endswith("}text"):
                        add("".join(el.itertext()))
            elif re.match(r"ppt/(slides/slide|notesslides/notesslide|"
                          r"comments/comment)\d*\.xml$", low):
                root = ET.fromstring(zf.read(name))
                for para in root.iter(_A_NS + "p"):
                    add("".join(t.text or "" for t in para.iter(_A_NS + "t")))
                for el in root.iter():
                    if el.tag.endswith("}text") and el.text:
                        add(el.text)
    return "\n\n".join(out)


def _ocr_image(path: Path) -> str:
    try:
        from .ocr import run_ocr

        return run_ocr(path)
    except Exception:  # noqa: BLE001 - OCR optional
        return ""


# ----------------------------------------------------------------------
def _guess_title(markdown: str, source: Path) -> str:
    for line in markdown.splitlines():
        s = line.strip().lstrip("#").strip()
        if s and not s.startswith("====="):   # skip page markers
            return s[:120]
    return source.stem
