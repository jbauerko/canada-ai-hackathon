"""Presentation-only translation and caching."""
from collections import OrderedDict
from threading import Lock

from cohere_kit.translate import translate_batch, translate_text

from . import config
from .optional_context import cached_context

LANGUAGE_NAMES = {"fr": "French", "hi": "Hindi", "pa": "Punjabi"}
_MAX_CACHED_TEXTS = 4096
_CACHE: OrderedDict[tuple[str, str, str], str] = OrderedDict()
_LOCK = Lock()


def model_for(texts: list[str], target_language: str) -> str:
    if target_language == "en":
        return "identity"
    return config.TRANSLATE_MODEL if len(texts) == 1 else config.TRANSLATE_BATCH_MODEL


def translate_texts(texts: list[str], target_language: str) -> list[str]:
    model = model_for(texts, target_language)
    if model == "identity":
        return list(texts)

    results: dict[str, str] = {}
    missing: list[str] = []
    with _LOCK:
        for text in dict.fromkeys(texts):
            key = (text, target_language, model)
            if key in _CACHE:
                _CACHE.move_to_end(key)
                results[text] = _CACHE[key]
            else:
                missing.append(text)

    if missing:
        language = LANGUAGE_NAMES.get(target_language, target_language)
        translated = cached_context(
            "translation", [language, model, len(texts) == 1, missing],
            lambda: [translate_text(missing[0], language, model=model)]
            if len(texts) == 1 else translate_batch(missing, language, model=model),
        )
        with _LOCK:
            for text, result in zip(missing, translated, strict=True):
                key = (text, target_language, model)
                _CACHE[key] = results[text] = result
                _CACHE.move_to_end(key)
            while len(_CACHE) > _MAX_CACHED_TEXTS:
                _CACHE.popitem(last=False)
    return [results[text] for text in texts]
