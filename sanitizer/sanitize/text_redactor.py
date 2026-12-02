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
class _Match:
    entity_type: str
    start: int
    end: int
    score: float


@dataclass
class RedactionResult:
    text: str
    spans: list[Span] = field(default_factory=list)
    entity_counts: dict[str, int] = field(default_factory=dict)
    mode: str = "reversible"


def _resolve_overlaps(results) -> list:
    """Merge overlapping detections into one span covering their UNION.

    Dropping the lower-scored of two partly-overlapping hits (the old
    behavior) left its non-overlapping tail in clear text. The merged span
    is labelled with the type of the hit that covers the most text (a whole
    street address beats the name-like word inside it); a user's always-redact
    term always wins and the generic ID_NUMBER catch-all always loses.
    """
    ordered = sorted((r for r in results if r.end > r.start),
                     key=lambda r: (r.start, -(r.end - r.start)))
    merged: list[list] = []     # [start, end, best]
    for r in ordered:
        if merged and r.start < merged[-1][1]:
            cur = merged[-1]
            cur[1] = max(cur[1], r.end)
            b = cur[2]
            def rank(x):
                return (x.entity_type == "CUSTOM_TERM",
                        x.entity_type != "ID_NUMBER",
                        x.end - x.start, x.score)
            if rank(r) > rank(b):
                cur[2] = r
        else:
            merged.append([r.start, r.end, r])
    return [_Match(b.entity_type, s, e, float(b.score)) for s, e, b in merged]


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
    if tok.lower() in _PERSON_STOPWORDS or tok.lower() in _NAME_STOP:
        return False        # build verb, or a form label ("Email", "Phone")
    from .entities import is_org_boilerplate
    if is_org_boilerplate(tok):      # "Client", "Addendum", "Services" …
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
# Job titles / credentials that follow a name after a comma ("Jane Roe, VP",
# "T. Nguyen, P.E."). They are not part of the name and must stay readable.
_TITLE_AFTER_COMMA = frozenset({
    "vp", "svp", "evp", "avp", "ceo", "cfo", "coo", "cto", "cio", "ciso",
    "cmo", "cpo", "president", "vice", "director", "manager", "supervisor",
    "partner", "principal", "owner", "founder", "chairman", "chair",
    "secretary", "treasurer", "counsel", "attorney", "esq", "engineer",
    "pe", "p.e", "phd", "ph.d", "md", "m.d", "dds", "rn", "cpa", "mba",
    "pmp", "jd", "j.d", "senior", "junior", "lead", "chief", "head",
    "officer", "agent", "representative", "consultant", "employee",
    "contractor", "the", "and", "or", "a", "an", "as", "who", "whose",
    "dated", "effective", "title", "date", "phone", "email", "address",
})
_GIVEN_AFTER_COMMA = _re.compile(r",[ \t]+([A-Z][A-Za-z'’\-]+(?:[ \t]+[A-Z]\.?(?![A-Za-z]))?)")


def _extend_comma_given_names(results, text):
    """NER on "KOZYREV, MIKHAIL" often tags only the surname. When a
    single-word PERSON span is immediately followed by ", Firstname", extend
    it to cover the given name too. Corporate suffixes (", Inc") and job
    titles / credentials (", VP", ", P.E.") are never absorbed."""
    out = []
    for r in results:
        if r.entity_type == "PERSON" and len(text[r.start:r.end].split()) == 1:
            m = _GIVEN_AFTER_COMMA.match(text, r.end)
            if m:
                first = m.group(1).split()[0].lower().rstrip(".")
                if (len(first) >= 2 and first not in _CORP_SUFFIX
                        and first not in _TITLE_AFTER_COMMA):
                    r = _Match("PERSON", r.start, m.end(),
                               getattr(r, "score", 0.85))
        out.append(r)
    return out


# ---- label-driven form-field name recognizer -------------------------
# Labels that are followed by a PERSON name on forms/records. Two tiers:
#  * strong labels work with or without a colon ("APPLICANT KOZYREV, MIKHAIL")
#  * colon-only labels need "Label:" — the word alone is too common in prose
_STRONG_NAME_LABELS = (
    r"FULL[ \t]+NAME|LEGAL[ \t]+NAME|PRINT(?:ED)?[ \t]+NAME|"
    r"(?:EMPLOYEE|APPLICANT|CANDIDATE|PATIENT|INSURED|MEMBER|CLAIMANT|"
    r"CUSTOMER|CLIENT|TENANT|BORROWER|BENEFICIARY|SUBSCRIBER|STUDENT|"
    r"CONTACT|SPOUSE|GUARDIAN|PARENT|FIRST|LAST|MIDDLE|MAIDEN|GIVEN|"
    r"FAMILY)(?:['’]S)?[ \t]+NAME|SURNAME|"
    r"APPLICANT|CANDIDATE|NAME[ \t]+SEARCHED|"
    r"(?:ORDERED|PREPARED|REQUESTED|REVIEWED|APPROVED|CHECKED|DRAWN|"
    r"SUBMITTED|SIGNED|AUTHORIZED|WITNESSED|NOTARIZED|ENTERED)[ \t]+BY|"
    r"EMERGENCY[ \t]+CONTACT|NEXT[ \t]+OF[ \t]+KIN|ATTN|ATTENTION|"
    r"A\.?K\.?A\.?|ALIAS")
_COLON_NAME_LABELS = (
    r"NAME|EMPLOYEE|PATIENT|INSURED|CLAIMANT|TENANT|BORROWER|BENEFICIARY|"
    r"OPERATOR|SUPERVISOR|MANAGER|INSPECTOR|WITNESS|ENGINEER|CONTACT|"
    r"SIGNATURE|SIGNED|FROM|TO|CC|BCC|DEAR|AUTHOR|OWNER|RECIPIENT|SENDER|"
    r"PHYSICIAN|DOCTOR|PROVIDER|REPRESENTATIVE|AGENT|RECRUITER|REFERENCE|"
    r"SPOUSE|GUARDIAN|PARENT|MOTHER|FATHER")
_NAME_LABEL = _re.compile(
    r"(?<![A-Za-z])(?:(?P<strong>" + _STRONG_NAME_LABELS + r")[ \t]*[:\-]?"
    r"|(?P<colon>" + _COLON_NAME_LABELS + r")(?:[ \t]*:|[ \t]+[\-–—](?=[ \t])))[ \t]*",
    _re.IGNORECASE)
# "ORDER DATE 05-21-2026 Pearla Sandoval": a date label, a date, then a name.
_DATE_NAME_LABEL = _re.compile(
    r"\b(?:ORDER|REPORT|REQUEST|HIRE|START)[ \t]+DATE[ \t]*[:\-]?[ \t]*"
    r"\d[\d/\-.]{4,}[ \t]+", _re.IGNORECASE)
_NAME_TOKEN = _re.compile(r"[A-Z][A-Za-z'’\-]*\.?(?![A-Za-z])")
# Words that END a captured name run — form labels and non-name tokens.
_NAME_STOP = frozenset({
    "search", "searched", "date", "dob", "ssn", "dl", "dln", "scope",
    "results", "result", "report", "order", "type", "reference", "phone",
    "email", "e", "mail", "address", "addresses", "status", "valid", "issued",
    "location", "range", "information", "trace", "no", "number", "id",
    "standard", "years", "year", "and", "or", "the", "of", "drivers",
    "license", "application", "note", "warning", "inc", "llc", "corp", "ltd",
    "co", "page", "section", "records", "found", "subject", "name", "title",
    "handbook", "benefits", "benefit", "signature", "agreement", "tracking",
    "system", "experience", "survey", "department", "purchasing", "final",
    "form", "policy", "manual", "program", "plan", "services", "service",
    "relations", "resources", "portal", "account", "accounts", "payable",
    "receivable", "team", "group", "office", "division", "committee",
    "shall", "must", "may", "will", "is", "are", "was", "has", "have", "to",
    "for", "in", "on", "at", "by", "with", "if", "not", "all", "any", "see",
    "per", "this", "that", "these", "those", "a", "an", "as", "be", "n/a",
    "na", "none", "unknown", "tbd", "yes", "true", "false", "cell", "fax",
    "tel", "mobile", "home", "work", "city", "state", "zip", "county",
    "country", "street", "sex", "gender", "age", "race", "height", "weight",
    "class", "position", "job", "role", "rate", "pay", "salary", "hire",
    "start", "end", "term", "terms", "company", "employer", "employee",
    "applicant", "candidate", "client", "customer", "contractor",
    "consultant", "signed", "print", "printed", "sir", "madam", "team",
    "hiring", "whom", "customer", "valued", "everyone",
    "first", "last", "middle", "full", "legal", "maiden", "contact",
    "emergency", "relationship", "information", "details", "data",
    "use", "only", "required", "optional", "please", "check", "box",
    "attn", "attention", "manager", "director", "officer", "partner",
    "president", "supervisor", "administrator", "coordinator", "contracts",
    "legal", "human", "payroll", "billing", "sales", "support", "general",
    "managing", "counsel", "representative", "agent", "owner", "member",
    "party", "parties", "client", "clients", "consultant", "company",
    "signature", "address", "city", "print", "same", "above", "below",
})
_NAME_TITLES = frozenset({"mr", "mrs", "ms", "miss", "dr", "prof", "mx",
                          "hon", "rev", "sr", "sra"})


def _name_run(text, pos, max_tokens=5):
    """Capture a run of name-shaped tokens starting at *pos* on one line.
    Returns (start, end, token_count) or None."""
    start = end = None
    count = 0
    while count < max_tokens:
        tm = _NAME_TOKEN.match(text, pos)
        if not tm:
            break
        w = tm.group(0)
        key = w.lower().rstrip(".")
        if key in _NAME_TITLES and start is None:
            pos = tm.end()
            sep = _re.match(r"[ \t]+", text[pos:pos + 4])
            if not sep:
                break
            pos += sep.end()
            continue
        if key in _NAME_STOP:
            break
        if start is None:
            start = tm.start()
        end = tm.end()
        pos = tm.end()
        count += 1
        # one space / a comma between name parts; 2+ spaces or a tab is a
        # column break on forms and ends the value
        sep = _re.match(r"(?:,[ \t]?| )(?=[A-Z])", text[pos:pos + 3])
        if not sep:
            break
        if "," in sep.group(0):
            # "Nguyen, P.E." / "Roe, VP" / "Acme, Inc": a title, credential
            # or corporate suffix after the comma is not part of the name
            nxt = _re.match(r"[A-Za-z.]+", text[pos + sep.end():])
            key2 = nxt.group(0).replace(".", "").lower() if nxt else ""
            if (key2 in _TITLE_AFTER_COMMA or key2 in _CORP_SUFFIX
                    or (len(key2) <= 2 and "." in nxt.group(0))):
                break
        pos += sep.end()
    if start is None:
        return None
    # "Signature: Signature:" / "Print Name: Print Name:" — two-column forms
    # repeat the label; a "value" that is itself followed by a colon is a label
    if _re.match(r"[ \t]*:", text[end:end + 3]):
        return None
    while end > start and text[end - 1] in ".,":
        end -= 1
    return start, end, count


def _label_name_spans(text):
    """Return PERSON spans for values that directly follow a name label."""
    spans = []
    for m in _NAME_LABEL.finditer(text):
        label = m.group(0)
        has_sep = label.rstrip().endswith((":", "-", "–", "—"))
        # "Company Name", "File Name", "Product Name" … are not person names.
        if _re.search(
                r"(?:company|business|file|product|brand|domain|user|host|"
                r"table|field|column|event|project|folder|tag|model|part|"
                r"device|server|sheet|drawing|document|vendor|site|plant|"
                r"facility|equipment|trade|bank|school|street|road)[ \t]*$",
                text[max(0, m.start() - 14):m.start()].lower()):
            continue
        run = _name_run(text, m.end())
        if not run:
            continue
        start, end, count = run
        value = text[start:end]
        if not has_sep:
            # No colon: only trust form-style layouts — an ALL-CAPS label
            # with an ALL-CAPS value, or a Title-case label at the start of
            # a line followed by 2+ name words.
            lab = label.strip()
            caps_form = lab.isupper() and value.isupper()
            line_start = (m.start() == 0 or text[m.start() - 1] == "\n")
            if not (caps_form or (line_start and count >= 2)):
                continue
        if end - start >= 2 and any(c.isalpha() for c in value):
            spans.append(_Match("PERSON", start, end, 0.85))
    for m in _DATE_NAME_LABEL.finditer(text):
        run = _name_run(text, m.end())
        if run and run[2] >= 2:
            spans.append(_Match("PERSON", run[0], run[1], 0.85))
    return spans


# ---- label-driven identifier recognizers -----------------------------
# Presidio scores driver's-license / passport / bank numbers below the
# threshold unless its context words line up, so "Passport 512345678" or
# "Account: 000123456789" sail through. A field LABEL is the strongest
# possible context: whatever value follows it on the same line is redacted.
_LBL_SEP = r"[ \t]*(?:(?:no|num|nbr|number)\b\.?|#)?[ \t]*(?:is\b)?[ \t]*[:#=\-]?[ \t]*"
_LABELED_VALUES = [
    ("US_SSN",
     r"(?:ssn|ss[ \t]?#|social[ \t]+security(?:[ \t]+(?:no\.?|number|#))?|"
     r"tax(?:payer)?[ \t]+id(?:entification)?|itin|tin)" + _LBL_SEP,
     r"(?:[\dXx*]{3}[ \-]?[\dXx*]{2}[ \-]?\d{4}|\d{2}-\d{7})"),
    ("US_DRIVER_LICENSE",
     r"(?:driver['’]?s?[ \t]+licen[sc]e|driving[ \t]+licen[sc]e|"
     r"\bd\.?l\.?n?\.?|licen[sc]e)" + _LBL_SEP,
     r"(?:[A-Z]{2}[ \t]+)?[A-Z0-9](?:[A-Z0-9\-]|[ ](?=\d)){4,19}"),
    ("US_PASSPORT",
     r"passport" + _LBL_SEP,
     r"[A-Z0-9]{6,12}"),
    ("US_BANK_NUMBER",
     r"(?:(?:bank|checking|savings|deposit)[ \t]+)?"
     r"(?:account|acct|a/c|routing|aba|rtn|swift|bic|iban)" + _LBL_SEP,
     r"[A-Z0-9](?:[A-Z0-9]|[ \-](?=[A-Z0-9])){3,33}"),
    ("CREDIT_CARD",
     r"(?:credit[ \t]+card|debit[ \t]+card|card)" + _LBL_SEP,
     r"[\dXx*](?:[\dXx*]|[ \-](?=[\dXx*])){11,22}"),
    ("ID_NUMBER",
     r"(?:(?:employee|emp|member|policy|claim|case|file|badge|customer|"
     r"client|patient|student|subscriber|group|certificate|registration|"
     r"confirmation|reference|ref|invoice|order|ticket|record|medical[ \t]+"
     r"record|national|government|state|federal|tax|voter|military|visa|"
     r"alien|uscis|npi|dea|mrn|ein|vin|esdocid|doc(?:ument)?|user|"
     r"login)[ \t]*(?:id(?:entification)?|no\b\.?|num\b\.?|number|#)"
     r"|\bmrn|\bein|\bvin|\bnpi|\bid)" + r"[ \t]*(?:no\b\.?|number|#)?[ \t]*(?:is\b)?[ \t]*[:#=\-]?[ \t]*",
     r"[A-Z0-9](?:[A-Z0-9]|[\-/.](?=[A-Z0-9])){3,63}"),
    # address form fields: the whole value after the label
    ("LOCATION",
     r"(?:(?:street|mailing|home|work|billing|shipping|residential|current|"
     r"previous|permanent)[ \t]+)?address(?:[ \t]*(?:line)?[ \t]*\d)?"
     r"[ \t]*:[ \t]*",
     r"[^\s:][^:\n]{2,80}?(?=[ \t]{2,}|[ \t]*$)"),
    ("LOCATION",
     r"(?:city|town|county|state|province|country)[ \t]*:[ \t]*",
     r"(?-i:[A-Z][A-Za-z.'\-]*(?:[ ][A-Z][A-Za-z.'\-]*){0,3})"),
    ("LOCATION",
     r"issued[ \t]+in[ \t]+",
     r"(?-i:[A-Z]{2})(?![A-Za-z])"),
    # credentials: whatever follows the label, digits or not
    ("API_KEY",
     r"(?:password|passwd|passphrase|passcode|pwd|pin|security[ \t]+"
     r"(?:code|answer))[ \t]*(?:is\b)?[ \t]*[:=]?[ \t]*",
     r"\S{4,64}"),
    ("ID_NUMBER",
     r"(?:user[ \t]?name|user[ \t]?id|login(?:[ \t]+(?:name|id))?|"
     r"screen[ \t]?name|handle)[ \t]*(?:is\b)?[ \t]*[:=\-]?[ \t]*",
     r"[A-Za-z0-9][\w.@\-]{2,63}"),
    ("ID_NUMBER",
     r"(?:invoice|order|ticket|claim|case|policy|contract|account|file|"
     r"reference|confirmation|tracking|plate|ext|extension)\.?[ \t]*[:#]?[ \t]*",
     r"(?=[A-Z0-9\-/]*\d{3})[A-Z0-9](?:[A-Z0-9]|[\-/](?=[A-Z0-9])){3,63}"),
    ("DATE_TIME",
     r"(?:exp(?:ir(?:y|es|ation))?\.?(?:[ \t]+date)?|valid[ \t]+thru|good[ \t]+thru)"
     r"[ \t]*[:\-]?[ \t]*",
     r"\d{1,2}[/\-]\d{2,4}(?:[/\-]\d{2,4})?"),
    ("DATE_TIME",
     r"(?:d\.?o\.?b\.?|date[ \t]+of[ \t]+birth|birth[ \t]*date|born(?:[ \t]+on)?)"
     r"(?:[ \t]+searched)?[ \t]*[:\-]?[ \t]*",
     r"(?:\d{1,4}[/\-.]\d{1,2}[/\-.]\d{1,4}|"
     r"[Xx*]{2,4}[/\-.]?\d{1,2}[/\-.]\d{1,2}|\d{1,2}[/\-.]\d{1,2}[/\-.][Xx*]{2,4}|"
     r"[A-Z][a-z]{2,8}\.?[ \t]+\d{1,2},?"
     r"[ \t]+\d{4}|\d{1,2}[ \t]+[A-Z][a-z]{2,8}\.?,?[ \t]+\d{4})"),
]
_LABELED_COMPILED = None
# words that follow "password"/"username" in prose rather than a value
_CRED_STOP = frozenset({
    "reset", "policy", "policies", "protected", "protection", "required",
    "requirements", "manager", "must", "should", "shall", "will", "field",
    "and", "or", "for", "the", "your", "their", "expired", "expires",
    "expiration", "change", "changes", "changed", "recovery", "strength",
    "length", "hint", "prompt", "below", "above", "here", "when", "with",
    "that", "this", "which", "then", "from", "into", "number", "code",
    "codes", "entry", "pads", "authentication", "based", "less", "free",
})


def _labeled_value_spans(text, entities):
    """Spans for identifier values that directly follow a field label."""
    global _LABELED_COMPILED
    if _LABELED_COMPILED is None:
        _LABELED_COMPILED = [
            (ent, _re.compile(
                r"(?<![A-Za-z])" + lab + r"(?P<v>" + val + r")"
                + ("" if ent == "LOCATION" else r"(?![A-Za-z0-9])"),
                _re.IGNORECASE | _re.MULTILINE))
            for ent, lab, val in _LABELED_VALUES]
    wanted = set(entities) if entities is not None else None
    spans = []
    for ent, rx in _LABELED_COMPILED:
        if wanted is not None and ent not in wanted:
            continue
        for m in rx.finditer(text):
            v = m.group("v")
            if ent == "LOCATION":
                vv = v.strip().lower().rstrip(".")
                if (vv in ("n/a", "na", "none", "same", "same as above", "tbd")
                        or _re.match(r"(?:address|city|state|zip|email|phone)\b", vv)
                        or vv.startswith("[")):
                    continue
                spans.append(_Match(ent, m.start("v"), m.end("v"), 0.9))
                continue
            if "password" in rx.pattern or "user[" in rx.pattern:
                # "Label: value" / "label is value" is explicit; a bare
                # "password reset" / "pin joint" is prose unless the next
                # word looks like a credential (has a digit)
                explicit = _re.search(r"(?:[:=]|\bis)[ \t]*$",
                                      text[m.start():m.start("v")], _re.I)
                if v.lower().strip(".,;:") in _CRED_STOP or v.endswith(":"):
                    continue
                if not explicit and not any(c.isdigit() for c in v):
                    continue
                spans.append(_Match(ent, m.start("v"), m.end("v"), 0.9))
                continue
            # an identifier always carries a digit (or a masked digit);
            # this is what stops "License Agreement" / "Account Manager"
            if not any(c.isdigit() for c in v):
                continue
            if ent != "DATE_TIME" and sum(c.isdigit() or c in "Xx*"
                                          for c in v) < 4:
                continue
            spans.append(_Match(ent, m.start("v"), m.end("v"), 0.9))
    return spans


# ---- span hygiene -----------------------------------------------------
_LEADING_LABEL = _re.compile(
    r"^(?:(?:APPLICANT|CANDIDATE|EMPLOYEE|NAME|PATIENT|ATTN|DEAR|MR|MRS|MS|"
    r"DR|CONTACT|SIGNED|BY)\b\.?[ \t:]*)+", _re.IGNORECASE)


_TRAILING_LABEL = _re.compile(
    r"(?:[ \t,;:]+(?:DOB|SSN|DL|DLN|ID|PHONE|TEL|CELL|FAX|EMAIL|E-MAIL|"
    r"ADDRESS|DATE|TITLE|SIGNATURE|NAME))+[ \t:]*$", _re.IGNORECASE)


def _tidy(results, text):
    """Trim whitespace off every span and peel a leading form label off
    PERSON spans, so "APPLICANT KOZYREV, MIKHAIL" keeps its label and
    "Name: X    Phone:" keeps its spacing."""
    out = []
    for r in results:
        s, e = r.start, r.end
        while s < e and text[s].isspace():
            s += 1
        while e > s and text[e - 1].isspace():
            e -= 1
        if r.entity_type == "PERSON":
            m = _LEADING_LABEL.match(text[s:e])
            if m and m.end() < e - s:
                s += m.end()
            m = _TRAILING_LABEL.search(text[s:e])
            if m and m.start() > 0:
                e = s + m.start()
        if e <= s:
            continue
        if r.entity_type == "PRIVATE_KEY_BLOCK" or "\n" not in text[s:e]:
            out.append(_Match(r.entity_type, s, e, float(r.score)))
            continue
        # A value never continues onto the next line of a form. NER sometimes
        # glues the next line's label on ("P. Sandoval\nVIN"); redact each
        # line's part separately so line structure and labels survive.
        pos = s
        for line in text[s:e].split("\n"):
            ls, le = pos, pos + len(line)
            pos = le + 1
            while ls < le and text[ls].isspace():
                ls += 1
            while le > ls and text[le - 1].isspace():
                le -= 1
            if (r.entity_type == "PERSON" and le > ls and
                    text[ls:le].strip(" .:;,-").lower() in _NAME_STOP):
                continue    # a stray form label ("Email"), not a person
            if le > ls:
                out.append(_Match(r.entity_type, ls, le, float(r.score)))
    return out


# ---- document-wide propagation ----------------------------------------
# A detector that catches "Daniel O'Connor" in the first paragraph can still
# miss "O'CONNOR" in a signature block or a table cell. Once a value is known
# to be sensitive, every other occurrence in the document is redacted too.
_PROPAGATE_EXACT = frozenset({
    "PERSON", "ORGANIZATION", "EMAIL_ADDRESS", "PHONE_NUMBER", "US_SSN",
    "US_ITIN", "US_PASSPORT", "US_DRIVER_LICENSE", "US_BANK_NUMBER",
    "CREDIT_CARD", "IBAN_CODE", "CRYPTO", "IP_ADDRESS", "MEDICAL_LICENSE",
    "ID_NUMBER", "API_KEY", "AWS_ACCESS_KEY", "LOCATION", "URL",
})
# Name parts that are also everyday words: never propagated on their own.
_NAME_PART_STOP = frozenset({
    "may", "will", "june", "april", "august", "mark", "grant", "bill",
    "rose", "hope", "faith", "joy", "grace", "summer", "autumn", "dawn",
    "page", "king", "young", "long", "white", "black", "brown", "green",
    "gray", "grey", "price", "rich", "banks", "cook", "baker", "carter",
    "mason", "miller", "smith", "taylor", "turner", "walker", "parker",
    "hunter", "fisher", "porter", "major", "general", "judge", "bishop",
    "dean", "chase", "frank", "art", "pat", "ray", "bob", "rob", "sue",
    "ann", "joe", "jim", "tom", "tim", "sam", "dan", "don", "ron", "ben",
    "the", "and", "van", "von", "der", "den", "del", "dos", "das", "bin",
    "ibn", "san", "saint", "jr", "sr", "iii", "esq", "phd", "inc", "llc",
    "north", "south", "east", "west", "street", "avenue", "road", "lane",
    "drive", "city", "county", "state", "park", "lake", "hill", "wood",
    "woods", "field", "fields", "stone", "bell", "love", "lord", "noble",
    "power", "powers", "rivers", "day", "winter", "snow", "frost",
    "christian", "angel", "victor", "earl", "duke", "baron", "sunday",
    "monday", "tuesday", "wednesday", "thursday", "friday", "saturday",
    "january", "february", "march", "july", "september", "october",
    "november", "december",
})


_ORG_LEGAL = _re.compile(
    r"\b(?:LLC|L\.L\.C\.|LLP|PLLC|Inc\.?|Incorporated|Corp\.?|Corporation|"
    r"Ltd\.?|Limited|GmbH|PLC|LP)$", _re.I)


def _known_value_trusted(ent: str, val: str) -> bool:
    """Is a value remembered from ANOTHER document safe to redact here?

    Cross-document memory must not spread an old false positive through a
    whole project, so only unambiguous shapes qualify: values carrying
    digits or an @ (numbers, emails, addresses), company names with a legal
    suffix, and multi-word Capitalized personal names."""
    from .entities import is_org_boilerplate
    if len(val) < 6 or ent not in _PROPAGATE_EXACT:
        return False
    if ent in ("EMAIL_ADDRESS", "PHONE_NUMBER", "US_SSN", "US_ITIN",
               "US_PASSPORT", "US_DRIVER_LICENSE", "US_BANK_NUMBER",
               "CREDIT_CARD", "IBAN_CODE", "CRYPTO", "IP_ADDRESS",
               "MEDICAL_LICENSE", "ID_NUMBER", "API_KEY", "AWS_ACCESS_KEY"):
        return sum(c.isdigit() for c in val) >= 4 or "@" in val
    if ent == "ORGANIZATION":
        return bool(_ORG_LEGAL.search(val)) and not is_org_boilerplate(val)
    if ent == "PERSON":
        parts = val.replace(",", " ").split()
        return (2 <= len(parts) <= 4
                and all(_re.fullmatch(r"[A-Z][A-Za-z'’\-]+\.?|[A-Z]\.?", p)
                        for p in parts)
                and sum(len(p) >= 3 for p in parts) >= 2
                and not any(p.lower().rstrip(".") in _NAME_STOP
                            or p.lower() in _PERSON_STOPWORDS
                            or is_org_boilerplate(p) for p in parts))
    if ent == "LOCATION":      # street addresses only
        return bool(_re.match(r"\d{1,6}\s+\S", val)) and len(val) >= 8
    return False


_ORG_SUFFIX = _re.compile(
    r"[ ,]+(?:LLC|L\.L\.C\.|LLP|PLLC|Inc\.?|Incorporated|Corp\.?|Corporation|"
    r"Ltd\.?|Limited|GmbH|PLC|LP|Co\.?|Company|Group|Holdings)$", _re.I)


# A lowercase word counts only as running text: never a piece of an email
# address, web address, file name or identifier ("john.whitfield@x.com" must
# not make "John Whitfield" look like ordinary vocabulary).
_LOWER_WORD = _re.compile(
    r"(?<![A-Za-z0-9@._\-/\\])[a-z]{3,}"
    r"(?![A-Za-z0-9@_\-/\\]|\.[A-Za-z0-9])")
_GLUE_WORDS = frozenset({
    "a", "an", "and", "as", "at", "by", "for", "from", "in", "of", "on", "or",
    "per", "the", "to", "with", "all", "new", "no", "not",
})
_STATE_BEFORE_ZIP = _re.compile(
    r"(?:(?-i:\b(?:A[LKZR]|C[AOT]|D[EC]|FL|GA|HI|I[DLNA]|K[SY]|LA|M[EDAINSOT]|"
    r"N[EVHJMYCD]|O[HKR]|PA|RI|S[CD]|T[NX]|UT|V[TA]|W[AVIY]|PR))"
    r"|\b(?:alabama|alaska|arizona|arkansas|california|colorado|connecticut|"
    r"delaware|florida|georgia|hawaii|idaho|illinois|indiana|iowa|kansas|"
    r"kentucky|louisiana|maine|maryland|massachusetts|michigan|minnesota|"
    r"mississippi|missouri|montana|nebraska|nevada|hampshire|jersey|mexico|"
    r"york|carolina|dakota|ohio|oklahoma|oregon|pennsylvania|island|"
    r"tennessee|texas|utah|vermont|virginia|washington|wisconsin|wyoming)"
    r"|\bzip(?:[ \t]*code)?|\bpostal[ \t]*code)[ \t,.:#\-]*$", _re.IGNORECASE)


def _lower_words(segments) -> set:
    """Every word the document itself writes in lowercase: its own evidence
    of what is ordinary vocabulary rather than a name."""
    words = set()
    for seg in segments:
        words.update(_LOWER_WORD.findall(seg))
    return words


def _is_ordinary_word(tok: str, lower_words) -> bool:
    t = tok.lower()
    if t in _GLUE_WORDS or t in lower_words:
        return True
    if len(t) < 4:
        return False
    for suf in ("s", "es", "ed", "ing"):
        if t.endswith(suf) and t[:-len(suf)] in lower_words:
            return True
    return (t + "s") in lower_words or (t + "es") in lower_words


def _is_ordinary_phrase(span_text: str, lower_words) -> bool:
    """True when every word of the span is used as a plain lowercase word
    elsewhere in the document ("PIPE HANGERS", "General Conditions")."""
    if not lower_words:
        return False
    toks = _re.findall(r"[^\W\d_]+", span_text)
    if not toks:
        return True         # bare number tagged as a name: never one
    if all(t.lower() in _GLUE_WORDS for t in toks):
        return False
    return all(_is_ordinary_word(t, lower_words) for t in toks)


def _drop_ordinary_phrases(results, text, lower_words):
    """NER reads headings and capitalized terms in specs and contracts as
    people, companies and places. A hit made only of the document's own
    ordinary words is dropped. Kept regardless: a place with a digit, a
    company with a legal suffix, and a Title-case full name ("Bill Price")."""
    if not lower_words:
        return results
    out = []
    for r in results:
        if r.entity_type in ("PERSON", "ORGANIZATION", "LOCATION", "NRP"):
            seg = text[r.start:r.end]
            has_digit = any(c.isdigit() for c in seg)
            if has_digit and r.entity_type == "LOCATION":
                out.append(r)       # street addresses, suites, coordinates
                continue
            if _is_ordinary_phrase(seg, lower_words):
                words = seg.split()
                full_name = (r.entity_type == "PERSON" and len(words) >= 2
                             and all(w[:1].isupper() and not w.isupper()
                                     for w in words))
                legal = (r.entity_type == "ORGANIZATION"
                         and _ORG_LEGAL.search(seg))
                if not (full_name or legal):
                    continue
        out.append(r)
    return out


_DICT_WORDS = None


def _dict_words():
    """Lowercase headwords of Webster's Second (public domain), shipped as
    words_en.txt.gz. Proper nouns are capitalized there and so excluded."""
    global _DICT_WORDS
    if _DICT_WORDS is None:
        try:
            import gzip
            from pathlib import Path as _P
            raw = gzip.open(_P(__file__).with_name("words_en.txt.gz")).read()
            _DICT_WORDS = frozenset(raw.decode("utf-8").split())
        except Exception:  # noqa: BLE001 - missing list just disables the filter
            _DICT_WORDS = frozenset()
    return _DICT_WORDS


# words that mark a real organization even when every word is ordinary
# ("BRUNSWICK COUNTY PUBLIC UTILITIES", "CITY OF ...")
_ORG_KEYWORD = _re.compile(
    r"(?:^(?:city|town|county|state|university|village)[ \t]+of\b)|"
    r"\b(?:county|energy|utilities|associates|engineers|architects|"
    r"consultants|incorporated|corporation|university|authority|"
    r"enterprises|industries|laboratories)\b|"
    r"\b(?:county|energy|electric|city|town|township|village|borough|parish|district|"
    r"authority|commission|department|dept|bureau|agency|utilities|utility|"
    r"university|college|school|hospital|church|bank|associates|partners|"
    r"engineers|engineering|architects|consultants|contractors|builders|"
    r"company|corporation|incorporated|group|holdings|enterprises|industries|"
    r"laboratories|labs|works|council|board|association|society|foundation|"
    r"institute|ministry|government|p\.a|pllc|llc|inc|corp|ltd)\.?$",
    _re.IGNORECASE)
_STATE_AFTER = _re.compile(
    r",?[ \t]+(?:(?-i:(?:A[LKZR]|C[AOT]|D[EC]|FL|GA|HI|I[DLNA]|K[SY]|LA|"
    r"M[EDAINSOT]|N[EVHJMYCD]|O[HKR]|PA|RI|S[CD]|T[NX]|UT|V[TA]|W[AVIY]|PR)"
    r"(?![A-Za-z]))|(?:new|north|south|west|rhode)[ \t]+[a-z]+|alabama|"
    r"alaska|arizona|arkansas|california|colorado|connecticut|delaware|"
    r"florida|georgia|hawaii|idaho|illinois|indiana|iowa|kansas|kentucky|"
    r"louisiana|maine|maryland|massachusetts|michigan|minnesota|mississippi|"
    r"missouri|montana|nebraska|nevada|ohio|oklahoma|oregon|pennsylvania|"
    r"tennessee|texas|utah|vermont|virginia|washington|wisconsin|wyoming)\b",
    _re.IGNORECASE)
_VOWELS = set("aeiouyAEIOUY")


def _garbled_token(tok: str) -> bool:
    """OCR debris: 'slbBls', 'RcPTEGDUBPAEIGT', 'Fm', 'XX'."""
    letters = [c for c in tok if c.isalpha()]
    if len(letters) < 2 or len(letters) < 0.6 * len(tok):
        return True
    word = "".join(letters)
    if len(word) >= 3 and not (set(word) & _VOWELS):
        return True
    if word.isupper() or word.islower() or word.istitle():
        return False
    # mixed case: allow CamelCase made of real humps (McDonald, PowerFlex)
    humps = _re.findall(r"[A-Z][a-z]+|[A-Z]{2,}(?![a-z])|^[a-z]+", word)
    return "".join(humps) != word or any(len(h) < 2 for h in humps)


def _drop_technical_noise(results, text, lower_words=None):
    """Extra precision for technical documents (preserve-engineering on),
    where drawings are ALL-CAPS and scanned text is full of OCR debris:
      * a single garbled token, or one adrift in a garbled region, is not a
        name, company or place;
      * an ALL-CAPS or single-word hit made only of dictionary words is a
        heading or equipment label ("ONE-LINE DIAGRAM", "CONTROL PANELS").
    Kept regardless: companies with a legal suffix or an organization word
    (COUNTY, UTILITIES, ENGINEERS...), anything with a non-dictionary word,
    places with digits, and Title-case full names."""
    words = _dict_words()
    if lower_words:
        # the dictionary is from 1934: the document's own lowercase words
        # supply the modern technical vocabulary ("input", "pushbuttons")
        words = words | frozenset(lower_words)
    out = []
    for r in results:
        if r.entity_type not in ("PERSON", "ORGANIZATION", "LOCATION", "NRP"):
            out.append(r)
            continue
        seg = text[r.start:r.end].strip()
        has_digit = any(c.isdigit() for c in seg)
        if r.entity_type == "LOCATION" and has_digit:
            out.append(r)
            continue
        toks = _re.findall(r"[^\W_]+", seg)
        alpha = [t for t in toks if not t.isdigit()]
        if not alpha:
            continue
        if len(alpha) == 1:
            if _garbled_token(alpha[0]):
                continue
            if (r.entity_type != "PERSON" and len(alpha[0]) <= 4
                    and _window_garbled(text, r.start, r.end)):
                continue
        elif (sum(_garbled_token(t) for t in alpha) > 0.5 * len(alpha)):
            continue
        if (r.entity_type == "PERSON" and len(alpha) == 1
                and alpha[0].isupper()):
            continue        # SCADA, ICEAS: an acronym, not a person
        if (words and r.entity_type == "PERSON" and len(alpha) >= 2
                and not _re.search(r"\b[A-Z]\.", seg)
                and all(t.isalpha() and _is_ordinary_word(t, words)
                        for t in alpha)):
            continue        # "Analog Input", "Selector Switches"
        if words and (seg.isupper() or len(alpha) == 1):
            if (r.entity_type == "LOCATION"
                    and _STATE_AFTER.match(text, r.end)):
                out.append(r)       # "BOLIVIA, NORTH CAROLINA"
                continue
            if (r.entity_type == "ORGANIZATION"
                    and (_ORG_LEGAL.search(seg) or _ORG_KEYWORD.search(seg))):
                out.append(r)
                continue
            if all(t.isalpha() and _is_ordinary_word(t, words) for t in alpha):
                continue
        out.append(r)
    return out


def _zip_in_context(text: str, r, results) -> bool:
    """A bare 5-digit number is a ZIP only beside a state, a "zip" label or
    a detected place; in specs it is usually a section or part number."""
    seg = text[r.start:r.end]
    if not _re.fullmatch(r"\d{5}", seg):
        return True
    ls = text.rfind("\n", 0, r.start) + 1
    before = text[max(ls, r.start - 40):r.start]
    if _STATE_BEFORE_ZIP.search(before):
        return True
    return any(o.entity_type == "LOCATION" and 0 <= r.start - o.end <= 3
               for o in results)


def _propagation_patterns(per_segment, segments, entities, known=None,
                          lower_words=None):
    """Build regexes for values/names seen anywhere in the document, plus
    *known* (entity_type, value) pairs carried over from other documents of
    the same project."""
    from .entities import is_org_boilerplate
    exact: dict[str, str] = {}      # normalized value -> entity type
    name_parts: set[str] = set()
    wanted = set(entities) if entities is not None else None
    if lower_words is None:
        lower_words = _lower_words(segments)
    for ent, val in known or ():
        if wanted is not None and ent not in wanted:
            continue
        val = " ".join(str(val).split())
        if not _known_value_trusted(ent, val):
            continue
        if ent == "PERSON":
            # an old false positive ("Pipe Hangers") must not come back
            # through the project's memory
            parts = _re.findall(r"[^\W\d_]+", val)
            dw = _dict_words()
            if (_is_ordinary_phrase(val, lower_words or ())
                    or (dw and all(_is_ordinary_word(t, dw) for t in parts))):
                continue
        exact.setdefault(val.lower(), ent)
        if ent == "ORGANIZATION":
            core = _ORG_SUFFIX.sub("", val).strip(" ,.")
            if (core != val and len(core) >= 5
                    and not is_org_boilerplate(core)
                    and core.lower() not in _NAME_PART_STOP):
                exact.setdefault(core.lower(), "ORGANIZATION")
    for seg, matches in zip(segments, per_segment):
        for r in matches:
            if r.entity_type not in _PROPAGATE_EXACT:
                continue
            val = " ".join(seg[r.start:r.end].split())
            if len(val) < 4:
                continue
            if r.entity_type == "LOCATION" and len(val) < 6:
                continue
            # never spread an ordinary contract word that slipped through
            if (r.entity_type in ("PERSON", "ORGANIZATION", "LOCATION")
                    and (is_org_boilerplate(val)
                         or val.lower() in _NAME_STOP)):
                continue
            exact.setdefault(val.lower(), r.entity_type)
            if r.entity_type == "ORGANIZATION":
                # "Highspring LLC" also appears as plain "Highspring"
                core = _ORG_SUFFIX.sub("", val).strip(" ,.")
                if (core != val and len(core) >= 5
                        and core.lower() not in _NAME_STOP
                        and core.lower() not in _NAME_PART_STOP):
                    exact.setdefault(core.lower(), "ORGANIZATION")
            if r.entity_type == "PERSON":
                parts = _re.findall(r"[^\W\d_]+(?:['’\-][^\W\d_]+)*", val)
                if len(parts) >= 2:      # only full names seed part-matching
                    for p in parts:
                        if (len(p) >= 3 and p.lower() not in _NAME_PART_STOP
                                and p.lower() not in lower_words
                                and p.lower() not in _NAME_STOP
                                and p.lower() not in _TITLE_AFTER_COMMA):
                            name_parts.add(p.lower())
    patterns = []
    # A one-word value that the documents also use in lowercase ("consumer",
    # "banks") is an ordinary word: only its Capitalized form is spread.
    # longest first so the full value wins over its fragments
    for val in sorted(exact, key=len, reverse=True)[:5000]:
        pat = _re.escape(val).replace(r"\ ", r"\s+")
        if val[0].isalnum():
            pat = r"(?<![A-Za-z0-9])" + pat
        if val[-1].isalnum():
            pat = pat + r"(?![A-Za-z0-9])"
        patterns.append((exact[val], _re.compile(pat, _re.IGNORECASE),
                         val in lower_words))
    if name_parts and (entities is None or "PERSON" in entities):
        alt = "|".join(_re.escape(p) for p in
                       sorted(name_parts, key=len, reverse=True)[:5000])
        patterns.append(("PERSON", _re.compile(
            r"(?<![A-Za-z0-9_])(?:" + alt + r")(?:['’]s)?(?![A-Za-z0-9_])",
            _re.IGNORECASE), True))
    return patterns


def _propagated_spans(text, patterns):
    out = []
    for ent, rx, is_name_part in patterns:
        for m in rx.finditer(text):
            if is_name_part:
                w = m.group(0)
                # names are written Capitalized or ALL-CAPS; a lowercase hit
                # is the ordinary word, not the person
                if not w[0].isupper():
                    continue
            out.append(_Match(ent, m.start(), m.end(), 0.8))
    return out


_HYPHEN_AFTER = _re.compile(r"-[A-Z][A-Za-z]{2,}(?![A-Za-z])")
_HYPHEN_BEFORE = _re.compile(r"(?<![A-Za-z])[A-Z][A-Za-z]{2,}-$")


def _extend_hyphen_places(results, text):
    """"FL-HILLSBOROUGH": a place written as STATE-COUNTY is one value; a
    detected half pulls the hyphen-joined half in with it."""
    out = []
    for r in results:
        if r.entity_type == "LOCATION":
            s, e = r.start, r.end
            m = _HYPHEN_AFTER.match(text, e)
            if m:
                e = m.end()
            m = _HYPHEN_BEFORE.search(text[max(0, s - 40):s])
            if m:
                s = max(0, s - 40) + m.start()
            if (s, e) != (r.start, r.end):
                r = _Match("LOCATION", s, e, float(r.score))
        out.append(r)
    return out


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
    known_values=None,
    on_progress=None,
    preserve_engineering: bool = True,
    custom_terms: Optional[list[str]] = None,
    ignore_terms: Optional[list[str]] = None,
) -> RedactionResult:
    """Redact *text*.

    entities: None = every entity the engine knows; a list = only those
    types; an EMPTY list = no automatic detection at all (only the
    always-redact terms apply).
    """
    if not text:
        if on_progress:
            on_progress(1, 1)
        return RedactionResult(text="", mode=mode)

    if mode == "reversible" and vault is None:
        raise ValueError("reversible mode requires a Vault instance")

    term_rx = _compile_custom_terms(custom_terms)
    ign_rx = _compile_custom_terms(ignore_terms)

    # Stream large inputs through the detector segment by segment so peak
    # memory stays bounded regardless of document size.
    segments = _segment(text, max_segment_chars)
    total = len(segments)

    # Pass 1 — detect per segment.
    lower_words = _lower_words(segments)
    per_segment = []
    for i, seg in enumerate(segments):
        per_segment.append(_detect_segment(
            seg, analyzer, entities, score_threshold, preserve_engineering,
            lower_words))
        if on_progress:
            on_progress(i + 1, total)

    # Pass 2 — propagate every known-sensitive value/name document-wide,
    # then apply ignore/always-redact lists and splice.
    patterns = _propagation_patterns(per_segment, segments, entities,
                                     known_values, lower_words)
    out_parts: list[str] = []
    all_spans: list[Span] = []
    totals: Counter = Counter()
    base = 0
    for seg, matches in zip(segments, per_segment):
        r = _apply_segment(seg, matches, patterns, mode, destructive_marker,
                           vault, term_rx, ign_rx)
        out_parts.append(r.text)
        for s in r.spans:
            all_spans.append(Span(s.entity_type, s.start + base,
                                  s.end + base, s.text, s.replacement))
        totals.update(r.entity_counts)
        base += len(seg)
    return RedactionResult(text="".join(out_parts), spans=all_spans,
                           entity_counts=dict(totals), mode=mode)


def _detect_segment(
    text: str,
    analyzer,
    entities: Optional[list[str]],
    score_threshold: float,
    preserve_engineering: bool = True,
    lower_words=None,
) -> list:
    """Run every detector + precision filter on one segment; return matches."""
    if entities is not None and not entities:
        return []       # nothing ticked: no automatic detection
    results = analyzer.analyze(text, entities, score_threshold)
    if entities is not None:
        # never let the engine return a type the policy didn't ask for
        wanted = set(entities)
        results = [r for r in results if r.entity_type in wanted]
    # Recover ALL-CAPS names NER missed (form fields, headers) before any
    # filtering — recovered hits still run the precision filters below.
    results = _merge_case_normalized(
        results, text, analyzer, entities, score_threshold)
    results = _tidy(results, text)
    results = _drop_ordinary_phrases(results, text, lower_words)
    if preserve_engineering:
        results = _drop_technical_noise(results, text, lower_words)
        # technical documents are full of 5-digit section and part numbers
        results = [r for r in results if r.entity_type != "US_ZIP"
                   or _zip_in_context(text, r, results)]
    # Name-recall boosters (only when PERSON is in scope):
    #  * extend "LAST, FIRST" so a comma-separated given name isn't left behind
    #  * recover names that sit after a form label ("APPLICANT …", "Name: …")
    if entities is None or "PERSON" in entities:
        results = _extend_comma_given_names(results, text)
        results.extend(_label_name_spans(text))
    if preserve_engineering:
        # MONEY and US_ZIP are exempt: a bare amount ("60.00") or a ZIP+4
        # ("27127-1043") also fits the engineering section/drawing-number
        # shape, and preserving it would leak the very value the user asked to
        # protect. Neither is ever an engineering identifier.
        results = [r for r in results
                   if r.entity_type in ("MONEY", "US_ZIP", "URL",
                                        "EMAIL_ADDRESS")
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
            # a digit run the phone rule rejects is still a number someone
            # flagged: keep long ones as a generic identifier
            if (sum(c.isdigit() for c in seg) >= 8 and "/" not in seg
                    and (entities is None or "ID_NUMBER" in entities)):
                kept.append(_Match("ID_NUMBER", r.start, r.end, 0.4))
            continue
        if r.entity_type == "PERSON" and not _person_plausible(
                text, r.start, r.end):
            continue
        kept.append(r)
    # Labelled identifiers are added AFTER the preserve filter: a value that
    # follows "Passport" / "Account" / "Employee ID" is sensitive whatever
    # its shape.
    kept.extend(_labeled_value_spans(text, entities))
    return _tidy(kept, text)


def _apply_segment(
    text: str,
    results: list,
    propagation: list,
    mode: str,
    destructive_marker: str,
    vault: Optional[Vault],
    custom_term_rx: Optional[list] = None,
    ignore_term_rx: Optional[list] = None,
) -> RedactionResult:
    results = list(results)
    if propagation:
        results.extend(_propagated_spans(text, propagation))
    results = _extend_hyphen_places(results, text)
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
    # Custom always-redact terms: score 1.0, so on overlap the merged span is
    # labelled CUSTOM_TERM and covers both the term and the detector hit.
    for rx in custom_term_rx or []:
        for m in rx.finditer(text):
            results.append(_Match("CUSTOM_TERM", m.start(), m.end(), 1.0))
    chosen = _resolve_overlaps(results)

    spans: list[Span] = []
    counts: Counter = Counter()

    # Build replacements, then splice from the end so indices stay valid.
    for r in chosen:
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


def _redact_segment(text, analyzer, entities, score_threshold, mode,
                    destructive_marker, vault, preserve_engineering=True,
                    custom_term_rx=None, ignore_term_rx=None):
    """Single-segment convenience wrapper (kept for callers/tests)."""
    matches = _detect_segment(text, analyzer, entities, score_threshold,
                              preserve_engineering)
    patterns = _propagation_patterns([matches], [text], entities)
    return _apply_segment(text, matches, patterns, mode, destructive_marker,
                          vault, custom_term_rx, ignore_term_rx)
