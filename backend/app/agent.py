"""Cohere agent: per-stage extraction + cited synthesis.

TODO(implementation):
- [ ] Per-stage structured extraction (fast model, JSON-schema output,
      verbatim provenance quotes per field)
- [ ] Hand-rolled tool loop calling the ML tool (no LangGraph)
- [ ] Cited synthesis via Command A+ with documents= (guideline RAG output)
- [ ] Surface thinking blocks for the reasoning-trace UI
"""
