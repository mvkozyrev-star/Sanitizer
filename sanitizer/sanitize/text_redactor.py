"""Apply redaction to text, in either destructive or reversible mode.

This is engine-agnostic: it takes any analyzer exposing
`.analyze(text, entities, score_threshold) -> [Result(entity_type,start,end,score)]`.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from typing import Optional

from .vault import Vault


@dataclass
class Span:
    entity_type: str
    start: int
    end: int
    text: str
    replacement: str


@dataclass
class RedactionResult:
    text: str
    spans: list[Span] = field(default_factory=list)
    entity_counts: dict[str, int] = field(default_factory=dict)
    mode: str = "reversible"


def _resolve_overlaps(results) -> list:
    """Greedy non-overlapping selection preferring higher score then longer."""
    ordered = sorted(
        results,
        key=lambda r: (r.start, -r.score, -(r.end - r.start)),
    )
    chosen = []
    last_end = -1
    for r in ordered:
        if r.start >= last_end and r.end > r.start:
            chosen.append(r)
            last_end = r.end
    return chosen


def _segment(text: str, max_chars: int) -> list[str]:
    """Split text into <=max_chars pieces on newline boundaries.

    Keeping segments bounded is what lets the app process arbitrarily large
    files on a modest laptop: spaCy's NER memory scales with the length of the
    string it's handed, so we never hand it more than one segment at a time.
    """
    n = len(text)
    if n <= max_chars:
        return [text]
    segments: list[str] = []
    i = 0
    while i < n:
        end = min(i + max_chars, n)
        if end < n:
            nl = text.rfind("\n", i + int(max_chars * 0.5), end)
            if nl != -1:
                end = nl + 1
        segments.append(text[i:end])
        i = end
    return segments


_PRESERVE_COMPILED = None


def _preserve_patterns():
    """Compiled full-match allowlist of engineering identifiers (cached)."""
    global _PRESERVE_COMPILED
    if _PRESERVE_COMPILED is None:
        import re as _re
        from .entities import PRESERVE_ENGINEERING_PATTERNS
        _PRESERVE_COMPILED = [
            _re.compile(r"^(?:%s)$" % p, _re.IGNORECASE)
            for p in PRESERVE_ENGINEERING_PATTERNS
        ]
    return _PRESERVE_COMPILED


import re as _re

# PII shapes that must NEVER be preserved, even when they also fit an
# engineering-identifier pattern (an SSN 123-45-6789 or phone 450-939-0799
# would otherwise pass as a "section number"). Deny wins over allow.
_PII_DENY = [
    _re.compile(r"^\d{3}-\d{2}-\d{4}$"),                              # SSN
    _re.compile(r"^\+?\d{0,3}[\s.\-]?\(?\d{3}\)?[\s.\-]?\d{3}[\s.\-]?\d{4}$"),  # US phone
    _re.compile(r"^(?:\d[ \-]?){13,19}$"),                            # card
    _re.compile(r"^(?:(?:25[0-5]|2[0-4]\d|1?\d?\d)\.){3}"
                r"(?:25[0-5]|2[0-4]\d|1?\d?\d)$"),                    # IPv4
]


def _phone_plausible(span_text: str) -> bool:
    """A real phone number has 7-15 digits and no date separator. Kills the
    common false positives: dates ("05/22"), short task/figure numbers, and
    over-long digit runs that NER occasionally grabs on noisy OCR text."""
    if "/" in span_text:
        return False
    digits = sum(c.isdigit() for c in span_text)
    return 7 <= digits <= 15


# Single-token words NER repeatedly mislabels as a PERSON on OCR'd technical
# / engineering scans. Deliberately EXCLUDES words that are also common given
# names (Mark, Bill, Grant, Will, Chase, Bob, Rob, Guy, Dale) so a real person
# is never dropped — only build-manual verbs and aero/mechanical terms that
# are almost never names. Compared case-insensitively against single tokens.
_PERSON_STOPWORDS = frozenset({
    # build / fabrication imperatives
    "drill", "drilling", "ream", "reams", "reaming", "sand", "sanding",
    "file", "trim", "bend", "rivet", "rivets", "riveting", "weld", "braze",
    "solder", "glue", "clamp", "deburr", "countersink", "chamfer", "torque",
    "tighten", "loosen", "fasten", "install", "insert", "attach", "remove",
    "measure", "position", "fabricate", "assemble", "layout", "scribe",
    "epoxy", "sandpaper", "laminate",
    # document furniture
    "note", "notes", "figure", "table", "section", "detail", "chapter",
    "appendix", "drawing", "plate",
    # aero / mechanical terms
    "chord", "camber", "airfoil", "fuselage", "aileron", "rudder",
    "elevator", "cowling", "longeron", "empennage", "dihedral", "incidence",
    "sine", "cosine", "tangent",
})


def _window_garbled(text: str, start: int, end: int, radius: int = 48) -> bool:
    """True if the span sits inside an OCR-garbled region (equation/table
    pages render as gibberish full of single chars, digits and symbols). Only
    consulted for single-token PERSON hits — a name floating in gibberish is
    almost always gibberish too."""
    lo = max(0, start - radius)
    hi = min(len(text), end + radius)
    window = text[lo:start] + " " + text[end:hi]
    toks = window.split()
    if len(toks) < 4:
        return False  # too little context to judge; don't drop on this basis
    junk = 0
    for t in toks:
        letters = sum(c.isalpha() for c in t)
        if (len(t) == 1 or any(c.isdigit() for c in t)
                or letters < 0.5 * len(t)):
            junk += 1
    return junk > 0.5 * len(toks)


def _person_plausible(text: str, start: int, end: int) -> bool:
    """Reject the dominant PERSON false-positive shapes on OCR'd technical
    scans WITHOUT touching real names:
      * anything with a digit (OCR garble: '54g', '1b')
      * single letters / pure-symbol fragments
      * short all-caps abbreviations (CG, TC, MAC) — never a full name
      * single-token build/aero terms in the stoplist (Drill, Chord, ...)
      * a single token adrift in a garbled region
    Multi-word names ('Robert Hovey') and ordinary mixed-case surnames
    ('Wright', 'Hovey', 'Smith') pass untouched.
    """
    s = text[start:end].strip().strip("()[]{}.,;:\"'’- ").strip()
    if not s:
        return False
    if any(c.isdigit() for c in s):
        return False
    tokens = s.split()
    if len(tokens) >= 2:
        return True  # multi-word name: strong signal, keep
    tok = tokens[0]
    letters = [c for c in tok if c.isalpha()]
    if len(letters) < 2:
        return False
    if len(letters) < 0.6 * len(tok):
        return False
    if tok.isupper() and len(tok) <= 4:
        return False
    if tok.lower() in _PERSON_STOPWORDS:
        return False
    if _window_garbled(text, start, end):
        return False
    return True


# ---- case-normalized NER recall pass ---------------------------------
# spaCy NER is trained on normal-case prose and misses ALL-CAPS names, which
# are exactly how forms print them ("APPLICANT KOZYREV, MIKHAIL"). We re-run
# NER on a copy where all-caps runs are Title-cased. Because only letter CASE
# changes, the copy is the same length as the original and every offset maps
# back 1:1 — so hits found on the copy index straight into the real text.
_ALLCAPS_RUN = _re.compile(r"[A-Z](?:[A-Z]|['’-][A-Z])+")
# Only bother with the (costly) second pass when the text actually holds an
# all-caps NAME candidate: a long all-caps word, or two adjacent all-caps
# words (optionally "LAST, FIRST"). Plain short acronyms alone don't trigger.
_ALLCAPS_NAME_HINT = _re.compile(r"\b[A-Z]{5,}\b|\b[A-Z]{2,},?\s+[A-Z]{2,}\b")
# Case-sensitive, model-driven entity types that benefit from normalization.
# Regex entities (SSN, EMAIL, PHONE, ZIP, …) are case-insensitive already.
_CASE_SENSITIVE_TYPES = frozenset({"PERSON", "LOCATION", "ORGANIZATION", "NRP"})


def _titlecase_allcaps(text: str) -> str:
    return _ALLCAPS_RUN.sub(
        lambda m: m.group(0)[0] + m.group(0)[1:].lower(), text)


def _merge_case_normalized(results, text, analyzer, entities, score_threshold):
    """Append NER hits that only surface once all-caps runs are Title-cased.
    Guarded so it never turns a short document acronym (SSN, FCRA, VACO) into
    a bogus name: a recovered hit is accepted only when the ORIGINAL span is
    genuinely upper-case and name-sized (multi-word, or a single word ≥5
    letters). Recovered hits still pass the normal precision filters below."""
    if not _ALLCAPS_NAME_HINT.search(text):
        return results
    norm = _titlecase_allcaps(text)
    if norm == text:
        return results
    seen = {(r.start, r.end, r.entity_type) for r in results}
    for r in analyzer.analyze(norm, entities, score_threshold):
        if r.entity_type not in _CASE_SENSITIVE_TYPES:
            continue
        key = (r.start, r.end, r.entity_type)
        if key in seen:
            continue
        orig = text[r.start:r.end].strip()
        parts = [p for p in orig.replace(",", " ").split() if p]
        if not parts or not all(p.isupper() for p in parts):
            continue  # the normal pass already saw any non-all-caps hit
        if len(parts) < 2 and len(parts[0]) < 5:
            continue  # lone short acronym (SSN, FCRA, VACO) — not a name
        results.append(r)
        seen.add(key)
    return results


# ---- "LAST, FIRST" given-name extension ------------------------------
_CORP_SUFFIX = frozenset({
    "inc", "llc", "corp", "ltd", "co", "lp", "llp", "plc", "pllc",
    "group", "holdings", "partners", "associates", "company", "sa", "ag",
})
_GIVEN_AFTER_COMMA = _re.compile(r",[ \t]+([A-Z][A-Za-z'’.\-]+)")


def _extend_comma_given_names(results, text):
    """NER on "KOZYREV, MIKHAIL" often tags only the surname. When a PERSON
    span is immediately followed by ", Firstname", extend it to cover the
    given name too (skipping corporate suffixes like ", Inc")."""
    out = []
    for r in results:
        if r.entity_type == "PERSON":
            m = _GIVEN_AFTER_COMMA.match(text, r.end)
            if (m and len(m.group(1)) >= 2
                    and m.group(1).lower().rstrip(".") not in _CORP_SUFFIX):
                r = _Match("PERSON", r.start, m.end(), getattr(r, "score", 0.85))
        out.append(r)
    return out


# ---- label-driven form-field name recognizer -------------------------
# Labels that are reliably followed by a PERSON name on forms/records. Each
# captures the name value directly after it (optionally skipping a leading
# date, e.g. "ORDER DATE 05-21-2026 Pearla Sandoval").
_NAME_LABEL = _re.compile(
    r"\b(?:FULL[ \t]+NAME|APPLICANT|EMPLOYEE[ \t]+NAME|EMPLOYEE|CANDIDATE|"
    r"ORDERED[ \t]+BY|PREPARED[ \t]+BY|REQUESTED[ \t]+BY|NAME[ \t]+SEARCHED|"
    r"ORDER[ \t]+DATE|REPORT[ \t]+DATE|NAME)\b[ \t]*[:\-]?[ \t]*",
    _re.IGNORECASE)
_NAME_TOKEN = _re.compile(r"[A-Z][A-Za-z'’.\-]+|[A-Z]{2,}")
# Words that END a captured name run — form labels and non-name tokens.
_NAME_STOP = frozenset({
    "search", "searched", "date", "dob", "ssn", "dl", "dln", "scope",
    "results", "result", "report", "order", "type", "reference", "phone",
    "email", "e", "mail", "address", "addresses", "status", "valid", "issued",
    "location", "range", "information", "trace", "no", "number", "id",
    "standard", "years", "year", "and", "or", "the", "of", "drivers",
    "license", "application", "note", "warning", "inc", "llc", "corp", "ltd",
    "co", "vaco", "page", "section", "records", "found", "subject",
})


def _label_name_spans(text):
    """Return PERSON spans for values that directly follow a name label."""
    spans = []
    for m in _NAME_LABEL.finditer(text):
        # "Company Name", "File Name", "Product Name" … are not person names.
        if m.group(0).strip().lower().startswith("name") and _re.search(
                r"(?:company|business|file|product|brand|domain|user|host|"
                r"table|field|column|event|project|folder)[ \t]*$",
                text[max(0, m.start() - 12):m.start()].lower()):
            continue
        pos = m.end()
        dm = _re.match(r"\d[\d/\-]{2,}[ \t]+", text[pos:pos + 24])
        if dm:
            pos += dm.end()
        start = end = None
        count = 0
        while count < 4:
            tm = _NAME_TOKEN.match(text, pos)
            if not tm:
                break
            w = tm.group(0)
            if w.lower().rstrip(".") in _NAME_STOP:
                break
            if start is None:
                start = tm.start()
            end = tm.end()
            pos = tm.end()
            count += 1
            sep = _re.match(r"[ \t]*,?[ \t]*", text[pos:pos + 3])
            if sep and sep.end():
                pos += sep.end()
            else:
                break
        if start is not None and end is not None and end - start >= 2:
            spans.append(_Match("PERSON", start, end, 0.85))
    return spans


def _is_preserved(span_text: str) -> bool:
    s = " ".join(span_text.split()).strip("()[]{}.,;:- ")
    if not s:
        return False
    if any(rx.match(s) for rx in _PII_DENY):
        return False
    return any(rx.match(s) for rx in _preserve_patterns())


def _compile_custom_terms(terms) -> list:
    """User-specified always-redact terms (client names etc.).

    Word-boundary anchored and case-insensitive: 'ACME' matches in prose but
    NOT inside identifiers like ACME_BLOWER_POS_ALT (underscore is a word
    character, so \\b doesn't fire there) — tag names stay intact.
    """
    import re as _re
    out = []
    for t in terms or []:
        t = " ".join(str(t).split())
        if len(t) < 2:
            continue
        pat = _re.escape(t)
        if t[0].isalnum() or t[0] == "_":
            pat = r"\b" + pat
        if t[-1].isalnum() or t[-1] == "_":
            pat = pat + r"\b"
        out.append(_re.compile(pat, _re.IGNORECASE))
    return out


def redact_text(
    text: str,
    analyzer,
    *,
    entities: Optional[list[str]] = None,
    score_threshold: float = 0.35,
    mode: str = "reversible",
    destructive_marker: str = "REDACTED",
    vault: Optional[Vault] = None,
    max_segment_chars: int = 100_000,
    on_progress=None,
    preserve_engineering: bool = True,
    custom_terms: Optional[list[str]] = None,
    ignore_terms: Optional[list[str]] = None,
) -> RedactionResult:
    if not text:
        if on_progress:
            on_progress(1, 1)
        return RedactionResult(text="", mode=mode)

    if mode == "reversible" and vault is None:
        raise ValueError("reversible mode requires a Vault instance")

    # Stream large inputs through the detector segment by segment so peak
    # memory stays bounded regardless of document size.
    if len(text) > max_segment_chars:
        segments = _segment(text, max_segment_chars)
        total = len(segments)
        out_parts: list[str] = []
        all_spans: list[Span] = []
        totals: Counter = Counter()
        base = 0
        term_rx = _compile_custom_terms(custom_terms)
        ign_rx = _compile_custom_terms(ignore_terms)
        for i, seg in enumerate(segments):
            r = _redact_segment(seg, analyzer, entities, score_threshold,
                                mode, destructive_marker, vault,
                                preserve_engineering, term_rx, ign_rx)
            out_parts.append(r.text)
            for s in r.spans:
                all_spans.append(Span(s.entity_type, s.start + base,
                                      s.end + base, s.text, s.replacement))
            totals.update(r.entity_counts)
            base += len(seg)
            if on_progress:
                on_progress(i + 1, total)
        return RedactionResult(text="".join(out_parts), spans=all_spans,
                               entity_counts=dict(totals), mode=mode)

    res = _redact_segment(text, analyzer, entities, score_threshold,
                          mode, destructive_marker, vault,
                          preserve_engineering,
                          _compile_custom_terms(custom_terms),
                          _compile_custom_terms(ignore_terms))
    if on_progress:
        on_progress(1, 1)
    return res


@dataclass
class _Match:
    entity_type: str
    start: int
    end: int
    score: float


def _redact_segment(
    text: str,
    analyzer,
    entities: Optional[list[str]],
    score_threshold: float,
    mode: str,
    destructive_marker: str,
    vault: Optional[Vault],
    preserve_engineering: bool = True,
    custom_term_rx: Optional[list] = None,
    ignore_term_rx: Optional[list] = None,
) -> RedactionResult:
    results = analyzer.analyze(text, entities, score_threshold)
    # Recover ALL-CAPS names NER missed (form fields, headers) before any
    # filtering — recovered hits still run the precision filters below.
    results = _merge_case_normalized(
        results, text, analyzer, entities, score_threshold)
    # Name-recall boosters (only when PERSON is in scope):
    #  * extend "LAST, FIRST" so a comma-separated given name isn't left behind
    #  * recover names that sit after a form label ("APPLICANT …", "NAME …")
    if entities is None or "PERSON" in entities:
        results = _extend_comma_given_names(results, text)
        results.extend(_label_name_spans(text))
    if preserve_engineering:
        # MONEY and US_ZIP are exempt: a bare amount ("60.00") or a ZIP+4
        # ("27127-1043") also fits the engineering section/drawing-number
        # shape, and preserving it would leak the very value the user asked to
        # protect. Neither is ever an engineering identifier.
        results = [r for r in results
                   if r.entity_type in ("MONEY", "US_ZIP")
                   or not _is_preserved(text[r.start:r.end])]
    # Precision filters for the noisiest NER/regex entities:
    #  * ORGANIZATION: drop ordinary contract/legal boilerplate ("the
    #    Agreement", "Party", "FLSA") that NER mislabels as a company.
    #  * PHONE_NUMBER: drop date-like or too-short/too-long hits (e.g. a
    #    "05/22" date or a stray "7-607006" caught on OCR noise).
    #  * PERSON: drop the false positives that swamp OCR'd technical scans —
    #    abbreviations (CG), build-manual verbs (Drill), and garble — while
    #    keeping real names. See _person_plausible.
    from .entities import is_org_boilerplate
    kept = []
    for r in results:
        seg = text[r.start:r.end]
        if r.entity_type == "ORGANIZATION" and is_org_boilerplate(seg):
            continue
        if r.entity_type == "PHONE_NUMBER" and not _phone_plausible(seg):
            continue
        if r.entity_type == "PERSON" and not _person_plausible(
                text, r.start, r.end):
            continue
        kept.append(r)
    results = kept
    # User ignore-list: any detector hit overlapping an ignored word/phrase is
    # dropped (e.g. "John Deere" flagged as PERSON, or a partial hit on just
    # "John" inside it). Explicit always-redact terms below still win, since
    # they are added after this filter.
    if ignore_term_rx:
        ignored = []
        for rx in ignore_term_rx:
            for m in rx.finditer(text):
                ignored.append((m.start(), m.end()))
        if ignored:
            results = [r for r in results
                       if not any(r.start < e and s < r.end
                                  for s, e in ignored)]
    # Custom always-redact terms are added AFTER the preserve filter, so a
    # user-listed client name is redacted even if it happens to fit an
    # engineering-identifier shape. Any detector span that overlaps a custom
    # match is dropped first — otherwise a partial detector hit (e.g. LOCATION
    # on just "Acme Water") could shadow the full term and leave
    # "Sewer District" behind.
    if custom_term_rx:
        custom = []
        for rx in custom_term_rx:
            for m in rx.finditer(text):
                custom.append(_Match("CUSTOM_TERM", m.start(), m.end(), 1.0))
        if custom:
            results = [r for r in results
                       if not any(r.start < c.end and c.start < r.end
                                  for c in custom)]
            results.extend(custom)
    chosen = _resolve_overlaps(results)

    spans: list[Span] = []
    counts: Counter = Counter()

    # Build replacements, then splice from the end so indices stay valid.
    for r in sorted(chosen, key=lambda x: x.start):
        original = text[r.start:r.end]
        if mode == "destructive":
            replacement = f"[{destructive_marker}:{r.entity_type}]"
        else:
            replacement = vault.get_or_create_token(r.entity_type, original)
        spans.append(Span(r.entity_type, r.start, r.end, original, replacement))
        counts[r.entity_type] += 1

    out = text
    for span in sorted(spans, key=lambda s: s.start, reverse=True):
        out = out[:span.start] + span.replacement + out[span.end:]

    return RedactionResult(
        text=out,
        spans=spans,
        entity_counts=dict(counts),
        mode=mode,
    )
