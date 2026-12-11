"""Guideline RAG: Chroma (persistent) + Cohere Embed v5 + Rerank v5.

Build time (ensure_index): chunk the corpus in data/guidelines/ -> one batched
embed call (input_type="search_document") -> persist vectors to ./.chroma_db.
Idempotent: skips when the collection's fingerprint (embed model + chunks) matches; rebuilds when stale.

Query time (retrieve): embed the query (input_type="search_query") -> wide
Chroma recall (30) -> Rerank v5 narrows to the cited top-n, optionally with its
relevant spans (verbatim excerpts used as citation quotes).

Local guideline PDFs are extracted with pypdf.
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
from pathlib import Path
from typing import Literal

from cohere_kit.embed import embed_documents, embed_query
from cohere_kit.rerank import rank, span_texts

from .config import EMBED_MODEL, RERANK_MODEL

logger = logging.getLogger(__name__)
BACKEND_DIR = Path(__file__).resolve().parent.parent
CHROMA_DIR = BACKEND_DIR / ".chroma_db"
CORPUS_DIR = BACKEND_DIR / "data" / "guidelines"
CHUNKS_FILE = BACKEND_DIR / "data" / "chunks.jsonl"
COLLECTION = "guidelines"

EMBED_BATCH_SIZE = 90  # Cohere embed accepts ~96 texts per request

# Repeated per-page footer in the CCS pathway PDFs — cut the span, not the
# block: pypdf merges whole pages into single blocks, so dropping blocks
# containing the footer would discard real page content with it.
_PDF_NOISE_START = "* Discharging physician, or cardiologist/internist"
_PDF_NOISE_END = "determine the approach."

MAX_CHUNK_CHARS = 1400
Purpose = Literal["risk_factor_evidence", "acute_assessment", "treatment_followup"]


def _sources() -> dict[str, dict]:
    return json.loads((CORPUS_DIR / "sources.json").read_text(encoding="utf-8"))


def _chroma():
    import chromadb
    from chromadb.config import Settings
    return chromadb.PersistentClient(
        path=str(CHROMA_DIR), settings=Settings(anonymized_telemetry=False))


# ---------- chunking ----------

def _strip_boilerplate(text: str) -> str:
    """Cut the known repeated footer span out of PDF page text."""
    start = text.find(_PDF_NOISE_START)
    if start == -1:
        return text
    end = text.find(_PDF_NOISE_END, start)
    if end == -1:
        return text
    return text[:start] + text[end + len(_PDF_NOISE_END):]


def _clean_blocks(text: str) -> list[str]:
    """Paragraph blocks, stripped of boilerplate."""
    text = _strip_boilerplate(text)
    return [b.strip() for b in re.split(r"\n\s*\n", text) if b.strip()]


def _pack(blocks: list[str], max_chars: int = MAX_CHUNK_CHARS) -> list[str]:
    """Greedily pack paragraph blocks into chunks under max_chars."""
    chunks, cur = [], ""
    for b in blocks:
        if len(cur) + len(b) + 2 <= max_chars or not cur:
            cur = f"{cur}\n\n{b}".strip()
        else:
            chunks.append(cur)
            cur = b
    if cur:
        chunks.append(cur)
    return chunks


def chunk_markdown(path: Path) -> list[dict]:
    """Chunk a corpus .md by '## ' headings."""
    text = path.read_text(encoding="utf-8")
    url = next((l.split("Source: ", 1)[1].strip()
                for l in text.splitlines() if l.startswith("Source: ")), "")
    sections = re.split(r"\n(?=## )", text)
    out = []
    for sec in sections:
        if len(sec) > MAX_CHUNK_CHARS:
            pieces = _pack(_clean_blocks(sec))
        else:
            pieces = [sec.strip()]
        heading = (re.match(r"## (.+)", sec) or re.match(r"# (.+)", sec))
        heading = heading.group(1).strip() if heading else "header"
        for piece in pieces:
            out.append({"text": piece, "source": path.name,
                        "url": url, "section": heading})
    return out


def chunk_pdf(path: Path) -> list[dict]:
    """Chunk a corpus PDF by page, then packed paragraphs."""
    from pypdf import PdfReader
    out = []
    reader = PdfReader(str(path))
    for i, page in enumerate(reader.pages):
        text = page.extract_text() or ""
        for piece in _pack(_clean_blocks(text)):
            out.append({"text": piece, "source": path.name,
                        "url": "", "section": f"page {i + 1}"})
    return out


def _metadata(passage: dict, sources: dict[str, dict]) -> dict:
    source = sources.get(passage["source"], {})
    metadata = {**source, "source": passage["source"], "section": passage["section"],
                "url": source.get("url", passage["url"])}
    if match := re.fullmatch(r"page (\d+)", passage["section"]):
        metadata["page"] = int(match[1])
    return metadata


def build_chunks() -> list[dict]:
    chunks = []
    for path in sorted(CORPUS_DIR.iterdir()):
        if path.suffix == ".md" and path.name != "README.md":
            chunks.extend(chunk_markdown(path))
        elif path.suffix == ".pdf":
            chunks.extend(chunk_pdf(path))
    sources = _sources()
    for i, c in enumerate(chunks):
        c["id"] = f"{c['source']}::{i}"
        c.update(_metadata(c, sources))
    return chunks


# ---------- index ----------

_fingerprint_cache: dict[str, tuple[str, list[dict]]] = {}


def _corpus(fresh: bool = False) -> tuple[str, list[dict]]:
    """The corpus chunks and their fingerprint (embed model + every chunk id and text), computed once per
    process: PDF extraction is slow, and the corpus only changes between deployments."""
    if fresh or EMBED_MODEL not in _fingerprint_cache:
        chunks = build_chunks()
        digest = hashlib.sha256(EMBED_MODEL.encode())
        for c in chunks:
            digest.update(b"\0" + c["id"].encode() + b"\0" + c["text"].encode())
        _fingerprint_cache[EMBED_MODEL] = (digest.hexdigest()[:16], chunks)
    return _fingerprint_cache[EMBED_MODEL]


def ensure_index(force: bool = False) -> int:
    """Embed + index the corpus when the collection is missing or stale.

    The collection records the fingerprint it was built from (embed model + chunks). A changed corpus or embed
    model rebuilds it: vectors from another model live in a different space (or dimension), so querying them
    with the new model's query vector would return noise or fail. New vectors are computed before the old
    collection is dropped, so a failed rebuild leaves the previous index serving. A collection from before
    fingerprints existed is adopted when it holds exactly the current chunk count. Pass force=True to rebuild."""
    client = _chroma()
    fingerprint, chunks = _corpus(fresh=force)
    if not chunks:
        return 0
    try:
        coll = client.get_collection(COLLECTION)
    except Exception:
        coll = None
    if coll is not None and not force:
        stored = (coll.metadata or {}).get("fingerprint")
        if stored == fingerprint:
            return coll.count()
        if stored is None and coll.count() == len(chunks):
            coll.modify(metadata={**(coll.metadata or {}), "fingerprint": fingerprint, "embed_model": EMBED_MODEL})
            return coll.count()
        logger.info("Guideline index is stale (fingerprint %s, corpus %s); rebuilding", stored, fingerprint)

    texts = [c["text"] for c in chunks]
    embs: list[list[float]] = []
    for i in range(0, len(texts), EMBED_BATCH_SIZE):
        embs.extend(embed_documents(texts[i:i + EMBED_BATCH_SIZE], model=EMBED_MODEL))

    if coll is not None:
        client.delete_collection(COLLECTION)
    coll = client.create_collection(COLLECTION, metadata={"fingerprint": fingerprint, "embed_model": EMBED_MODEL})
    coll.add(
        ids=[c["id"] for c in chunks],
        embeddings=embs,
        documents=texts,
        metadatas=[{key: value for key, value in c.items() if key not in {"text", "id"}} for c in chunks],
    )
    # Sidecar for inspection / rebuild without re-calling the API.
    with open(CHUNKS_FILE, "w", encoding="utf-8") as f:
        for c in chunks:
            f.write(json.dumps(c, ensure_ascii=False) + "\n")
    return coll.count()


# ---------- retrieval ----------

# Recall wide, then let Rerank choose: the embedding pass only has to get the right passage into the candidate
# set, and one rerank call costs the same for 8 or 30 short passages.
DEFAULT_CANDIDATES = 30


def retrieve(query: str, candidates: int = DEFAULT_CANDIDATES, top_n: int = 3, *,
             purpose: Purpose | None = None, spans: bool = False) -> list[dict]:
    """Embed query -> wide Chroma recall -> Rerank to cited top-n.

    With spans=True each passage also carries `spans`: Rerank v5's most query-relevant excerpts of it, verbatim
    by construction (empty when the model returned none or the account does not support them)."""
    ensure_index()
    coll = _chroma().get_collection(COLLECTION)
    sources = _sources()
    source_filter = None
    if purpose is not None:
        # Filtering by filename also works with the existing index.
        allowed = [name for name, source in sources.items() if source["purpose"] == purpose]
        if not allowed:
            return []
        source_filter = {"source": {"$in": allowed}}

    q_emb = embed_query(query, model=EMBED_MODEL)
    hits = coll.query(query_embeddings=[q_emb], n_results=min(candidates, coll.count()), where=source_filter)
    docs = hits["documents"][0]
    metas = hits["metadatas"][0]
    if not docs:
        return []

    ranked = rank(query, docs, model=RERANK_MODEL, top_n=min(top_n, len(docs)), spans=spans)
    out = []
    for r in ranked:
        passage = {"text": docs[r.index], **_metadata(metas[r.index], sources), "relevance": r.relevance_score}
        if spans:
            passage["spans"] = span_texts(r, docs[r.index])
        out.append(passage)
    return out
