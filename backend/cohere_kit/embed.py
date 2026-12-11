"""Document and query embedding, adapted from Stage 2."""
from .client import InvalidResponse, call, get_client, request_options


def _embed(texts, input_type, model):
    response = call(input_type + " embedding", lambda: get_client().embed(
        model=model, texts=texts, input_type=input_type, embedding_types=["float"], request_options=request_options(),
    ))
    vectors = response.embeddings.float_
    if not vectors or len(vectors) != len(texts):
        raise InvalidResponse("Cohere returned an incomplete embedding batch")
    return vectors


def embed_documents(texts, *, model):
    return _embed(texts, "search_document", model)


def embed_query(text, *, model):
    return _embed([text], "search_query", model)[0]
