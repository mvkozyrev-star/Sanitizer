"""Redact PII drawn inside images (scrubbing the image files themselves).

Engine selection, in order:
  1. Tesseract (native, word-level boxes) — used automatically if the binary
     is installed on the machine.
  2. RapidOCR (already bundled for OCR-to-index) — plugged into presidio's
     ImageAnalyzerEngine as a custom OCR provider. Boxes are line-level, so
     redaction covers the whole line containing PII (errs on the safe side).

If neither engine is usable, or scrubbing fails, NO output image is written
and a warning is returned: an image that could not be scrubbed never reaches
the AI-visible workspace (fail closed).

The output is a fresh raster (PNG) with no text layer and no metadata (EXIF,
XMP, PNG text chunks): the boxes are burned into the pixels, and nothing
under them survives in the file.

The text analyzer inside the scrubber reuses Sanitizer's own Presidio engine
(same model policy and custom recognizers as text redaction).
"""
from __future__ import annotations

import threading
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class ImageRedactionResult:
    output_path: Path | None
    redacted: bool
    entities: list[str] = field(default_factory=list)
    warning: str = ""
    engine: str = ""


_LOCK = threading.Lock()
_CACHE: dict = {"engine": None, "kind": None, "probed": False}


def _tesseract_ok() -> bool:
    try:
        import pytesseract
        pytesseract.get_tesseract_version()
        return True
    except Exception:  # noqa: BLE001
        return False


def _build_rapidocr_provider():
    """A presidio OCR provider backed by RapidOCR (pytesseract-dict shaped)."""
    import numpy as np
    from presidio_image_redactor import OCR
    from rapidocr_onnxruntime import RapidOCR

    class RapidOcrProvider(OCR):
        def __init__(self):
            self._engine = RapidOCR()

        def perform_ocr(self, image: object, **kwargs) -> dict:
            if hasattr(image, "convert"):
                arr = np.array(image.convert("RGB"))
            else:
                arr = np.array(image)
            result, _elapse = self._engine(arr)
            keys = ("level", "page_num", "block_num", "par_num", "line_num",
                    "word_num", "left", "top", "width", "height", "conf",
                    "text")
            out = {k: [] for k in keys}
            if not result:
                return out
            for i, item in enumerate(result):
                try:
                    box, text, score = item[0], item[1], float(item[2])
                except Exception:  # noqa: BLE001
                    continue
                xs = [p[0] for p in box]
                ys = [p[1] for p in box]
                out["level"].append(5)
                out["page_num"].append(1)
                out["block_num"].append(1)
                out["par_num"].append(1)
                out["line_num"].append(i + 1)
                out["word_num"].append(1)
                out["left"].append(int(min(xs)))
                out["top"].append(int(min(ys)))
                out["width"].append(int(max(xs) - min(xs)))
                out["height"].append(int(max(ys) - min(ys)))
                out["conf"].append(score * 100.0)
                out["text"].append(str(text))
            return out

    return RapidOcrProvider()


def _text_analyzer_engine():
    """Reuse Sanitizer's Presidio engine (config model + custom recognizers)."""
    try:
        from .analyzer import get_analyzer
        pa = get_analyzer()
        return getattr(pa, "_analyzer", None)  # presidio AnalyzerEngine or None
    except Exception:  # noqa: BLE001
        return None


def _get_engine():
    """Build (once) and cache the best available redactor engine."""
    with _LOCK:
        if _CACHE["probed"]:
            return _CACHE["engine"], _CACHE["kind"]
        _CACHE["probed"] = True
        try:
            from presidio_image_redactor import (ImageAnalyzerEngine,
                                                 ImageRedactorEngine)
        except Exception:  # noqa: BLE001
            return None, None

        analyzer_engine = _text_analyzer_engine()
        try:
            if _tesseract_ok():
                iae = (ImageAnalyzerEngine(analyzer_engine=analyzer_engine)
                       if analyzer_engine else ImageAnalyzerEngine())
                _CACHE["engine"] = ImageRedactorEngine(image_analyzer_engine=iae)
                _CACHE["kind"] = "tesseract"
            else:
                provider = _build_rapidocr_provider()
                iae = ImageAnalyzerEngine(analyzer_engine=analyzer_engine,
                                          ocr=provider) \
                    if analyzer_engine else ImageAnalyzerEngine(ocr=provider)
                _CACHE["engine"] = ImageRedactorEngine(image_analyzer_engine=iae)
                _CACHE["kind"] = "rapidocr"
        except Exception:  # noqa: BLE001
            _CACHE["engine"] = None
            _CACHE["kind"] = None
        return _CACHE["engine"], _CACHE["kind"]


def scrub_available() -> tuple[bool, str]:
    """(usable, engine-kind) — whether image scrubbing can actually run."""
    engine, kind = _get_engine()
    return engine is not None, kind or ""


def redact_image(
    src: Path,
    dst: Path,
    *,
    entities: list[str] | None = None,
    score_threshold: float = 0.35,
    fill=(0, 0, 0),
    deny_terms: list[str] | None = None,
) -> ImageRedactionResult:
    """Scrub *src* into *dst*. deny_terms: exact values to box wherever OCR
    reads them (what the text pass removed from the same document)."""
    src, dst = Path(src), Path(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)

    engine, kind = _get_engine()
    if engine is None:
        return ImageRedactionResult(
            None, False,
            warning="No image-scrubbing engine available (Tesseract not "
                    "installed, RapidOCR/presidio unavailable); the image "
                    "was NOT added to the workspace.")

    try:
        from PIL import Image

        image = Image.open(src)
        image.load()
        kwargs = {"fill": fill}
        ents = list(entities) if entities else None
        terms = [t for t in (deny_terms or []) if len(str(t).strip()) >= 2]
        if terms:
            from presidio_analyzer import PatternRecognizer
            kwargs["ad_hoc_recognizers"] = [PatternRecognizer(
                supported_entity="DOCUMENT_VALUE",
                deny_list=sorted(set(terms), key=len, reverse=True))]
            if ents is not None:
                ents.append("DOCUMENT_VALUE")
        if ents:
            kwargs["entities"] = ents
        if score_threshold is not None:
            kwargs["score_threshold"] = score_threshold
        redacted_image = engine.redact(image, **kwargs)
        if redacted_image.mode not in ("RGB", "L"):
            redacted_image = redacted_image.convert("RGB")
        dst = dst.with_suffix(".png")
        clean_pixels(redacted_image).save(dst, format="PNG")
        return ImageRedactionResult(dst, True, entities=list(entities or []),
                                    engine=kind)
    except Exception as e:  # noqa: BLE001
        # On any failure we must NOT ship a possibly-sensitive image.
        try:
            if dst.exists():
                dst.unlink()
        except OSError:
            pass
        return ImageRedactionResult(None, False,
                                    warning=f"Image redaction failed ({e}); "
                                            f"the image was NOT added to the "
                                            f"workspace.",
                                    engine=kind)


def clean_pixels(image):
    """A copy of *image* that carries only pixels: no EXIF/XMP/ICC, no PNG
    text chunks, nothing a viewer hides but a parser can read."""
    from PIL import Image
    fresh = Image.new(image.mode, image.size)
    fresh.paste(image)
    fresh.info = {}
    return fresh
