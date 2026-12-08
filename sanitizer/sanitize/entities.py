"""Custom entity patterns.

These are used two ways:
  1. Registered as Presidio PatternRecognizers (when Presidio is available).
  2. Consumed directly by the lightweight regex fallback analyzer.

Keeping them in one place guarantees both code paths agree.
"""
from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class CustomPattern:
    entity: str
    regex: str
    score: float
    flags: int = 0


# High-signal secrets/credentials that generic NER never catches but which
# are the MOST important things to keep away from an external LLM.
CUSTOM_PATTERNS: list[CustomPattern] = [
    CustomPattern(
        "AWS_ACCESS_KEY",
        r"\b(?:AKIA|ASIA|AROA|AIDA)[0-9A-Z]{16}\b",
        0.85,
    ),
    CustomPattern(
        "PRIVATE_KEY_BLOCK",
        r"-----BEGIN (?:RSA |EC |OPENSSH |DSA |PGP )?PRIVATE KEY-----"
        r"[\s\S]*?-----END (?:RSA |EC |OPENSSH |DSA |PGP )?PRIVATE KEY-----",
        0.95,
    ),
    CustomPattern(
        "API_KEY",
        # Common provider key shapes + generic long high-entropy secrets.
        r"\b("
        r"sk-[A-Za-z0-9_\-]{20,}"          # OpenAI-style
        r"|xox[baprs]-[A-Za-z0-9\-]{10,}"  # Slack
        r"|gh[pousr]_[A-Za-z0-9]{20,}"      # GitHub
        r"|AIza[0-9A-Za-z\-_]{35}"          # Google API
        r"|glpat-[A-Za-z0-9\-_]{20,}"       # GitLab PAT
        r")\b",
        0.8,
    ),
    CustomPattern(
        "API_KEY",
        # key=... / token: ... assignments with a long value
        r"(?i)\b(?:api[_-]?key|secret|token|passwd|password|bearer)\b"
        r"\s*[:=]\s*[\"']?[A-Za-z0-9_\-\.]{16,}[\"']?",
        0.6,
    ),
    # --- Money / currency amounts ------------------------------------------
    # Contracts, pay rates, salaries and invoices: often the single most
    # sensitive figure in a document, and Presidio has no money recognizer of
    # its own. Four shapes, highest-confidence first. Bare two-decimal amounts
    # (e.g. a pay rate "60.00" on its own line in a form) are deliberately
    # caught at a lower score so they survive the engineering-preserve filter
    # — see text_redactor._redact_segment, which exempts MONEY from it.
    CustomPattern(
        "MONEY",
        # symbol-prefixed: $60.00, US$500, £50, €1,200.50, ¥2,000,000
        r"(?:(?:US|AU|CA|NZ|HK|SG)?\$|€|£|¥|₹)\s?\d{1,3}(?:[,\s]?\d{3})*(?:\.\d{1,2})?",
        0.85,
    ),
    CustomPattern(
        "MONEY",
        # currency code before the amount: USD 60, EUR 1,200.50
        r"(?i)\b(?:USD|EUR|GBP|CAD|AUD|JPY|CHF|CNY|RMB)\s?\d{1,3}(?:,\d{3})*(?:\.\d{1,2})?\b",
        0.8,
    ),
    CustomPattern(
        "MONEY",
        # currency code or word after the amount: 60.00 USD, 75 dollars
        r"(?i)\b\d{1,3}(?:,\d{3})*(?:\.\d{1,2})?\s?"
        r"(?:USD|EUR|GBP|CAD|AUD|dollars?|euros?|pounds?)\b",
        0.8,
    ),
    CustomPattern(
        "MONEY",
        # thousands-separated with cents, no symbol: 1,200.00
        r"\b\d{1,3}(?:,\d{3})+\.\d{2}\b",
        0.6,
    ),
    CustomPattern(
        "MONEY",
        # bare two-decimal amount: 60.00, 1200.50 (incl. end-of-sentence
        # "60.00."). Excludes ratios/thresholds that start "0.", percentages,
        # and section/version numbers where the dot CONTINUES the run
        # (16.05.A, 1.005) — but a trailing sentence period is fine.
        r"(?<![\d.,])(?!0\.)\d{1,4}\.\d{2}(?![\d%])(?!\.\w)",
        0.45,
    ),
    # --- US ZIP / postal codes ---------------------------------------------
    # NER (LOCATION) misses bare 5-digit ZIPs, especially when form conversion
    # strands them on their own line away from the "Zip:" label. A ZIP is
    # identity PII, so over-redacting a stray 5-digit number is the safe error.
    CustomPattern("US_ZIP", r"\b\d{5}-\d{4}\b", 0.75),   # ZIP+4
    # bare 5-digit, but NOT when it's a slice of a longer hyphenated/number run
    # (drawing numbers like 32203-017, part codes) — those stay intact. A
    # trailing sentence period ("27127.") is still a ZIP; a trailing ".digit"
    # or "-digit" means it's part of a larger number.
    CustomPattern("US_ZIP", r"(?<![\d\-.])\d{5}(?![\d\-])(?!\.\d)", 0.4),
    # --- Long bare numbers / identifiers -----------------------------------
    # Account, licence, policy, case and member numbers rarely carry a shape
    # a specific recognizer knows. Any run of 8+ digits (optionally grouped
    # with spaces/hyphens) that no better recognizer claimed is treated as an
    # identifier. Engineering drawing/part numbers are spared by the preserve
    # filter when that option is on.
    CustomPattern(
        "ID_NUMBER",
        # 8+ digits in a row; or hyphen-grouped digits totalling 8+; or
        # card-style groups of four. Plain space-separated number rows
        # (table columns, chart axes) are deliberately NOT matched.
        r"(?<![\w.\-/])(?:\d{8,}"
        r"|(?=(?:-?\d){8})\d{2,}(?:-\d{2,}){1,5}"
        r"|\d{4}(?: \d{4}){1,4})(?![\w\-/]|\.\d)",
        0.36,   # just above the threshold: any specific recognizer outranks it
    ),
    # long hex strings: document hashes, e-signature envelope ids, GUIDs
    CustomPattern(
        "ID_NUMBER",
        r"(?i)(?<![\w\-])(?=[0-9a-f\-]*\d)(?:[0-9a-f]{24,}"
        r"|[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})(?![\w\-])",
        0.6,
    ),
    # --- Dates written with spaced separators ("05 / 22 / 2026") ------------
    # e-signature stamps print dates this way and NER does not read them.
    CustomPattern(
        "DATE_TIME",
        r"(?<![\d/])\d{1,2}\s{1,2}[/\-.]\s{1,2}\d{1,2}\s{1,2}[/\-.]\s{1,2}\d{2,4}(?![\d/])",
        0.6,
    ),
    # --- Company names with a legal suffix ----------------------------------
    # NER misses a company standing alone on a line (letterhead, signature
    # block). The suffix is an unambiguous marker.
    CustomPattern(
        "ORGANIZATION",
        # (?-i:…) — Presidio compiles patterns case-insensitively, which
        # would turn "including but not limited" into a company name.
        r"(?-i:\b(?:[A-Z][A-Za-z0-9&'’\-]*[ \t]+){1,5}"
        r"(?:LLC|L\.L\.C\.|LLP|L\.L\.P\.|PLLC|Inc\.?|Incorporated|Corp\.?|"
        r"Corporation|Ltd\.?|Limited|GmbH|PLC|N\.A\.|LP)"
        r"(?![A-Za-z]))",
        0.7,
    ),
    # letter-prefixed IDs: A12345678, AB-1234567
    CustomPattern(
        "ID_NUMBER",
        r"(?-i:(?<![\w\-])[A-Z]{1,3}[\- ]?\d{7,}(?![\w\-]))",
        0.36,
    ),
    # --- GPS coordinates -----------------------------------------------------
    CustomPattern(
        "LOCATION",
        r"(?<![\w.])-?\d{1,3}\.\d{3,8}\s*°?\s*[NS]?\s*,\s*-?\d{1,3}\.\d{3,8}\s*°?\s*[EW]?(?![\w.])",
        0.6,
    ),
    # --- Suite / apartment / unit lines -------------------------------------
    CustomPattern(
        "LOCATION",
        r"\b(?:Suite|Ste\.?|Apt\.?|Apartment|Unit|Bldg\.?|Building|Floor|Fl\.?|Room|Rm\.?|PMB|Box)"
        r"[ \t]*#?[ \t]*\d{1,5}[A-Z]?\b",
        0.5,
    ),
    # --- two-letter state before a ZIP code ("Atlanta, GA 30301") ------------
    CustomPattern(
        "LOCATION",
        r"(?-i:\b(?:A[LKZR]|C[AOT]|D[EC]|FL|GA|HI|I[DLNA]|K[SY]|LA|M[EDAINSOT]|"
        r"N[EVHJMYCD]|O[HKR]|PA|RI|S[CD]|T[NX]|UT|V[TA]|W[AVIY]|PR))"
        r"(?=,?[ \t]+\d{5}(?:-\d{4})?(?!\d))",
        0.5,
    ),
    # --- PO boxes ------------------------------------------------------------
    CustomPattern(
        "LOCATION",
        r"(?i)\bP\.?\s?O\.?\s?Box\s+\d{1,7}\b",
        0.7,
    ),
    # --- ALL-CAPS street addresses (drawing title blocks) --------------------
    # Long street words and unambiguous abbreviations only: on drawings ST,
    # CT, DR, PL and WAY are equipment abbreviations, not streets.
    CustomPattern(
        "LOCATION",
        r"(?-i:\b\d{1,6}[ \t]+(?:[NSEW]\.?[ \t]+)?(?:[A-Z][A-Z0-9.'-]*[ \t]+){1,4}"
        r"(?:STREET|AVENUE|AVE|BOULEVARD|BLVD|ROAD|RD|LANE|LN|DRIVE|COURT|"
        r"PLACE|CIRCLE|TERRACE|HIGHWAY|HWY|PARKWAY|PKWY)\b\.?)",
        0.6,
    ),
    # --- Street addresses ---------------------------------------------------
    # Tagged LOCATION so it tokenizes with the rest of the address and is on
    # by default. Catches "280 Alexander Preston Ln" as ONE span — the leading
    # building number would otherwise leak when NER grabs only the street name
    # (often mislabeling it PERSON). Case-sensitive on Title-case street words
    # + a known suffix keeps it from eating ordinary "<number> <Words>" text.
    CustomPattern(
        "LOCATION",
        r"(?-i:\b\d{1,6}\s+(?:[NSEW]\.?\s+)?(?:[A-Z][A-Za-z0-9.'-]*\s+){1,5}"
        r"(?:Street|St|Avenue|Ave|Av|Boulevard|Blvd|Road|Rd|Lane|Ln|Drive|Dr|"
        r"Court|Ct|Place|Pl|Way|Circle|Cir|Terrace|Ter|Highway|Hwy|Parkway|Pkwy|"
        r"Trail|Trl|Loop|Pike|Row|Square|Sq)\.?"
        r"(?:\s+(?:Suite|Ste|Apt|Unit|#)\s*\w+)?\b)",
        0.6,
    ),
]


# ----------------------------------------------------------------------
#  Organization boilerplate stoplist
# ----------------------------------------------------------------------
# NER tags a lot of ordinary contract/legal language as ORGANIZATION ("the
# Agreement", "Party", "FLSA", "Section"). None of it is sensitive, and left
# in it shreds readability and inflates redaction counts. An ORGANIZATION span
# whose normalized text (lowercased, de-articled, punctuation-stripped) is in
# this set is dropped. Real company names like "Highspring LLC" normalize to
# "highspring llc" and are NOT in the set, so they still get redacted.
ORG_BOILERPLATE: frozenset[str] = frozenset({
    # the app's own section headings ("Text in drawing 1 (OCR)")
    "ocr",
    "agreement", "addendum", "exhibit", "schedule", "appendix", "attachment",
    "section", "article", "clause", "paragraph", "recital", "preamble",
    "party", "parties", "either party", "each party", "both parties",
    "disclosing party", "receiving party", "third party",
    "company", "consultant", "client", "employer", "employee", "contractor",
    "subcontractor", "vendor", "supplier", "customer", "licensee", "licensor",
    "lessor", "lessee", "landlord", "tenant", "buyer", "seller", "purchaser",
    "terms", "conditions", "terms and conditions", "confidential information",
    "effective date", "governing law", "force majeure", "indemnification",
    "indemnity", "arbitration", "severability", "warranty", "warranties",
    "liability", "damages", "notice", "notices", "signature", "print name",
    "title", "date", "witness", "attn", "state", "federal", "government",
    "department", "board", "committee", "fair labor standards act", "flsa",
    "fmla", "eeoc", "ada", "hipaa", "pto", "w2", "1099", "irs", "ssa",
    "llc", "inc", "corp", "ltd", "co", "lp", "llp", "pllc", "plc",
    # form-field acronyms/labels NER mislabels as companies on HR/legal scans
    "ssn", "dob", "dl", "dln", "ssn trace", "fcra", "mvr", "dmv", "ein",
    "vin", "ofac", "poe", "aka", "dba", "eeo", "nc", "id",
    # defined terms / ordinary nouns of contracts that NER capitalisation
    # fools into PERSON or ORGANIZATION
    "services", "service", "work", "project", "projects", "products",
    "deliverables", "statement of work", "statements of work", "clients",
    "consultants", "employees", "contractors", "customers", "vendors",
    "addendums", "addenda", "agreements", "exhibits", "schedules",
    "company or client", "client or company", "effective", "term",
    "termination", "confidentiality", "fees", "expenses", "property",
    "intellectual property", "work product", "representative",
    "representatives", "affiliate", "affiliates", "subsidiary",
    "subsidiaries", "successor", "successors", "assigns", "law", "court",
    "courts", "manager", "management", "human resources", "payroll",
    "usually", "including", "limited",
    "owner", "owners", "engineer", "engineers", "contractor", "contractors",
    "bidder", "bidders", "subcontractor", "subcontractors", "manufacturer",
    "supplier", "architect", "inspector",
    "consumer", "consumers", "compliance", "banks", "bank", "birth", "fair",
    "records", "no records", "no records found", "social security",
    "date of birth", "report", "confirmation",
})


def _normalize_org(span_text: str) -> str:
    """Normalize an ORGANIZATION span for stoplist comparison."""
    import re as _re
    s = span_text.lower().strip()
    s = _re.sub(r"^(the|this|that|a|an)\s+", "", s)
    s = _re.sub(r"[^a-z0-9 ]+", " ", s)
    return " ".join(s.split())


def is_org_boilerplate(span_text: str) -> bool:
    s = _normalize_org(span_text)
    if not s:
        return True
    if s in ORG_BOILERPLATE:
        return True
    # Named statutes/regulations are laws, not organizations — NER tags things
    # like "Fair Credit Reporting Act" or "Americans with Disabilities Act" as
    # companies on legalese forms. Drop any span that ends in "act"/"regulation".
    if s.endswith(" act") or s.endswith(" regulation") or s == "act":
        return True
    return False


# Fallback-only regexes for structured PII (Presidio has its own, better,
# recognizers for these; these exist so the app still redacts the obvious
# stuff even if Presidio/spaCy failed to load).
FALLBACK_PATTERNS: list[CustomPattern] = [
    CustomPattern("EMAIL_ADDRESS",
                  r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b", 0.9),
    CustomPattern("PHONE_NUMBER",
                  r"(?<!\w)(?:\+?\d{1,3}[\s.\-]?)?(?:\(\d{2,4}\)[\s.\-]?)?"
                  r"\d{3}[\s.\-]?\d{3,4}[\s.\-]?\d{0,4}(?!\w)", 0.5),
    CustomPattern("CREDIT_CARD",
                  r"\b(?:\d[ \-]?){13,19}\b", 0.5),
    CustomPattern("US_SSN",
                  r"\b\d{3}-\d{2}-\d{4}\b", 0.85),
    CustomPattern("IP_ADDRESS",
                  r"\b(?:(?:25[0-5]|2[0-4]\d|1?\d?\d)\.){3}"
                  r"(?:25[0-5]|2[0-4]\d|1?\d?\d)\b", 0.7),
    CustomPattern("URL",
                  r"\bhttps?://[^\s)\]<>\"']+", 0.7),
    CustomPattern("IBAN_CODE",
                  r"\b[A-Z]{2}\d{2}[A-Z0-9]{11,30}\b", 0.7),
]


def compiled(patterns: list[CustomPattern]) -> list[tuple[CustomPattern, re.Pattern]]:
    return [(p, re.compile(p.regex, p.flags)) for p in patterns]


# ----------------------------------------------------------------------
#  Engineering-preserve allowlist
# ----------------------------------------------------------------------
# Detected spans whose FULL text matches one of these patterns are NOT
# redacted: they are engineering identifiers that NER frequently mislabels as
# PERSON/DATE_TIME/LOCATION (audit on real specs showed ~1/3 of redactions
# were such collateral). Patterns are anchored full-match and require either
# digits or a standards/spec keyword, so real personal names never match.
PRESERVE_ENGINEERING_PATTERNS: list[str] = [
    # standards references: ASTM A529, ANSI B16.1, NFPA 70, ANSI/AWWA C550...
    r"(?:ASTM|ANSI|AWWA|NEMA|NFPA|IEEE|ASME|AISC|ACI|ISO|IEC|UL|CSA|OSHA|"
    r"ASHRAE|AASHTO|SSPC|API|AGMA|HI|ANS)(?:/[A-Z]+)?(?:\s+[A-Z]{1,5})?[\s\-]?[A-Z]?\d[\w\.\-/]*",
    # bare standards-body names (NER tags these ORGANIZATION when the
    # organization checkbox is on; they are never sensitive)
    r"(?:ASTM|ANSI|AWWA|NEMA|NFPA|IEEE|ASME|AISC|ACI|ISO|IEC|UL|CSA|OSHA|"
    r"ASHRAE|AASHTO|SSPC|AGMA|NIST|NSF|FM|IECEx|ATEX)(?:\s+International)?",
    # instrument / equipment tag codes: AI-42, ZI-42, BL-101, VCP-41001, AC308
    r"[A-Z]{1,6}-?\d{1,6}[A-Z]{0,2}",
    # drawing / spec section numbers: 32203-017, 03-04-20, 16.05.A
    r"\d{2,5}(?:[\-\.]\d{1,5}){1,3}[A-Z]?",
    # durations & numeric ranges: "0 to 120 seconds", "5-10 minutes", "24 hours"
    r"\(?\d+(?:\.\d+)?\s*(?:to|through|thru|[\-–])\s*\d+(?:\.\d+)?\s*"
    r"(?:seconds?|secs?|minutes?|mins?|hours?|hrs?|days?|weeks?|ms|milliseconds?)\)?",
    r"\(?\d+(?:\.\d+)?\s*(?:seconds?|secs?|minutes?|mins?|hours?|hrs?|days?|"
    r"weeks?|ms|milliseconds?)(?:\s*/\s*\w+)?\)?",
    # series/model/type/class/grade designations: "Series 5200", "Type 316L",
    # "Class 150", "Grade B", "Schedule 80", "Model 2400"
    r"(?:Series|Model|Type|Class|Grade|Schedule|Style|Size)\s+[A-Z0-9][\w\.\-/]*",
    # multi-part underscore identifiers (PLC/SCADA tag names):
    # ACME_BLOWER_POS_ALT, BlLWER1_Bearing_Temp, AER_BWR_4011 — including
    # deliberately misspelled ones: defects in tag databases are evidence and
    # must survive verbatim.
    r"[A-Za-z][A-Za-z0-9]*(?:_[A-Za-z0-9]+)+",
    # PLC-style addresses: Local:8:I.Data, Program:MainRoutine.Tag[3]
    r"[A-Za-z][\w\-]*(?::[\w\.\[\]\-\{\}/]+)+",
]


# ----------------------------------------------------------------------
#  Catalog of selectable entity types (drives the policy checkboxes in the UI)
# ----------------------------------------------------------------------
ENTITY_CATALOG: list[dict] = [
    {"key": "PERSON",            "label": "Person names",                 "group": "Identity"},
    {"key": "ORGANIZATION",      "label": "Organization / company names — broad: also hits vendors, manufacturers and agencies named in specs. For one client's name only, prefer the “Always redact” list.", "group": "Identity"},
    {"key": "NRP",               "label": "Nationality / religion / political", "group": "Identity"},
    {"key": "US_SSN",            "label": "US Social Security numbers",   "group": "Identity"},
    {"key": "US_ITIN",           "label": "US ITIN numbers",              "group": "Identity"},
    {"key": "US_PASSPORT",       "label": "US passport numbers",         "group": "Identity"},
    {"key": "US_DRIVER_LICENSE", "label": "US driver's licenses",        "group": "Identity"},
    {"key": "MEDICAL_LICENSE",   "label": "Medical license numbers",     "group": "Identity"},
    {"key": "ID_NUMBER",         "label": "Other ID / account numbers — employee, member, policy, case and any long number", "group": "Identity"},
    {"key": "EMAIL_ADDRESS",     "label": "Email addresses",             "group": "Contact"},
    {"key": "PHONE_NUMBER",      "label": "Phone numbers",               "group": "Contact"},
    {"key": "LOCATION",          "label": "Locations / addresses",       "group": "Contact"},
    {"key": "US_ZIP",            "label": "US ZIP / postal codes",       "group": "Contact"},
    {"key": "URL",               "label": "Web addresses (URLs)",        "group": "Contact"},
    {"key": "MONEY",             "label": "Money / currency amounts — pay rates, salaries, contract values, invoice totals ($60.00, USD 1,200, 90.00).", "group": "Financial"},
    {"key": "CREDIT_CARD",       "label": "Credit card numbers",         "group": "Financial"},
    {"key": "US_BANK_NUMBER",    "label": "US bank account numbers",     "group": "Financial"},
    {"key": "IBAN_CODE",         "label": "IBAN codes",                  "group": "Financial"},
    {"key": "CRYPTO",            "label": "Crypto wallet addresses",     "group": "Financial"},
    {"key": "IP_ADDRESS",        "label": "IP addresses",                "group": "Technical"},
    {"key": "API_KEY",           "label": "API keys & tokens",           "group": "Technical"},
    {"key": "AWS_ACCESS_KEY",    "label": "AWS access keys",             "group": "Technical"},
    {"key": "PRIVATE_KEY_BLOCK", "label": "Private key blocks (PEM)",    "group": "Technical"},
    {"key": "DATE_TIME",         "label": "Dates & times",               "group": "Other"},
]
