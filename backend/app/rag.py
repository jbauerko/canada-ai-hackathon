"""Guideline RAG: Chroma (persistent) + Cohere Embed v5 + Rerank v5.

TODO(implementation):
- [ ] Idempotent indexing of the track's guideline corpus (embed once,
      search_document; skip when collection is populated)
- [ ] retrieve(query) -> wide Chroma recall -> Rerank to cited top-n
- [ ] Optional bounded Exa web search fallback (trusted Canadian domains)
"""
