"""Lang-Bridge Tool: translates invoice text (and line-item descriptions) into English.

LLM translation (open-source Qwen2.5 on Ollama by default) with a Redis cache; the offline glossary translator is
the fallback. Confidence blends the model's self-assessment with an independent check that
the output really is English.
"""

import json
import logging
from typing import Any

from invoice_auditor.container import get_container
from invoice_auditor.domain.enums import TranslationMethod
from invoice_auditor.domain.models import TranslationResult
from invoice_auditor.infrastructure.cache import cache_key
from invoice_auditor.infrastructure.llm_gateway import parse_json_object
from invoice_auditor.translation.language_detection import detect_language, english_probability

logger = logging.getLogger(__name__)
LANGUAGE_NAMES = {"es": "Spanish", "de": "German", "fr": "French", "it": "Italian", "pt": "Portuguese",
                  "nl": "Dutch", "sv": "Swedish", "pl": "Polish", "en": "English"}


def translate(text: str, segments: list[str] | None = None, source_language: str | None = None) -> dict[str, Any]:
    c = get_container()
    segments = segments or []
    language = source_language or detect_language(text)[0]

    if language == "en":
        return TranslationResult(source_language="en", translated_text=text, translated_segments=segments,
                                 confidence=1.0, method=TranslationMethod.NOT_REQUIRED).model_dump(mode="json")

    key = cache_key("translation", language, text, segments)
    if cached := c.cache.get_json(key):
        return {**cached, "cached": True}

    result = _translate_with_llm(text, segments, language) if c.gateway.available else None
    if result is None:
        result = _translate_with_glossary(text, segments, language)
    else:
        c.cache.set_json(key, result.model_dump(mode="json"), c.settings.translation_cache_ttl_seconds)
    return result.model_dump(mode="json")


def _translate_with_llm(text: str, segments: list[str], language: str) -> TranslationResult | None:
    c = get_container()
    try:
        response = c.gateway.complete(
            "translation",
            {"source_language": LANGUAGE_NAMES.get(language, language), "document": text,
             "segments_json": json.dumps(segments, ensure_ascii=False)},
        )
        data = parse_json_object(response.text)
        translated = str(data["translated_document"])
        translated_segments = [str(s) for s in data.get("translated_segments", [])]
        if len(translated_segments) != len(segments):
            translated_segments = segments
        self_reported = min(max(float(data.get("confidence", 0.8)), 0.0), 1.0)
    except Exception as exc:
        logger.warning("LLM translation failed (%s); using glossary fallback", exc)
        return None
    confidence = round(0.5 * self_reported + 0.5 * english_probability(translated), 3)
    return TranslationResult(source_language=language, translated_text=translated,
                             translated_segments=translated_segments, confidence=confidence,
                             method=TranslationMethod.LLM)


def _translate_with_glossary(text: str, segments: list[str], language: str) -> TranslationResult:
    glossary = get_container().glossary
    translated, confidence = glossary.translate(text, language)
    translated_segments = [glossary.translate(s, language)[0] for s in segments]
    if not glossary.supports(language):
        confidence = 0.3
    return TranslationResult(source_language=language, translated_text=translated,
                             translated_segments=translated_segments, confidence=confidence,
                             method=TranslationMethod.GLOSSARY_FALLBACK)
