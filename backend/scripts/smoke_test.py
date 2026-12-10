"""Handbook §5.2 smoke test + stream check. Run from backend/ with CO_API_KEY
set:  .venv/Scripts/python.exe scripts/smoke_test.py
Exits non-zero on failure."""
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
