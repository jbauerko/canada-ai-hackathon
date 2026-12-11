"""Passage reranking, adapted from Stage 2.

`spans=True` also asks Rerank v5 for each document's most relevant spans (character offsets into the document,
so a span is a verbatim excerpt by construction). A model or account that rejects the option gets a plain
rerank instead, and the fallback is remembered for the process.
"""
import logging

from cohere import RerankRelevantSpans
from cohere.errors import BadRequestError, UnprocessableEntityError

from .client import call, get_client, request_options

logger = logging.getLogger(__name__)
_spans_unsupported: set[str] = set()


def rank(query, documents, *, model, top_n, spans=False, max_spans=2):
    if spans and model not in _spans_unsupported:
        option = RerankRelevantSpans(mode="enabled", max_spans=max_spans)
        try:
            return call("passage reranking", lambda: get_client().rerank(
                model=model, query=query, documents=documents, top_n=top_n, relevant_spans=option,
                request_options=request_options(),
            )).results
        except (BadRequestError, UnprocessableEntityError) as exc:
            logger.warning("Rerank %s rejected relevant_spans (HTTP %s); continuing without spans",
                           model, getattr(exc, "status_code", None))
            _spans_unsupported.add(model)
    response = call("passage reranking", lambda: get_client().rerank(
        model=model, query=query, documents=documents, top_n=top_n, request_options=request_options(),
    ))
    return response.results


def span_texts(result, document: str) -> list[dict]:
    """The result's relevant spans as verbatim excerpts of `document`, most relevant first."""
    out = []
    for span in getattr(result, "relevant_spans", None) or []:
        start, end = max(0, span.start), min(len(document), span.end)
        text = document[start:end].strip()
        if text:
            out.append({"text": text, "start": start, "end": end, "score": span.score})
    return out
