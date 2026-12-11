"""Run the Cohere integrations with synthetic inputs only."""
from __future__ import annotations

import io
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import agent, config, factor_overview, guidance, intake_parse, transcribe, translate, triage, vision
from app.schemas import PatientCase, PatientProfile
from cohere_kit.chat import ask
from cohere_kit.embed import embed_documents, embed_query
from cohere_kit.rerank import rank

NOTE = "Patient: Synthetic Example\nAge: 65\nComplaint: Chest discomfort\nPulse: 84 bpm"
PASSAGE = "This synthetic passage mentions initial electrocardiography and serial blood tests."


def main() -> int:
    image = Image.new("RGB", (800, 450), "white")
    ImageDraw.Draw(image).multiline_text((24, 24), NOTE, fill="black", font=ImageFont.load_default(size=34), spacing=20)
    with io.BytesIO() as buffer:
        image.save(buffer, format="PNG")
        png = buffer.getvalue()

    def retrieval():
        docs = [PASSAGE, "The library opens at noon."]
        vectors = embed_documents(docs, model=config.EMBED_MODEL)
        query = embed_query("Initial ECG", model=config.EMBED_MODEL)
        ranked = rank("What initial cardiac test is mentioned?", docs, model=config.RERANK_MODEL, top_n=1)
        return len(vectors) == 2 and len(query) == len(vectors[0]) and ranked[0].index == 0

    def grounded():
        case = PatientCase(case_id="synthetic", profile=PatientProfile(age=65), risk_factors=[], entries=[])
        passage = {"text": PASSAGE, "source": "Synthetic passage", "section": "Test", "url": ""}
        with patch.object(guidance.rag, "retrieve", return_value=[passage]):
            result = guidance.give(case)
        return bool(result.citations) and all(c.quote in PASSAGE for c in result.citations)

    def speech():
        with tempfile.TemporaryDirectory() as path:
            aiff, wav = Path(path) / "note.aiff", Path(path) / "note.wav"
            subprocess.run(["say", "-o", str(aiff), "This is a synthetic dictation test."], check=True, timeout=15)
            subprocess.run(["afconvert", "-f", "WAVE", "-d", "LEI16@16000", str(aiff), str(wav)], check=True, timeout=15)
            return bool(transcribe.transcribe(wav.read_bytes(), wav.name, "en").strip())

    checks = [
        ("Command chat", lambda: bool(ask("Reply with OK.", model=config.CHAT_MODEL))),
        ("risk-factor extraction", lambda: agent.extract(NOTE).age == 65),
        ("intake fields", lambda: intake_parse.parse_note(NOTE).age == 65),
        ("follow-up fields", lambda: bool(intake_parse.parse_entry_note(NOTE).vitals.heart_rate)),
        ("triage fields", lambda: intake_parse.parse_triage_note(NOTE).heart_rate == 84),
        ("single translation", lambda: "84" in translate.translate_texts(["Pulse: 84 bpm."], "fr")[0]),
        ("batch translation", lambda: "84" in translate.translate_texts(["Pulse: 84 bpm.", "No medications listed."], "fr")[0]),
        ("document and query embedding, rerank", retrieval),
        ("guidance and source quotes", grounded),
        ("local factor overview", lambda: factor_overview.generate(("diabetes",)).factor_keys == ["diabetes"]),
        ("vision", lambda: "84" in vision.read_image(png, "synthetic.png")),
        ("document OCR", lambda: "84" in triage.transcribe_sheet(png)),
    ]
    if shutil.which("say") and shutil.which("afconvert"):
        checks.append(("audio transcription", speech))
    else:
        print("SKIP audio transcription: synthetic speech tools unavailable")

    failed = False
    for name, check in checks:
        try:
            if not check():
                raise ValueError("unexpected synthetic output")
            print(f"PASS {name}", flush=True)
        except Exception as exc:
            failed = True
            status = getattr(exc, "status_code", None)
            print(f"FAIL {name}: {type(exc).__name__}" + (f" HTTP {status}" if status else ""), flush=True)
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
