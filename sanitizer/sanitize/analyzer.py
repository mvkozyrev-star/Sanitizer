"""PII detection.

Primary engine: Microsoft Presidio (NLP + pattern recognizers).
Fallback engine: a pure-regex analyzer using entities.FALLBACK_PATTERNS +
                 entities.CUSTOM_PATTERNS, so the app still redacts the
                 obvious things even in a stripped-down environment.

Both engines return a list of objects exposing:  entity_type, start, end, score
(the same shape as presidio's RecognizerResult), so downstream code is engine
agnostic.
"""
from __future__ import annotations

from dataclasses import dataclass

from .entities import CUSTOM_PATTERNS, FALLBACK_PATTERNS, compiled


class AnalyzerUnavailable(RuntimeError):
    pass


@dataclass
class Result:
    entity_type: str
    start: int
    end: int
    score: float


# ----------------------------------------------------------------------
#  Presidio-backed analyzer
# ----------------------------------------------------------------------
# spaCy pipeline components that are NOT needed for named-entity recognition.
# Disabling them (especially the parser) is the single biggest speedup for
# large documents, with no loss of PII-detection accuracy for our entities.
_UNNEEDED_PIPES = ("parser", "tagger", "attribute_ruler",
                   "lemmatizer", "senter", "morphologizer")


def build_analyzer(language: str = "en", model: str | None = None):
    """Return a Presidio AnalyzerEngine with custom recognizers, or a regex
    fallback analyzer if Presidio/spaCy are not installed.

    Args:
        language: language code (default "en").
        model: explicit spaCy model name (e.g. "en_core_web_sm" for speed).
               If None, the best installed spaCy model is auto-selected.
    """
    try:
        from presidio_analyzer import AnalyzerEngine, Pattern, PatternRecognizer
        from presidio_analyzer.nlp_engine import NlpEngineProvider
    except Exception:  # noqa: BLE001
        return _RegexAnalyzer(language)

    model_name = _pick_spacy_model(model)
    if model_name is None:
        return _RegexAnalyzer(language)
    _tldextract_offline()

    provider = NlpEngineProvider(nlp_configuration={
        "nlp_engine_name": "spacy",
        "models": [{"lang_code": language, "model_name": model_name}],
    })
    try:
        nlp_engine = provider.create_engine()
        analyzer = AnalyzerEngine(nlp_engine=nlp_engine,
                                  supported_languages=[language])
    except Exception:  # noqa: BLE001
        return _RegexAnalyzer(language)

    # Failsafe: raise spaCy's hard character cap so a large segment never
    # triggers E088. Actual memory is kept low by segmenting the input before
    # it ever reaches here (see text_redactor._segment); this just removes the
    # brittle hard error as a backstop.
    try:
        nlp_map = getattr(nlp_engine, "nlp", None)
        if isinstance(nlp_map, dict):
            for lang_nlp in nlp_map.values():
                if hasattr(lang_nlp, "max_length"):
                    lang_nlp.max_length = 5_000_000
                # Turn off pipeline stages we don't use — big speedup on
                # large docs, no accuracy loss for NER-based detection.
                for pipe in _UNNEEDED_PIPES:
                    if pipe in getattr(lang_nlp, "pipe_names", []):
                        try:
                            lang_nlp.disable_pipe(pipe)
                        except Exception:  # noqa: BLE001
                            pass
    except Exception:  # noqa: BLE001
        pass

    # Register custom pattern recognizers (secrets/credentials).
    for cp in CUSTOM_PATTERNS:
        recognizer = PatternRecognizer(
            supported_entity=cp.entity,
            patterns=[Pattern(name=f"{cp.entity}_pattern", regex=cp.regex, score=cp.score)],
        )
        analyzer.registry.add_recognizer(recognizer)

    return _PresidioAnalyzer(analyzer, language, model_name)


def _tldextract_offline() -> None:
    """Presidio's email/URL recognizers use tldextract, which by default
    downloads the public-suffix list from the internet on first use. This app
    promises to run fully locally (and must work offline), so pin tldextract
    to the snapshot bundled with the package."""
    try:
        import tldextract
        import tldextract.tldextract as _tx
        _tx.TLD_EXTRACTOR = tldextract.TLDExtract(suffix_list_urls=())
    except Exception:  # noqa: BLE001
        pass


def _pick_spacy_model(preferred: str | None = None) -> str | None:
    try:
        import spacy  # noqa: F401
    except Exception:  # noqa: BLE001
        return None
    candidates = []
    if preferred:
        candidates.append(preferred)
    candidates += ["en_core_web_lg", "en_core_web_md", "en_core_web_sm"]
    for name in candidates:
        try:
            import spacy
            spacy.util.get_package_path(name)
            return name
        except Exception:  # noqa: BLE001
            continue
    return None


class _PresidioAnalyzer:
    engine_name = "presidio"

    def __init__(self, analyzer, language: str, model_name: str = ""):
        self._analyzer = analyzer
        self.language = language
        self.model_name = model_name
        if model_name:
            self.engine_name = f"presidio ({model_name})"

    def analyze(self, text: str, entities: list[str] | None,
                score_threshold: float) -> list[Result]:
        raw = self._analyzer.analyze(
            text=text,
            entities=entities or None,
            language=self.language,
            score_threshold=score_threshold,
        )
        return [Result(r.entity_type, r.start, r.end, float(r.score)) for r in raw]


# ----------------------------------------------------------------------
#  Regex fallback analyzer
# ----------------------------------------------------------------------
class _RegexAnalyzer:
    engine_name = "regex-fallback"

    def __init__(self, language: str = "en"):
        self.language = language
        self._patterns = compiled(FALLBACK_PATTERNS + CUSTOM_PATTERNS)

    def analyze(self, text: str, entities: list[str] | None,
                score_threshold: float) -> list[Result]:
        wanted = set(entities) if entities else None
        out: list[Result] = []
        for cp, rx in self._patterns:
            if wanted is not None and cp.entity not in wanted:
                continue
            if cp.score < score_threshold:
                continue
            for m in rx.finditer(text):
                out.append(Result(cp.entity, m.start(), m.end(), cp.score))
        return out


# ----------------------------------------------------------------------
#  Cached per-model engines (lg and sm coexist; each built once per process)
# ----------------------------------------------------------------------
_ANALYZER_CACHE: dict = {}


def get_analyzer(language: str = "en", model: str | None = None):
    """Return a cached analyzer for (language, model).

    model: explicit spaCy model name, or None/"auto" for best installed.
    Heavy models are built lazily on first use and reused afterwards.
    """
    if model in ("auto", ""):
        model = None
    key = (language, model or "auto")
    if key not in _ANALYZER_CACHE:
        _ANALYZER_CACHE[key] = build_analyzer(language, model)
    return _ANALYZER_CACHE[key]


def installed_models() -> list[str]:
    """spaCy models actually present in this environment."""
    out = []
    try:
        import spacy
        for name in ("en_core_web_lg", "en_core_web_md", "en_core_web_sm"):
            try:
                spacy.util.get_package_path(name)
                out.append(name)
            except Exception:  # noqa: BLE001
                continue
    except Exception:  # noqa: BLE001
        pass
    return out


# ----------------------------------------------------------------------
#  Convenience one-shot (used by tests / callers that don't cache an engine)
# ----------------------------------------------------------------------
_ENGINE = None


def analyze_text(text: str, entities: list[str] | None = None,
                 score_threshold: float = 0.35, language: str = "en") -> list[Result]:
    global _ENGINE
    if _ENGINE is None:
        _ENGINE = build_analyzer(language)
    return _ENGINE.analyze(text, entities, score_threshold)
