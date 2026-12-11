"""Translation contracts ported from Stage 2's text-in, text-out adapter."""
import json

from pydantic import BaseModel

from .chat import ask
from .client import InvalidResponse
from .extract import extract


class TranslationBatch(BaseModel):
    translations: list[str]


def translate_text(text, to, *, model):
    return ask(f"Translate this to {to}. Reply with only the translation:\n\n{text}",
               model=model, operation="plain-text translation", temperature=0.0)


def translate_batch(texts, to, *, model):
    result = extract(json.dumps(texts, ensure_ascii=False), TranslationBatch, model=model,
                     operation="batch translation",
                     system=f"Translate each input string to {to} in the same order. "
                            "Preserve clinical meaning, numbers, units, medication names, and citation markers. "
                            "Output only the JSON object with a translations array.")
    if len(result.translations) != len(texts) or not all(text.strip() for text in result.translations):
        raise InvalidResponse("Cohere translation returned an incomplete batch")
    return result.translations
