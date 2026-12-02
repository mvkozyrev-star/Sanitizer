"""Tests for detection, redaction (both modes) and the reversible vault.

These run against the regex fallback analyzer (no spaCy needed), which is enough
to validate the redaction machinery end to end.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sanitizer.sanitize import redact_text  # noqa: E402
from sanitizer.sanitize.analyzer import _RegexAnalyzer  # noqa: E402


def build_analyzer():
    """Tests validate the redaction machinery, so they pin the
    deterministic regex engine (independent of which NER is installed)."""
    return _RegexAnalyzer()
from sanitizer.sanitize.vault import Vault  # noqa: E402


SAMPLE = (
    "Contact John at john.doe@example.com or 415-555-2671. "
    "SSN 123-45-6789. AWS key AKIAIOSFODNN7EXAMPLE. "
    "Server 10.0.12.44 hosts the app."
)


def test_regex_analyzer_detects_core_entities():
    an = build_analyzer()
    found = {r.entity_type for r in an.analyze(SAMPLE, None, 0.3)}
    assert "EMAIL_ADDRESS" in found
    assert "US_SSN" in found
    assert "AWS_ACCESS_KEY" in found
    assert "IP_ADDRESS" in found


def test_destructive_mode_removes_values():
    an = build_analyzer()
    res = redact_text(SAMPLE, an, score_threshold=0.3, mode="destructive")
    assert "john.doe@example.com" not in res.text
    assert "123-45-6789" not in res.text
    assert "AKIAIOSFODNN7EXAMPLE" not in res.text
    assert "[REDACTED:EMAIL_ADDRESS]" in res.text
    assert res.entity_counts.get("EMAIL_ADDRESS", 0) >= 1


def test_reversible_mode_tokenizes_and_restores(tmp_path):
    vault = Vault(tmp_path / "vault.db", tmp_path / "vault.key")
    an = build_analyzer()
    res = redact_text(SAMPLE, an, score_threshold=0.3, mode="reversible", vault=vault)

    # originals gone, tokens present
    assert "john.doe@example.com" not in res.text
    assert "[EMAIL_ADDRESS_1]" in res.text

    # un-redaction restores the exact original values
    restored = vault.unredact(res.text)
    assert "john.doe@example.com" in restored
    assert "123-45-6789" in restored
    vault.close()


def test_tokens_are_stable_across_documents(tmp_path):
    vault = Vault(tmp_path / "v.db", tmp_path / "v.key")
    an = build_analyzer()
    a = redact_text("Email a@b.com here.", an, score_threshold=0.3,
                    mode="reversible", vault=vault)
    b = redact_text("Again a@b.com appears.", an, score_threshold=0.3,
                    mode="reversible", vault=vault)
    tok_a = a.text.split("Email ")[1].split(" here")[0]
    assert tok_a in b.text  # same value -> same token
    vault.close()
