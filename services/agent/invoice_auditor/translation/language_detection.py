"""Source-language detection (no LLM needed).

langdetect keeps its language profiles in a lazily initialised global that is not
thread-safe; invoices are processed concurrently, so the factory is initialised once under
a lock and every detection is serialised (each takes about a millisecond). Candidates are
restricted to the languages this system supports through langdetect's prior map, which
stops short invoice texts being mistaken for a related language (e.g. Spanish as Polish).
"""

import re
import threading

from langdetect import DetectorFactory, LangDetectException, detector_factory

DetectorFactory.seed = 0  # deterministic results
SUPPORTED_LANGUAGES = ("en", "es", "de", "fr", "it", "pt", "nl")

_NOISE = re.compile(r"[\d.,:;/#%€$£₹()\-_|*]+")
_CODES = re.compile(r"\b[A-Z]{2,}-?\d+\w*\b")
_lock = threading.Lock()

with _lock:
    detector_factory.init_factory()


def _clean(text: str) -> str:
    sample = _CODES.sub(" ", _NOISE.sub(" ", text or ""))
    return re.sub(r"\s+", " ", sample).strip()[:5000]


def _probabilities(text: str) -> list[tuple[str, float]]:
    with _lock:
        detector = detector_factory._factory.create()
        detector.set_prior_map({lang: 1.0 for lang in SUPPORTED_LANGUAGES})
        detector.append(text)
        return [(c.lang, float(c.prob)) for c in detector.get_probabilities()]


def detect_language(text: str) -> tuple[str, float]:
    """Return (ISO-639-1 code, probability). Numbers and codes are stripped first because
    they carry no language signal and dominate invoice text."""
    sample = _clean(text)
    if len(sample) < 20:
        return "en", 0.5
    try:
        candidates = _probabilities(sample)
    except LangDetectException:
        return "en", 0.5
    return candidates[0] if candidates else ("en", 0.5)


def english_probability(text: str) -> float:
    """How English a text looks; used to sanity-check translation output."""
    sample = _clean(text)
    if len(sample) < 20:
        return 0.5
    try:
        return next((p for lang, p in _probabilities(sample) if lang == "en"), 0.0)
    except LangDetectException:
        return 0.5
