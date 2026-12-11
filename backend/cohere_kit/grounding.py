"""Provenance checks shared by every Cohere call that quotes its input.

A generated quote is evidence only when it can be found in the source text it claims to come from.
`find_span` returns the exact source span (so what is stored or shown is always the source's own characters),
tolerating only differences that do not change the words: runs of whitespace, typographic quotes and dashes,
and letter case as a last resort. Anything else (a paraphrase, an elision, a merged pair of sentences) is
rejected.
"""
from __future__ import annotations

import re

_EQUIVALENT = str.maketrans({
    "‘": "'", "’": "'", "‛": "'", "′": "'",
    "“": '"', "”": '"', "‟": '"', "″": '"',
    "‐": "-", "‑": "-", "‒": "-", "–": "-", "—": "-", "−": "-",
    " ": " ", " ": " ",
})
_TRIM = " \t\r\n\"'`.,;:"


def _pattern(quote: str) -> str:
    words = quote.translate(_EQUIVALENT).split()
    return r"\s+".join(re.escape(word) for word in words)


def find_span(quote: str | None, source: str) -> str | None:
    """The span of `source` that `quote` reproduces, or None when the quote is not in the source.

    Matching order: exact; whitespace- and punctuation-variant-insensitive; then the same ignoring case.
    Surrounding quotation marks and trailing punctuation the model added are ignored."""
    if quote is None:
        return None
    quote = quote.strip().strip(_TRIM).strip()
    if not quote or not source:
        return None
    if quote in source:
        return quote
    normalized = source.translate(_EQUIVALENT)  # same length as source: every mapping is one char to one char
    pattern = _pattern(quote)
    for flags in (0, re.IGNORECASE):
        match = re.search(pattern, normalized, flags)
        if match:
            return source[match.start():match.end()]
    return None
