"""Split sanitized markdown into overlapping, heading-aware chunks for FTS."""
from __future__ import annotations

import re

_HEADING = re.compile(r"^(#{1,6})\s+(.*)$")


def chunk_markdown(text: str, chunk_chars: int = 1200, overlap: int = 150) -> list[dict]:
    if not text or not text.strip():
        return []

    # Group lines under their nearest preceding heading.
    sections: list[tuple[str, str]] = []
    current_heading = ""
    buf: list[str] = []
    for line in text.splitlines():
        m = _HEADING.match(line.strip())
        if m:
            if buf:
                sections.append((current_heading, "\n".join(buf)))
                buf = []
            current_heading = m.group(2).strip()
        else:
            buf.append(line)
    if buf:
        sections.append((current_heading, "\n".join(buf)))
    if not sections:
        sections = [("", text)]

    chunks: list[dict] = []
    idx = 0
    for heading, body in sections:
        body = body.strip()
        if not body:
            continue
        for piece in _split_by_size(body, chunk_chars, overlap):
            chunks.append({"chunk_index": idx, "heading": heading, "content": piece})
            idx += 1
    return chunks


def _split_by_size(text: str, size: int, overlap: int) -> list[str]:
    if len(text) <= size:
        return [text]
    out: list[str] = []
    start = 0
    n = len(text)
    while start < n:
        end = min(start + size, n)
        # try to break on a paragraph/sentence boundary near the end
        if end < n:
            window = text[start:end]
            for sep in ("\n\n", "\n", ". ", " "):
                pos = window.rfind(sep)
                if pos > size * 0.5:
                    end = start + pos + len(sep)
                    break
        out.append(text[start:end].strip())
        if end >= n:
            break
        start = max(end - overlap, start + 1)
    return [c for c in out if c]
