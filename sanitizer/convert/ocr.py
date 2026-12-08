"""OCR backends for reading text out of drawings/images / scanned pages.

Purpose: text drawn inside images (equipment tags, callouts, title blocks,
scanned pages) is APPENDED to the document's markdown before sanitization, so
it gets redacted like any other text and lands in the searchable index.

Backends:
  1. Tesseract 5 (LSTM) — strongest CPU engine on printed / multi-column text,
     which is what scanned manuals and contracts are. DEFAULT.
  2. RapidOCR (ONNX)    — selectable; fine for short drawing labels.

A preprocessing pass (grayscale, upscale, denoise, deskew, binarize) runs before
OCR by default — the single biggest accuracy lever on old / photographed scans.

Everything runs locally. If no backend is available, OCR is skipped with a
warning so ingestion never fails because of it.
"""
from __future__ import annotations

import os
import re
import tempfile
from pathlib import Path

_ENGINE: tuple[str, object] | None = None
_PROBED = False
_PROBE_ERRORS: list[str] = []
_PROBE_TRACES: list[str] = []

# Runtime preference (set from Settings via configure_ocr); changing it clears
# the cached engine so the next OCR picks up the new choice.
_PREF = {"engine": "auto", "preprocess": True}

MAX_OCR_CHARS_PER_IMAGE = 20_000
MIN_CONFIDENCE = 0.5


def configure_ocr(engine: str | None = None, preprocess: bool | None = None):
    """Set the OCR engine preference and preprocessing toggle (from Settings).

    engine: "auto" | "tesseract" | "rapidocr". "auto" prefers Tesseract.
    """
    global _ENGINE, _PROBED
    changed = False
    if engine is not None and engine != _PREF["engine"]:
        _PREF["engine"] = engine
        changed = True
    if preprocess is not None and bool(preprocess) != _PREF["preprocess"]:
        _PREF["preprocess"] = bool(preprocess)
    if changed:
        _ENGINE = None
        _PROBED = False


# ----------------------------------------------------------------------
#  Image preprocessing (OpenCV) — biggest accuracy win on degraded scans
# ----------------------------------------------------------------------
def _deskew(gray):
    import cv2
    import numpy as np
    inv = cv2.bitwise_not(gray)
    thr = cv2.threshold(inv, 0, 255, cv2.THRESH_BINARY | cv2.THRESH_OTSU)[1]
    coords = np.column_stack(np.where(thr > 0))
    if coords.shape[0] < 50:
        return gray
    angle = cv2.minAreaRect(coords)[-1]
    angle = -(90 + angle) if angle < -45 else -angle
    if abs(angle) < 0.3 or abs(angle) > 20:   # ignore noise & implausible skews
        return gray
    h, w = gray.shape
    m = cv2.getRotationMatrix2D((w / 2, h / 2), angle, 1.0)
    return cv2.warpAffine(gray, m, (w, h), flags=cv2.INTER_CUBIC,
                          borderMode=cv2.BORDER_REPLICATE)


def _preprocess_to_temp(path: Path) -> Path | None:
    """Return a temp PNG of the preprocessed image, or None to use the original.

    Pipeline: grayscale -> upscale small images to ~300 DPI equivalent ->
    denoise -> deskew -> adaptive/Otsu binarize. Fail-safe: any error returns
    None so OCR falls back to the untouched image.
    """
    try:
        import cv2
        img = cv2.imread(str(path), cv2.IMREAD_GRAYSCALE)
        if img is None:
            return None
        h, w = img.shape[:2]
        longest = max(h, w)
        # upscale small scans so glyphs are ~30+ px tall (helps every engine)
        if longest < 1800:
            scale = min(3.0, 1800.0 / max(1, longest))
            img = cv2.resize(img, None, fx=scale, fy=scale,
                             interpolation=cv2.INTER_CUBIC)
        # denoise (removes speckle without eating thin strokes), then deskew
        img = cv2.fastNlMeansDenoising(img, h=15, templateWindowSize=7,
                                       searchWindowSize=21)
        img = _deskew(img)
        # Otsu global binarize — cleaner than adaptive on scans (adaptive
        # over-speckles noisy pages and hurts OCR); denoise above handles the
        # uneven-lighting cases adaptive would otherwise help.
        img = cv2.threshold(
            img, 0, 255, cv2.THRESH_BINARY | cv2.THRESH_OTSU)[1]
        fd, tmp = tempfile.mkstemp(suffix=".png", prefix="sanz_ocr_")
        os.close(fd)
        if not cv2.imwrite(tmp, img):
            return None
        return Path(tmp)
    except Exception:  # noqa: BLE001 - preprocessing must never break OCR
        return None


# ----------------------------------------------------------------------
#  Engine probes
# ----------------------------------------------------------------------
def _bundled_tesseract():
    """Path to the Tesseract engine bundled with the app (<ROOT>/tesseract),
    or None to fall back to a system install on PATH."""
    try:
        from ..config import ROOT
        exe = ROOT / "tesseract" / "tesseract.exe"
        if exe.exists():
            return exe
    except Exception:  # noqa: BLE001
        pass
    return None


def _try_tesseract():
    try:
        import pytesseract
        from PIL import Image

        # Prefer the engine bundled with the app so it works on machines with
        # no system Tesseract install (the packaged Store build).
        exe = _bundled_tesseract()
        if exe is not None:
            pytesseract.pytesseract.tesseract_cmd = str(exe)
            tessdata = exe.parent / "tessdata"
            if tessdata.exists():
                os.environ.setdefault("TESSDATA_PREFIX", str(tessdata))

        pytesseract.get_tesseract_version()  # raises if binary missing

        def run(path: Path) -> str:
            # --oem 1 = LSTM engine; --psm 3 = full-page auto segmentation.
            return pytesseract.image_to_string(
                Image.open(path), config="--oem 1 --psm 3") or ""

        return ("tesseract", run)
    except Exception as e:  # noqa: BLE001
        import traceback
        _PROBE_ERRORS.append(f"tesseract: {type(e).__name__}: {e}")
        _PROBE_TRACES.append("tesseract:\n" + traceback.format_exc())
        return None


def _try_rapidocr():
    try:
        from rapidocr_onnxruntime import RapidOCR

        engine = RapidOCR()

        def run(path: Path) -> str:
            result, _elapse = engine(str(path))
            if not result:
                return ""
            lines = []
            for item in result:
                try:
                    _box, text, score = item[0], item[1], float(item[2])
                except Exception:  # noqa: BLE001
                    continue
                if text and score >= MIN_CONFIDENCE:
                    lines.append(str(text))
            return "\n".join(lines)

        return ("rapidocr", run)
    except Exception as e:  # noqa: BLE001
        import traceback
        _PROBE_ERRORS.append(f"rapidocr: {type(e).__name__}: {e}")
        _PROBE_TRACES.append("rapidocr:\n" + traceback.format_exc())
        return None


def _engine_order() -> list:
    pref = _PREF.get("engine", "auto")
    probes = {"tesseract": _try_tesseract, "rapidocr": _try_rapidocr}
    if pref == "rapidocr":
        order = ["rapidocr", "tesseract"]
    else:  # auto / tesseract: Tesseract first (strongest CPU engine for docs)
        order = ["tesseract", "rapidocr"]
    return [probes[name] for name in order]


def get_ocr():
    """Return (engine_name, callable) or (None, None) if no backend exists.
    Probed once and cached until configure_ocr() changes the preference."""
    global _ENGINE, _PROBED
    if not _PROBED:
        _PROBED = True
        _PROBE_ERRORS.clear()
        _PROBE_TRACES.clear()
        _ENGINE = None
        for probe in _engine_order():
            got = probe()
            if got:
                _ENGINE = got
                break
    if _ENGINE is None:
        return None, None
    return _ENGINE


def ocr_engine_name() -> str | None:
    name, _ = get_ocr()
    return name


def ocr_probe_errors() -> list[str]:
    """Why OCR is unavailable (empty when an engine works). For diagnostics."""
    get_ocr()
    return list(_PROBE_ERRORS)


def write_probe_report(path) -> None:
    """Full OCR probe report (engine or complete tracebacks) to a file."""
    import sys
    from pathlib import Path as _P
    name, _ = get_ocr()
    lines = [f"python: {sys.version}", f"executable: {sys.executable}",
             f"engine: {name}", f"preference: {_PREF}"]
    lines += _PROBE_TRACES or ["(no probe errors recorded)"]
    p = _P(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("\n\n".join(lines), encoding="utf-8")


def run_ocr(path: Path) -> str:
    """OCR a single image; empty string if no backend or nothing readable.
    Applies the preprocessing pass first when enabled."""
    _name, fn = get_ocr()
    if fn is None:
        return ""
    src = Path(path)
    tmp = _preprocess_to_temp(src) if _PREF.get("preprocess", True) else None
    try:
        text = fn(tmp or src) or ""
        if tmp and not text.strip():
            # preprocessing occasionally over-cleans; retry on the original
            text = fn(src) or ""
        return text[:MAX_OCR_CHARS_PER_IMAGE]
    except Exception:  # noqa: BLE001
        return ""
    finally:
        if tmp:
            try:
                tmp.unlink()
            except Exception:  # noqa: BLE001
                pass



# ----------------------------------------------------------------------
#  OCR quality check
# ----------------------------------------------------------------------
# Below this size an image is a logo, icon or stamp: finding no text in it
# is normal and not worth a warning.
_QA_MIN_SIDE = 300
_QA_MIN_AREA = 400 * 400


def assess_ocr_text(text: str, image_path) -> str | None:
    """Why the OCR result for one image should not be trusted, or None.

    A photo of a monitor, a skewed phone shot or a faint fax OCRs to nothing
    or to letter soup; detection then quietly finds nothing and the page
    looks clean. Flag an image (big enough to hold a page of text) whose OCR
    produced no text, very little text, or mostly non-words."""
    try:
        from PIL import Image
        with Image.open(image_path) as im:
            w, h = im.size
    except Exception:  # noqa: BLE001 - unreadable image: say so
        return "could not be opened for OCR"
    if min(w, h) < _QA_MIN_SIDE or w * h < _QA_MIN_AREA:
        return None
    text = (text or "").strip()
    if not text:
        return "no readable text"
    words = re.findall(r"[A-Za-z]{3,}", text)
    if len(words) < 3:
        return f"almost no readable text ({len(text)} characters)"
    try:
        from ..sanitize.text_redactor import _dict_words
        vocab = _dict_words()
    except Exception:  # noqa: BLE001
        vocab = frozenset()
    if not vocab:
        return None
    known = sum(1 for wd in words if wd.lower() in vocab)
    ratio = known / len(words)
    if len(words) >= 8 and ratio < 0.4:
        return f"text looks garbled ({round(ratio * 100)}% recognisable words)"
    return None
