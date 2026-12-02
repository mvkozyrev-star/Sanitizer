"""Local semantic (embedding) search.

Fully offline after a one-time model download: a small quantized ONNX
sentence-embedding model (BAAI bge-small-en-v1.5, ~34 MB) runs on the
onnxruntime already bundled for OCR. No cloud API is ever called with
document content; the only network use is fetching the public model file
once, from the machine Sanitizer runs on.

Vectors live in each project's index.db (chunk_vectors table) next to the
FTS index, so the workspace stays a single self-contained package.
"""
from __future__ import annotations

import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
from .config import HOME as _APP_HOME

# Prefer a model bundled with the app (read-only install ships it so semantic
# search works fully offline); otherwise use the writable home, where
# download_model() can fetch it on demand.
_BUNDLED = ROOT / "models" / "bge-small-en-v1.5"
if (_BUNDLED / "model_quantized.onnx").exists():
    MODEL_DIR = _BUNDLED
else:
    MODEL_DIR = _APP_HOME / "models" / "bge-small-en-v1.5"
MODEL_FILE = MODEL_DIR / "model_quantized.onnx"
TOKENIZER_FILE = MODEL_DIR / "tokenizer.json"

_URLS = {
    MODEL_FILE: "https://huggingface.co/Xenova/bge-small-en-v1.5/resolve/main/onnx/model_quantized.onnx",
    TOKENIZER_FILE: "https://huggingface.co/Xenova/bge-small-en-v1.5/resolve/main/tokenizer.json",
}

DIM = 384
MODEL_NAME = "bge-small-en-v1.5-q"
# bge models embed queries with this prefix for best retrieval quality
QUERY_PREFIX = "Represent this sentence for searching relevant passages: "

_LOCK = threading.Lock()
_TOKENIZER = None
_SESSION = None


def status() -> dict:
    """What's installed / downloaded / ready."""
    out = {"tokenizers": False, "onnxruntime": False,
           "model_downloaded": MODEL_FILE.exists() and TOKENIZER_FILE.exists(),
           "ready": False, "model": MODEL_NAME, "dim": DIM}
    try:
        import tokenizers  # noqa: F401
        out["tokenizers"] = True
    except Exception:  # noqa: BLE001
        pass
    try:
        import onnxruntime  # noqa: F401
        out["onnxruntime"] = True
    except Exception:  # noqa: BLE001
        pass
    out["ready"] = (out["tokenizers"] and out["onnxruntime"]
                    and out["model_downloaded"])
    return out


def available() -> bool:
    return status()["ready"]


def download_model(progress_cb=None) -> None:
    """Fetch the model files once (~35 MB total). Local machine only."""
    import requests

    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    for dest, url in _URLS.items():
        if dest.exists() and dest.stat().st_size > 0:
            continue
        tmp = dest.with_suffix(dest.suffix + ".part")
        with requests.get(url, stream=True, timeout=120) as r:
            r.raise_for_status()
            total = int(r.headers.get("content-length") or 0)
            done = 0
            with open(tmp, "wb") as fh:
                for chunk in r.iter_content(chunk_size=1 << 18):
                    fh.write(chunk)
                    done += len(chunk)
                    if progress_cb and total:
                        progress_cb(dest.name, done, total)
        tmp.replace(dest)


def _load():
    global _TOKENIZER, _SESSION
    with _LOCK:
        if _SESSION is not None:
            return
        from tokenizers import Tokenizer
        import onnxruntime as ort

        tok = Tokenizer.from_file(str(TOKENIZER_FILE))
        tok.enable_truncation(max_length=512)
        _TOKENIZER = tok
        _SESSION = ort.InferenceSession(
            str(MODEL_FILE), providers=["CPUExecutionProvider"])


def embed_texts(texts: list[str], batch_size: int = 32):
    """Embed texts -> (n, DIM) float32, L2-normalized (cosine == dot)."""
    import numpy as np

    _load()
    input_names = {i.name for i in _SESSION.get_inputs()}
    out: list = []
    for i in range(0, len(texts), batch_size):
        batch = [t if t.strip() else " " for t in texts[i:i + batch_size]]
        encs = _TOKENIZER.encode_batch(batch)
        maxlen = max(len(e.ids) for e in encs)
        ids = np.zeros((len(encs), maxlen), dtype=np.int64)
        att = np.zeros((len(encs), maxlen), dtype=np.int64)
        for j, e in enumerate(encs):
            ids[j, :len(e.ids)] = e.ids
            att[j, :len(e.ids)] = e.attention_mask
        feed = {"input_ids": ids, "attention_mask": att}
        if "token_type_ids" in input_names:
            feed["token_type_ids"] = np.zeros_like(ids)
        hidden = _SESSION.run(None, feed)[0]     # (n, seq, DIM)
        vecs = hidden[:, 0]                       # CLS pooling (bge)
        norms = np.linalg.norm(vecs, axis=1, keepdims=True)
        norms[norms == 0] = 1.0
        out.append((vecs / norms).astype(np.float32))
    return np.vstack(out) if out else np.zeros((0, DIM), dtype=np.float32)


def embed_query(query: str):
    return embed_texts([QUERY_PREFIX + query])[0]
