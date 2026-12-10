"""Guideline RAG: Chroma (persistent) + Cohere Embed v5 + Rerank v5.

Build time (ensure_index): chunk the corpus in data/guidelines/ -> one batched
embed call (input_type="search_document") -> persist vectors to ./.chroma_db.
Idempotent: skips if the collection is already populated (org-shared embed quota).

Query time (retrieve): embed the query (input_type="search_query") -> wide
Chroma recall -> Rerank v5 narrows to the cited top-n.

PDF note: parse-v5.0 (co.parse) in the current SDK only accepts a publicly
hosted document URL (ParseDocument.image_url), so local guideline PDFs are
extracted with pypdf here. Swap to Parse v5 if documents become URL-hosted.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from .config import CO_API_KEY, EMBED_MODEL, RERANK_MODEL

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


def _co():
    import cohere
    return cohere.ClientV2(api_key=CO_API_KEY or None)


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


def build_chunks() -> list[dict]:
    chunks = []
    for path in sorted(CORPUS_DIR.iterdir()):
        if path.suffix == ".md" and path.name != "README.md":
            chunks.extend(chunk_markdown(path))
        elif path.suffix == ".pdf":
            chunks.extend(chunk_pdf(path))
    for i, c in enumerate(chunks):
        c["id"] = f"{c['source']}::{i}"
    return chunks


# ---------- index ----------

def ensure_index(force: bool = False) -> int:
    """Idempotent: embed + index the corpus only if the collection is empty.
    Pass force=True to drop and rebuild after adding corpus documents."""
    client = _chroma()
    if force:
        try:
            client.delete_collection(COLLECTION)
        except Exception:
            pass
    coll = client.get_or_create_collection(COLLECTION)
    if coll.count() > 0:
        return coll.count()

    chunks = build_chunks()
    if not chunks:
        return 0

    texts = [c["text"] for c in chunks]
    embs: list[list[float]] = []
    for i in range(0, len(texts), EMBED_BATCH_SIZE):
        embs.extend(_co().embed(
            model=EMBED_MODEL,
            texts=texts[i:i + EMBED_BATCH_SIZE],
            input_type="search_document",
            embedding_types=["float"],
        ).embeddings.float_)

    coll.add(
        ids=[c["id"] for c in chunks],
        embeddings=embs,
        documents=[c["text"] for c in chunks],
        metadatas=[{"source": c["source"], "url": c["url"],
                    "section": c["section"]} for c in chunks],
    )
    # Sidecar for inspection / rebuild without re-calling the API.
    with open(CHUNKS_FILE, "w", encoding="utf-8") as f:
        for c in chunks:
            f.write(json.dumps(c, ensure_ascii=False) + "\n")
    return coll.count()


# ---------- retrieval ----------

def retrieve(query: str, candidates: int = 8, top_n: int = 3) -> list[dict]:
    """Embed query -> wide Chroma recall -> Rerank to cited top-n."""
    ensure_index()
    coll = _chroma().get_collection(COLLECTION)

    q_emb = _co().embed(
        model=EMBED_MODEL, texts=[query],
        input_type="search_query", embedding_types=["float"],
    ).embeddings.float_[0]
    hits = coll.query(query_embeddings=[q_emb], n_results=candidates)
    docs = hits["documents"][0]
    metas = hits["metadatas"][0]
    if not docs:
        return []

    ranked = _co().rerank(
        model=RERANK_MODEL, query=query, documents=docs, top_n=top_n)
    return [
        {"text": docs[r.index], "source": metas[r.index]["source"],
         "section": metas[r.index]["section"], "url": metas[r.index]["url"],
         "relevance": r.relevance_score}
        for r in ranked.results
    ]
