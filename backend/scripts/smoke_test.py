"""Handbook §5.2 smoke test + stream check. Run from backend/ with CO_API_KEY
set:  .venv/Scripts/python.exe scripts/smoke_test.py
Exits non-zero on failure."""
import base64
import io
import math
import os
import struct
import sys
import wave

import cohere


def main() -> int:
    co = cohere.ClientV2()  # reads CO_API_KEY
    model = os.environ.get("COHERE_CHAT_MODEL", "command-a-plus-05-2026")

    res = co.chat(
        model=model,
        messages=[{"role": "user", "content": "Reply with OK if you can read this."}],
    )
    text = "\n".join(c.text for c in res.message.content if c.type == "text")
    print(f"[chat:{model}] -> {text!r}")
    if not text:
        print("FAIL: empty chat response")
        return 1

    fast = os.environ.get("COHERE_FAST_CHAT_MODEL", "north-internal-experimental")
    res2 = co.chat(
        model=fast,
        messages=[{"role": "user", "content": "Reply with OK if you can read this."}],
    )
    texts = [c.text for c in res2.message.content if c.type == "text"]
    thoughts = [c.thinking for c in res2.message.content if c.type == "thinking"]
    print(f"[chat:{fast}] -> text={texts!r} thinking_blocks={len(thoughts)}")
    if not texts:
        print("FAIL: empty fast-chat response")
        return 1

    emb = co.embed(
        model=os.environ.get("COHERE_EMBED_MODEL", "embed-v5.0-pro"),
        texts=["acute myocardial infarction troponin"],
        input_type="search_query",
        embedding_types=["float"],
    )
    dims = len(emb.embeddings.float_[0])
    print(f"[embed] dims={dims}")

    rr = co.rerank(
        model=os.environ.get("COHERE_RERANK_MODEL", "rerank-v5.0-pro"),
        query="troponin in MI diagnosis",
        documents=[
            "High-sensitivity troponin is the preferred biomarker for MI diagnosis.",
            "Hypertension management targets BP below 140/90 mmHg.",
        ],
        top_n=1,
    )
    top = rr.results[0]
    print(f"[rerank] top index={top.index} score={top.relevance_score:.3f}")
    if top.index != 0:
        print("WARN: rerank picked the off-topic document")

    wav_buf = io.BytesIO()
    with wave.open(wav_buf, "wb") as wav:  # 1s of 16 kHz mono sine: zero PHI
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(16000)
        wav.writeframes(
            b"".join(
                struct.pack(
                    "<h", int(8192 * math.sin(2 * math.pi * 440 * i / 16000))
                )
                for i in range(16000)
            )
        )
    tr_model = os.environ.get("COHERE_TRANSCRIBE_MODEL", "cohere-transcribe-03-2026")
    tr = co.audio.transcriptions.create(
        model=tr_model,
        language="en",
        file=("smoke.wav", wav_buf.getvalue()),
        temperature=0.0,
    )
    print(f"[transcribe:{tr_model}] -> text={tr.text!r}")
    if not isinstance(tr.text, str):
        print("FAIL: transcript is not a string")
        return 1

    # Known-valid 1x1 PNG (base64 of a verified 69-byte image). It carries no
    # text, so this check only proves the image content-block call path: any
    # non-empty response passes.
    png_b64 = (
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAADElEQVR4nGP4//8/"
        "AAX+Av4N70a4AAAAAElFTkSuQmCC"
    )
    if base64.b64decode(png_b64)[:8] != b"\x89PNG\r\n\x1a\n":
        print("FAIL: embedded PNG constant is corrupt")
        return 1
    vis_model = os.environ.get("COHERE_VISION_MODEL", "command-a-plus-05-2026")
    res_v = co.chat(
        model=vis_model,
        messages=[
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": "Reply with OK if you can read this."},
                    {
                        "type": "image_url",
                        "image_url": {
                            "url": f"data:image/png;base64,{png_b64}",
                            "detail": "high",
                        },
                    },
                ],
            }
        ],
        temperature=0.0,
    )
    vis_text = "".join(c.text for c in res_v.message.content if c.type == "text")
    print(f"[vision:{vis_model}] -> {vis_text!r}")
    if not vis_text:
        print("FAIL: empty vision response")
        return 1

    translate_model = os.environ.get("COHERE_TRANSLATE_MODEL", "north-small-translate-1.0")
    res3 = co.chat(
        model=translate_model,
        messages=[
            {
                "role": "user",
                "content": "Translate each text to French and reply with only the "
                'translation: ["Patient is a 67-year-old male with hypertension."]',
            }
        ],
        temperature=0.0,
    )
    translated = "\n".join(c.text for c in res3.message.content if c.type == "text")
    print(f"[translate:{translate_model}] -> {translated!r}")
    if not translated.strip():
        print("FAIL: empty translate response")
        return 1

    print("SMOKE OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
