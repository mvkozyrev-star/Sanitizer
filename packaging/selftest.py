r"""Package self-test, run by build.ps1 with the BUNDLED interpreter.

Proves the packaged app carries everything it loads at runtime, including
the pieces imported lazily (OCR, semantic search, Office converters).
Usage:  <pkg>\python\python.exe selftest.py <pkg>\app [--strict]
Exit code 0 = complete. With --strict (Store build) optional gaps fail too.
"""
import importlib
import sys
from pathlib import Path

app = Path(sys.argv[1]).resolve()
strict = "--strict" in sys.argv
sys.path.insert(0, str(app))

# module -> what stops working without it
REQUIRED = {
    "fastapi": "web app", "uvicorn": "web app", "jinja2": "web app",
    "multipart": "file upload", "yaml": "configuration",
    "cryptography": "token vault", "requests": "update check / downloads",
    "charset_normalizer": "text file decoding",
    "markitdown": "document conversion", "pypdfium2": "PDF text and rendering",
    "pdfminer": "PDF form fields", "pdfplumber": "PDF tables",
    "openpyxl": "Excel files", "mammoth": "Word files", "pptx": "PowerPoint files",
    "PIL": "images", "numpy": "OCR and semantic search",
    "cv2": "scan clean-up before OCR", "pytesseract": "OCR",
    "presidio_analyzer": "detection", "presidio_anonymizer": "detection",
    "presidio_image_redactor": "image redaction", "spacy": "detection",
    "tldextract": "web address detection",
    "onnxruntime": "semantic search", "tokenizers": "semantic search",
    "mcp": "MCP server", "tkinter": "folder pickers",
}
if sys.platform == "win32":
    REQUIRED.update({"win32com": "shortcuts / Office", "win32gui": "window handling"})

problems, warnings = [], []
for mod, use in sorted(REQUIRED.items()):
    try:
        importlib.import_module(mod)
    except Exception as e:  # noqa: BLE001
        problems.append(f"{mod} ({use}): {type(e).__name__}: {e}")

# spaCy language model
try:
    import spacy.util
    models = [m for m in ("en_core_web_lg", "en_core_web_md", "en_core_web_sm")
              if spacy.util.is_package(m)]
    if not models:
        problems.append("no spaCy English model (run: python -m spacy download en_core_web_lg)")
    elif "en_core_web_lg" not in models:
        warnings.append(f"spaCy large model missing; only {models} bundled (lower accuracy)")
except Exception as e:  # noqa: BLE001
    problems.append(f"spaCy model check: {e}")

# the app's own lazily-loaded parts
try:
    from sanitizer.sanitize.text_redactor import _dict_words
    if len(_dict_words()) < 100000:
        problems.append("word list words_en.txt.gz missing from sanitizer\\sanitize")
except Exception as e:  # noqa: BLE001
    problems.append(f"sanitizer package: {type(e).__name__}: {e}")
try:
    from sanitizer import semantic
    st = semantic.status()
    if not st.get("model_downloaded"):
        warnings.append("semantic model not bundled (app\\models\\bge-small-en-v1.5)")
    elif st.get("ready"):
        semantic.embed_texts(["self test"])      # really runs the model
except Exception as e:  # noqa: BLE001
    problems.append(f"semantic search: {type(e).__name__}: {e}")
try:
    from sanitizer.convert import ocr
    name = ocr.ocr_engine_name()
    if name != "tesseract":
        warnings.append("Tesseract OCR engine not bundled (app\\tesseract); "
                        f"OCR engine is {name!r}: " + "; ".join(ocr.ocr_probe_errors()))
except Exception as e:  # noqa: BLE001
    problems.append(f"OCR: {type(e).__name__}: {e}")

for w in warnings:
    print("  [warn] " + w)
for p in problems:
    print("  [MISSING] " + p)
if problems or (strict and warnings):
    print("Self-test FAILED")
    sys.exit(1)
print("Self-test OK: all runtime components present")
