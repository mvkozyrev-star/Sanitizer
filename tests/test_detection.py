"""Regression suite for the REAL detector (Presidio + spaCy).

Every case here was a reproduced leak or false positive. MUST_REDACT values
may never survive in the output; MUST_KEEP text must stay readable. Skipped
when Presidio / a spaCy model isn't installed (the regex-fallback machinery is
covered by test_sanitize.py).
"""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sanitizer.config import DEFAULTS  # noqa: E402
from sanitizer.sanitize import redact_text  # noqa: E402
from sanitizer.sanitize.analyzer import get_analyzer  # noqa: E402
from sanitizer.sanitize.text_redactor import _Match, _resolve_overlaps  # noqa: E402

ENTITIES = list(DEFAULTS["redaction"]["entities"])


@pytest.fixture(scope="module")
def analyzer():
    an = get_analyzer()
    if not an.engine_name.startswith("presidio"):
        pytest.skip("Presidio/spaCy not installed")
    return an


def run(analyzer, text, entities=None, **kw):
    return redact_text(text, analyzer,
                       entities=ENTITIES if entities is None else entities,
                       mode="destructive", **kw)


MUST_REDACT = [
    # labelled identifiers Presidio scores below the threshold
    ("Driver's License: NC 000123456789", ["000123456789"]),
    ("DL# 4471-2290-11", ["4471-2290-11"]),
    ("Passport 512345678", ["512345678"]),
    ("Passport No.: A1234567", ["A1234567"]),
    ("Bank routing 053000196 account 000123456789",
     ["053000196", "000123456789"]),
    ("CONFIDENTIAL - ACCOUNT 4455667788", ["4455667788"]),
    ("Employee ID: 44871", ["44871"]),
    ("Policy No. HX-2291-77", ["HX-2291-77"]),
    ("Member # 8840217", ["8840217"]),
    ("SSN: XXX-XX-9087", ["9087"]),
    ("my ssn is 512 44 9087", ["512 44 9087"]),
    ("DOB 04/12/1981", ["04/12/1981"]),
    ("Date of Birth: January 5, 1980", ["January 5, 1980"]),
    ("Card 4111 1111 1111 1111 exp 04/27", ["4111 1111 1111 1111", "04/27"]),
    ("Claim reference 20261104558871 was filed.", ["20261104558871"]),
    ("Username psandoval92 password: Tr0ub4dor&3",
     ["psandoval92", "Tr0ub4dor&3"]),
    ("Invoice INV-2026-00417 is overdue", ["INV-2026-00417"]),
    ("Medical record number MRN 00448217", ["00448217"]),
    ("Insurance Member ID W123456789", ["W123456789"]),
    ("Tax ID 56-1234567", ["56-1234567"]),
    ("VIN 1HGCM82633A004352", ["1HGCM82633A004352"]),
    ("MVR: License NC 12345678 Class C", ["12345678"]),
    ("GPS 36.0999, -80.2442", ["36.0999", "80.2442"]),
    ("Wire to acct ending 4471, routing #121000248", ["121000248"]),
    # found in a real e-signed agreement
    ("Signed\n05 / 22 / 2026\nDoc ID: a5524bedca6bf0f242d0e603af98cc846be1d98c",
     ["05 / 22 / 2026", "a5524bedca6bf0f242d0e603af98cc846be1d98c"]),
    ("Highspring LLC\nCONSULTANT EMPLOYMENT AGREEMENT\n(Highspring) (Consultant)",
     ["Highspring"]),
    ("Address 1: 500 Main Blvd\nAddress 2: Suite 120\nCity: Raleigh",
     ["500 Main", "Suite 120", "Raleigh"]),
    ("Mailing Address: 77 Quail Hollow, Bldg C   Phone: 555-0101\nState: North Carolina",
     ["77 Quail Hollow", "North Carolina"]),
    ("Envelope 3f2b8c1e-9a44-4d1b-8e21-0c5d7a9b1f33", ["3f2b8c1e"]),
    # names
    ("NAME SEARCHED SANDOVAL, PEARLA M   AKA: Pearl Sandoval-Ruiz",
     ["SANDOVAL", "PEARLA", "Pearl", "Ruiz"]),
    ("ORDER DATE 05-21-2026 Pearla Sandoval", ["Pearla", "Sandoval"]),
    ("Spouse - Fatima Al-Sayed; Mother's maiden name: Okonkwo",
     ["Fatima", "Al-Sayed", "Okonkwo"]),
    ("Employee Name: Daniel O'Connor", ["Daniel", "O'Connor"]),
    ("APPLICANT KOZYREV, MIKHAIL  DOB 04/12/1981", ["KOZYREV", "MIKHAIL"]),
    ("Name: Maria de la Cruz-Hernandez    Phone: (336) 555-0142",
     ["Maria", "Cruz-Hernandez", "555-0142"]),
    ("Operator: B. Thompson", ["Thompson"]),
    ("Prepared by: T. Nguyen, P.E.", ["Nguyen"]),
    ("Employee: JOHN Q PUBLIC", ["JOHN", "PUBLIC"]),
    ("Emergency contact: Siobhan O'Connor (wife) 919-555-0177",
     ["Siobhan", "919-555-0177"]),
    # a name found once is redacted everywhere, in any case/fragment
    ("This agreement is with Daniel O'Connor.\n\nSigned: O'CONNOR\n"
     "Mr. Oconnor's manager approved. Daniel's badge was issued.",
     ["O'CONNOR", "Daniel's", "Daniel "]),
    # addresses
    ("Address: 280 Alexander Preston Ln, Winston-Salem, NC 27127",
     ["280 Alexander Preston", "Winston-Salem", "27127"]),
    ("Mailing: PO Box 4471, Greensboro NC 27404-4471",
     ["PO Box 4471", "Greensboro", "27404-4471"]),
    # contact / secrets
    ("Email daniel.oconnor@highspring.com or +44 20 7946 0958",
     ["daniel.oconnor@highspring.com", "7946 0958"]),
    ("server 10.0.12.44 key sk-abcdefghijklmnopqrstuvwxyz123456",
     ["10.0.12.44", "sk-abcdefghijklmnopqrstuvwxyz123456"]),
    ("Pay Rate: $62.50 per hour; annual salary 130,000 USD",
     ["62.50", "130,000"]),
    ("between Highspring LLC and the Consultant", ["Highspring"]),
]


@pytest.mark.parametrize("text,secrets", MUST_REDACT)
def test_must_redact(analyzer, text, secrets):
    out = run(analyzer, text).text
    for s in secrets:
        assert s not in out, f"LEAK {s!r} in: {out!r}"


MUST_KEEP = [
    # the form-label recognizer must not invent names
    ("Employee Handbook acknowledgement is required.", ["Handbook"]),
    ("The Employee Benefits plan begins later.", ["Benefits"]),
    ("Employee Signature: ____", ["Signature"]),
    ("Candidate Experience Survey", ["Experience Survey"]),
    ("Applicant Tracking System", ["Tracking System"]),
    ("Ordered By Purchasing Department", ["Purchasing Department"]),
    ("Name of the Contractor shall be stated.", ["Contractor"]),
    # titles / credentials are not part of the name
    ("Employee shall report to Priya Raghunathan, VP Engineering.", ["VP"]),
    ("Jean-Luc Tremblay, CFO", ["CFO"]),
    # labels and layout survive
    ("APPLICANT KOZYREV, MIKHAIL", ["APPLICANT"]),
    ("Name: Maria Hernandez    Phone: (336) 555-0142", ["Name:", "    Phone:"]),
    ("Software License Agreement", ["Agreement"]),
    ("Password reset is required every 90 logins.", ["reset"]),
    ("Confidential and trade secret information of the Company.",
     ["information"]),
    ("Install the pin joint. per detail", ["joint"]),
    ("Signature: Signature:\nPrint Name: Print Name:\nTitle: Consultant Title:",
     ["Signature: Signature:", "Print Name: Print Name:"]),
    ("Attn: Contracts Manager", ["Attn", "Contracts Manager"]),
    ("Axis ticks 0 10 20 30 40 50 60 70 and loads 410 210 200",
     ["0 10 20 30 40 50 60 70", "410 210 200"]),
    ("Address 2: N/A", ["N/A"]),
    ("Address 1: Address 1: [LOCATION_2]", ["Address 1: Address 1:"]),
    ("State: State:\nCity: City:", ["State: State:", "City: City:"]),
    ("including but not limited to manuals; power is usually limited",
     ["including but not limited", "usually", "power is"]),
    ("Signed by P. Sandoval\nVIN 1HGCM82633A004352", ["\nVIN "]),
    ("Account Manager", ["Manager"]),
]


@pytest.mark.parametrize("text,keep", MUST_KEEP)
def test_must_keep(analyzer, text, keep):
    # ORGANIZATION is a deliberately broad NER type ("Purchasing Department"
    # is an organization); these cases pin the PERSON / identifier logic.
    ents = [e for e in ENTITIES if e != "ORGANIZATION"]
    out = run(analyzer, text, entities=ents).text
    for k in keep:
        assert k in out, f"OVER-REDACTED {k!r}: {out!r}"


def test_engineering_identifiers_survive_with_preserve(analyzer):
    text = ("Tag FIT-4011 per NEMA ICS 7. Drawing 32203-017 Rev C. "
            "Pump P-101 runs 24 hours. Contact Mark Davis 704-555-0188.")
    out = run(analyzer, text, preserve_engineering=True).text
    for k in ("FIT-4011", "32203-017", "P-101", "NEMA ICS 7"):
        assert k in out
    assert "Mark Davis" not in out and "704-555-0188" not in out


def test_empty_entity_list_detects_nothing(analyzer):
    text = "John Smith works at Acme Corp in Boston. Call 415-555-2671."
    res = run(analyzer, text, entities=[])
    assert res.text == text and not res.spans


def test_empty_entity_list_still_applies_custom_terms(analyzer):
    res = run(analyzer, "John Smith works at Acme Corp.", entities=[],
              custom_terms=["Acme Corp"])
    assert "Acme Corp" not in res.text and "John Smith" in res.text


def test_only_requested_entity_types_are_returned(analyzer):
    res = run(analyzer, "John Smith, 415-555-2671, Boston",
              entities=["PHONE_NUMBER"])
    assert {s.entity_type for s in res.spans} == {"PHONE_NUMBER"}
    assert "John Smith" in res.text


def test_ignore_terms_beat_propagation(analyzer):
    res = run(analyzer, "John Deere tractors. Met John Deere dealer.",
              ignore_terms=["John Deere"])
    assert res.text.count("John Deere") == 2


def test_overlapping_spans_are_merged_not_dropped():
    merged = _resolve_overlaps([_Match("PERSON", 0, 10, 0.85),
                                _Match("LOCATION", 5, 20, 0.6)])
    assert [(m.start, m.end, m.entity_type) for m in merged] == \
        [(0, 20, "LOCATION")]


def test_propagation_crosses_segments(analyzer):
    filler = ("The pump shall be installed per the drawings.\n" * 40)
    text = ("Agreement with Daniel O'Connor of Raleigh.\n" + filler
            + "Signature block: O'CONNOR\n")
    res = run(analyzer, text, max_segment_chars=600)
    assert "O'CONNOR" not in res.text


def test_reversible_round_trip(analyzer, tmp_path):
    from sanitizer.sanitize.vault import Vault
    vault = Vault(tmp_path / "v.db", tmp_path / "v.key")
    text = "Passport 512345678 belongs to Daniel O'Connor."
    res = redact_text(text, analyzer, entities=ENTITIES, mode="reversible",
                      vault=vault)
    assert "512345678" not in res.text and "O'Connor" not in res.text
    assert vault.unredact(res.text) == text
    vault.close()


def test_contract_terms_are_not_spread_by_propagation(analyzer):
    text = ("Company and its clients (individually a \"Client\"). The Client "
            "approves Services under each Addendum. Services for the Client "
            "are set out in the Addendum. Agreement with Daniel O'Connor.")
    out = run(analyzer, text).text
    assert out.count("Client") >= 3 and out.count("Services") == 2
    assert out.count("Addendum") == 2 and "O'Connor" not in out


def test_known_values_from_other_documents(analyzer):
    text = ("I understand that my position is classified by Highspring as "
            "exempt.\n(Highspring) (Consultant)\nsigned oconnor, d.")
    known = [("ORGANIZATION", "Highspring LLC"), ("ORGANIZATION", "usually"),
             ("PERSON", "Client"), ("PERSON", "Daniel O'Connor"),
             ("ORGANIZATION", "including but not limited")]
    res = redact_text(text + " It is usually not limited. Client.", analyzer,
                      entities=ENTITIES, mode="destructive",
                      known_values=known)
    assert "Highspring" not in res.text
    assert "usually" in res.text and "Client" in res.text


# ---- round 4: background-check report ---------------------------------
@pytest.mark.parametrize("text,secret", [
    ("Your confirmation number is 1472620. You may be asked for it.", "1472620"),
    ("PO Drawer, 123 Main Street, PMB 136\nSpringfield, IL 62704", "PMB 136"),
    ("Springfield, IL 62704\nPhone: 217-555-0142", "IL"),
    ("APPLICANT JOHN SMITH DOB XXXX02-02", "02-02"),
    ("DOB SEARCHED 02-02-XXXX SEARCH SCOPE", "02-02"),
    ("Note: SSN IS VALID. ISSUED IN ID\n", "IN ID"),
    ("See https://acme.instascreen.net/is/app/confirmation?guid=1 for details",
     "instascreen"),
])
def test_round4_must_redact(analyzer, text, secret):
    out = redact_text(text, analyzer, mode="destructive").text
    assert secret not in out, out


def test_common_word_org_not_spread_lowercase(analyzer):
    text = ("CONSUMER REPORT PROVIDED BY: Consumer Shield Inc.\n"
            "Hello John Smith, attached is your consumer report. "
            "A consumer reporting agency may contact banks about a consumer.")
    out = redact_text(text, analyzer, mode="destructive").text
    assert "consumer report" in out and "banks" in out, out


# ---- round 5: technical specifications -----------------------------------
SPEC = """BRUNSWICK COUNTY PUBLIC UTILITIES
Prepared by: Harlow Engineering Group, Inc.
911 Market Street, Wilmington, NC 28401

DIVISION 02 - SITE WORK
02110 CLEARING AND GRUBBING
02741 HOT MIX ASPHALT PAVEMENT
DIVISION 08 - DOORS AND WINDOWS
08330 OVERHEAD ROLLING DOORS
15050 PIPE HANGERS AND SUPPORTS

The Contractor shall perform all clearing and grubbing as shown.
The work includes site work, asphalt pavement, doors, windows and pipe hangers.
Hot mix asphalt, overhead rolling doors and supports per division 08.
Submit shop drawings to John R. Whitfield at jwhitfield@harlow-eng.com.
Questions may be directed to Sarah Dunmore of Brunswick County Public Utilities.
"""
SPEC_ENTS = ["PERSON", "ORGANIZATION", "EMAIL_ADDRESS", "PHONE_NUMBER",
             "LOCATION", "US_ZIP", "URL"]


def test_spec_headings_and_section_numbers_survive(analyzer):
    out = redact_text(SPEC, analyzer, entities=SPEC_ENTS, mode="destructive",
                      preserve_engineering=True).text
    for keep in ("02110 CLEARING AND GRUBBING", "02741 HOT MIX ASPHALT PAVEMENT",
                 "08330 OVERHEAD ROLLING DOORS", "15050 PIPE HANGERS AND SUPPORTS",
                 "DIVISION 08 - DOORS AND WINDOWS"):
        assert keep in out, out
    for secret in ("Whitfield", "Dunmore", "Harlow", "28401", "Brunswick",
                   "jwhitfield"):
        assert secret not in out, out


DRAWING = """BRUNSWICK COUNTY PUBLIC UTILITIES
BOLIVIA, NORTH CAROLINA
HARLOW ENGINEERING GROUP, INC.
911 MARKET STREET, WILMINGTON, NC 28401
RELEASED FOR CONSTRUCTION
E-1 ELECTRICAL LEGEND, ABBREVIATIONS AND NOTES
E-6 EXISTING MCC1 ONE-LINE DIAGRAM
E-20 PP1 PANEL SCHEDULE
CONTROL PANELS, BSCR
NEW SCREENING AND GRIT REMOVAL
POWER AND LIGHTING PLAN
ENGINEER OF RECORD: JAMES W. MERCER, P.E.
slbBls| HE I HE
[12] 20 | 1| RcPTEGDUBPAEIGT | 180 | 15 | ><T| 30
CONTRACTOR SHALL COORDINATE WITH DUKE ENERGY FOR SERVICE
"""


def test_drawing_text_keeps_labels_and_drops_garble(analyzer):
    out = redact_text(DRAWING, analyzer, entities=SPEC_ENTS,
                      mode="destructive", preserve_engineering=True).text
    for keep in ("RELEASED FOR CONSTRUCTION", "ONE-LINE DIAGRAM",
                 "E-20 PP1 PANEL SCHEDULE", "CONTROL PANELS",
                 "POWER AND LIGHTING PLAN", "slbBls", "RcPTEGDUBPAEIGT",
                 "NEW SCREENING AND GRIT REMOVAL"):
        assert keep in out, out
    for secret in ("BRUNSWICK", "BOLIVIA", "HARLOW", "MARKET STREET",
                   "WILMINGTON", "28401", "MERCER", "DUKE"):
        assert secret not in out, out


def test_spec_terms_not_taken_for_people(analyzer):
    text = ("SCADA SYSTEMS\n2.5 SCADA WORKSTATION SCREENS\n"
            "The SCADA system supplier shall provide Analog Input and Analog "
            "Output modules. Selector Switches, Pushbuttons and Pilot Lights "
            "shall be heavy-duty. Each analog input is wired to the RTU; "
            "the selector switches and pilot lights are oil-tight.\n"
            "Contact Sarah Dunmore, project manager, with questions.\n")
    out = redact_text(text, analyzer, entities=["PERSON"], mode="destructive",
                      preserve_engineering=True).text
    for keep in ("SCADA system supplier", "Analog Input", "Selector Switches",
                 "Pilot Lights", "SCADA WORKSTATION SCREENS"):
        assert keep in out, out
    assert "Dunmore" not in out, out


def test_technical_noise_filter_units():
    from sanitizer.sanitize.text_redactor import _Match, _drop_technical_noise
    text = "The SCADA system uses Analog Input cards. Call Sarah Dunmore or KOZYREV."
    def m(ent, frag):
        i = text.index(frag)
        return _Match(ent, i, i + len(frag), 0.85)
    hits = [m("PERSON", "SCADA"), m("PERSON", "Analog Input"),
            m("PERSON", "Sarah Dunmore"), m("ORGANIZATION", "KOZYREV")]
    kept = {text[r.start:r.end]
            for r in _drop_technical_noise(hits, text, {"analog"})}
    assert kept == {"Sarah Dunmore", "KOZYREV"}, kept


def test_email_does_not_make_the_name_ordinary(analyzer):
    """Found in the GUI run: 'john.whitfield@…' made "John Whitfield" look
    like ordinary lowercase vocabulary, so the name stayed readable."""
    text = ("Offer letter for John Whitfield.\n"
            "Email: john.whitfield@example.com  Phone: (910) 555-0188\n"
            "Salary: $130,000 per year. Employer: Harlow Engineering Group, Inc.\n")
    for preserve in (True, False):
        out = redact_text(text, analyzer, mode="destructive",
                          preserve_engineering=preserve).text
        assert "Whitfield" not in out and "John" not in out, out
        assert "Email:" in out, out


def test_web_address_redacted_with_engineering_preserve_on(analyzer):
    """A full URL (scheme + host + path) also fits an engineering-identifier
    shape; it must still be redacted when URL is in the policy."""
    for text in ("Visit https://harlow-eng.example.com/staff",
                 "See http://intranet.acme.com/x/y-12.html for details.",
                 "Portal: https://harlow.example.com/staff\n"):
        r = redact_text(text, analyzer, entities=["URL", "PERSON"],
                        mode="destructive", preserve_engineering=True)
        assert "example.com" not in r.text and "acme.com" not in r.text, r.text
