"""Deterministic phrase-level translator used when the LLM is unavailable.

It translates invoice vocabulary (labels, common service descriptions) and leaves numbers,
codes and names untouched. Confidence reflects how much of the text it could cover, and is
capped well below LLM quality so the recommendation policy routes the invoice to a human.
"""

import re

_WORD = re.compile(r"[^\W\d_]{3,}", re.UNICODE)
MAX_CONFIDENCE = 0.7


class GlossaryTranslator:
    def __init__(self, glossary: dict[str, dict[str, str]]) -> None:
        self._rules: dict[str, list[tuple[re.Pattern[str], str]]] = {}
        for lang, terms in glossary.items():
            ordered = sorted(terms.items(), key=lambda kv: len(kv[0]), reverse=True)
            self._rules[lang] = [
                (re.compile(rf"(?<![^\W\d_]){re.escape(src)}(?![^\W\d_])", re.IGNORECASE), dst)
                for src, dst in ordered
            ]

    def supports(self, lang: str) -> bool:
        return lang in self._rules

    def translate(self, text: str, lang: str) -> tuple[str, float]:
        rules = self._rules.get(lang)
        if not rules or not text:
            return text, 0.3
        translated = text
        for pattern, replacement in rules:
            translated = pattern.sub(lambda m, r=replacement: _match_case(m.group(0), r), translated)
        return translated, self._confidence(text, translated)

    @staticmethod
    def _confidence(original: str, translated: str) -> float:
        words = _WORD.findall(original)
        if not words:
            return MAX_CONFIDENCE
        changed = sum(1 for w in set(words) if w.lower() not in translated.lower())
        coverage = changed / max(len(set(words)), 1)
        return round(min(MAX_CONFIDENCE, 0.45 + 0.4 * coverage), 3)


def _match_case(source: str, replacement: str) -> str:
    if source.isupper():
        return replacement.upper()
    if source[:1].isupper():
        return replacement[:1].upper() + replacement[1:]
    return replacement
