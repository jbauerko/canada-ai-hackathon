"""Live end-to-end check of every Cohere-backed HTTP endpoint, against a running backend.

    uvicorn app.main:app --port 8000          # in one terminal (needs CO_API_KEY in .env)
    python scripts/live_check.py              # in another; --base http://127.0.0.1:8000 by default

Synthetic inputs only (an invented patient, generated images). Each check prints PASS/FAIL, latency and what
was verified: response schema, provenance (every stored risk-factor quote appears in the note it came from),
citation markers that match the citation list, and no invented numbers. The patient it creates is deleted at
the end. About 15-20 Cohere calls in total. Exit code 1 when any check fails.
"""
from __future__ import annotations

import argparse
import io
import re
import struct
import sys
import time
import wave
from pathlib import Path

import httpx

BACKEND = Path(__file__).resolve().parents[1]

NOTE = """Patient: Rowan Test-Synthetic
Age: 67  Sex: Male
Reason for admission: shortness of breath and sweating since this morning
History of presenting illness: 67-year-old man with two hours of exertional dyspnea and diaphoresis.
He denies chest pain. No syncope.
Past medical history: Type 2 diabetes mellitus (HbA1c 8.1%), hypertension, dyslipidemia,
chronic kidney disease stage 3a.
Medications: metformin 1000 mg twice daily, ramipril 10 mg daily, atorvastatin 40 mg daily.
Allergies: none known.
Social history: former smoker, quit 10 years ago (30 pack-years); drinks alcohol rarely.
Family history: father had a myocardial infarction at 58.
Vitals: BP 158/94 mmHg, HR 102/min, RR 22/min, SpO2 94% on room air, T 36.9 C.
"""
FOLLOW_UP = """Repeat high-sensitivity troponin I 212 ng/L at 3 h (initial 61 ng/L).
ECG: sinus tachycardia, new T-wave inversion in V4-V6, no ST elevation."""
TRIAGE_TEXT = """TRIAGE ASSESSMENT
Date: 2026-12-11  Time: 08:15
Name: Rowan Test-Synthetic   Age: 67   Sex: M
Chief complaint: shortness of breath
BP 158/94   HR 102   RR 22   SpO2 94%   Temp 36.9 C
CTAS: 2"""


def png(text: str) -> bytes:
    from PIL import Image, ImageDraw, ImageFont
    image = Image.new("RGB", (1100, 60 + 46 * text.count("\n")), "white")
    ImageDraw.Draw(image).multiline_text((24, 24), text, fill="black", font=ImageFont.load_default(size=32), spacing=12)
    with io.BytesIO() as buffer:
        image.save(buffer, format="PNG")
        return buffer.getvalue()


def silent_wav(seconds: float = 1.5, rate: int = 16_000) -> bytes:
    with io.BytesIO() as buffer:
        with wave.open(buffer, "wb") as out:
            out.setnchannels(1), out.setsampwidth(2), out.setframerate(rate)
            out.writeframes(struct.pack("<h", 0) * int(seconds * rate))
        return buffer.getvalue()


class Checker:
    def __init__(self, base: str, timeout: float, only: str | None = None):
        self.http = httpx.Client(base_url=base, timeout=timeout)
        self.only = only
        self.failed = 0
        self.rows: list[tuple[str, str, float, str]] = []

    def run(self, name, fn):
        if self.only and self.only.casefold() not in name.casefold() and not name.startswith("DELETE"):
            return
        started = time.monotonic()
        try:
            detail = fn() or ""
            status = "PASS"
        except Exception as exc:  # report and continue: one broken endpoint must not hide the others
            self.failed += 1
            status, detail = "FAIL", f"{type(exc).__name__}: {str(exc)[:300]}"
        elapsed = time.monotonic() - started
        self.rows.append((status, name, elapsed, detail))
        print(f"{status} {name:<28} {elapsed:5.1f}s  {detail}", flush=True)

    def ok(self, response: httpx.Response) -> dict | list:
        if response.status_code != 200:
            raise AssertionError(f"HTTP {response.status_code}: {response.text[:300]}")
        return response.json()


def expect(condition, message):
    if not condition:
        raise AssertionError(message)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--base", default="http://127.0.0.1:8000")
    parser.add_argument("--audio", type=Path, help="a short spoken WAV/MP3 to transcribe (default: 1.5 s of silence)")
    parser.add_argument("--timeout", type=float, default=90)
    parser.add_argument("--only", help="run only the checks whose name contains this text")
    parser.add_argument("--score-wait", type=float, default=120, help="seconds to wait for local model scoring")
    args = parser.parse_args()
    c = Checker(args.base, args.timeout, args.only)
    state: dict = {}

    c.run("health", lambda: expect(c.ok(c.http.get("/health"))["ok"], "not ok"))

    def intake():
        body = c.ok(c.http.post("/intake-parse", json={"text": NOTE}))
        expect(body["age"] == 67 and body["sex"] == "male", f"age/sex {body['age']}/{body['sex']}")
        expect(any("diabetes" in item.lower() for item in body["medical_history"]), "diabetes missing")
        expect(len(body["medications"]) >= 3, "medications missing")
        return f"{len(body['medical_history'])} history items, {len(body['medications'])} meds"
    c.run("POST /intake-parse", intake)

    def entry():
        body = c.ok(c.http.post("/entry-parse", json={"text": FOLLOW_UP}))
        expect(any("212" in item for item in body["lab_results"]), f"troponin missing: {body['lab_results']}")
        expect(body["ecg_findings"] and "inversion" in body["ecg_findings"].lower(), "ECG missing")
        return f"labs={body['lab_results']}"
    c.run("POST /entry-parse", entry)

    def triage_map():
        body = c.ok(c.http.post("/triage-map", json={"text": TRIAGE_TEXT}))
        intake = body.get("intake") or {}
        expect(intake.get("heart_rate") == 102 and intake.get("systolic_bp") == 158, f"vitals {intake}")
        return f"assessed_at={intake.get('assessed_at_local')}"
    c.run("POST /triage-map", triage_map)

    def triage_parse():
        body = c.ok(c.http.post("/triage-parse", files={"file": ("sheet.png", png(TRIAGE_TEXT), "image/png")}))
        expect("158/94" in body["source_text"] or "158" in body["source_text"], "OCR lost the BP")
        expect(body.get("intake") is not None, "field mapping failed (intake is null)")
        return f"{len(body['source_text'])} chars OCR'd"
    c.run("POST /triage-parse (Parse)", triage_parse)

    def vision():
        body = c.ok(c.http.post("/vision", files={"file": ("ecg.png", png(FOLLOW_UP), "image/png")}))
        expect("212" in body["text"], "value not transcribed")
        return f"{len(body['text'])} chars"
    c.run("POST /vision", vision)

    def transcribe():
        audio = args.audio.read_bytes() if args.audio else silent_wav()
        name = args.audio.name if args.audio else "silence.wav"
        response = c.http.post("/transcribe", files={"file": (name, audio)}, data={"language": "en"})
        expect(response.status_code in (200, 422) if not args.audio else response.status_code == 200,
               f"HTTP {response.status_code}: {response.text[:200]}")
        return f"HTTP {response.status_code} {response.text[:80]}"
    c.run("POST /transcribe", transcribe)

    def translate_one():
        body = c.ok(c.http.post("/translate", json={"texts": ["Heart rate 102/min."], "target_language": "fr"}))
        expect("102" in body["translations"][0], "number lost")
        return f"{body['model']}: {body['translations'][0]}"
    c.run("POST /translate (single)", translate_one)

    def translate_batch():
        texts = ["Heart rate 102/min.", "No chest pain reported.", "Troponin I 212 ng/L."]
        body = c.ok(c.http.post("/translate", json={"texts": texts, "target_language": "hi"}))
        expect(len(body["translations"]) == 3 and "212" in body["translations"][2], "batch incomplete")
        return body["model"]
    c.run("POST /translate (batch)", translate_batch)

    def create():
        case = c.ok(c.http.post("/cases", json={"intake_note": NOTE}))
        state["case"] = case["case_id"]
        present = {f["key"] for f in case["risk_factors"] if f["present"]}
        for factor in case["risk_factors"]:
            if factor["quote"]:
                expect(factor["quote"] in NOTE, f"quote not in note: {factor['key']}: {factor['quote']!r}")
        expect({"diabetes", "hypertension", "ckd", "hyperlipidemia", "smoking", "family_history_cad"} <= present, f"missed factors, got {sorted(present)}")
        expect(case["profile"]["age"] == 67, "age not extracted")
        return f"present={sorted(present)}; all quotes verbatim"
    c.run("POST /cases (extraction)", create)

    def add_note():
        expect("case" in state, "no case created")
        case = c.ok(c.http.post(f"/cases/{state['case']}/entries",
                                json={"type": "lab", "title": "Repeat troponin", "content": FOLLOW_UP}))
        expect(len(case["entries"]) == 2, "entry not stored")
        return "entry stored"
    c.run("POST /cases/{id}/entries", add_note)

    def evidence():
        expect("case" in state, "no case created")
        body = c.ok(c.http.post(f"/cases/{state['case']}/evidence-draft", json={"text": FOLLOW_UP}))
        troponin = [lab["value"] for lab in body["labs"] if lab["test_name"] == "High-sensitivity troponin I"]
        expect(212 in troponin, f"troponin draft missing: {body['labs']}")
        expect(all(lab["quote"] in FOLLOW_UP for lab in body["labs"]), "draft quote not in the note")
        ecg = body["ecgs"][0]["findings"] if body["ecgs"] else {}
        expect(ecg.get("t_wave") == "Inverted" and "st_segment" not in ecg, f"ECG draft {ecg}")
        return f"troponin={troponin} ecg={ecg} rejected={len(body['rejected'])}"
    c.run("POST /cases/{id}/evidence-draft", evidence)

    def guidance():
        expect("case" in state, "no case created")
        body = c.ok(c.http.get(f"/cases/{state['case']}/guidance"))
        markers = {int(m) for m in re.findall(r"\[(\d+)\]", body["narrative"])}
        expect(body["citations"], "no citations survived validation")
        expect(markers <= set(range(1, len(body["citations"]) + 1)), f"dangling markers {markers}")
        expect(not re.search(r"probabilit|risk score|\d+\s*% (risk|chance|probability)", body["narrative"], re.I),
               f"mentions a score: {body['narrative']}")
        return (f"{len(body['citations'])} citations ("
                + "; ".join(f"{x['source']} {x['section']}" for x in body["citations"]) + f") | {body['narrative'][:200]}")
    c.run("GET /cases/{id}/guidance (RAG)", guidance)

    def brief():
        expect("case" in state, "no case created")
        body = c.ok(c.http.post(f"/cases/{state['case']}/brief"))
        invented = set(re.findall(r"\d+", body["text"])) - set(re.findall(r"\d+", NOTE))
        expect(not invented, f"invented numbers {invented}")
        return body["text"]
    c.run("POST /cases/{id}/brief", brief)


    def queue():
        # The demo cohort lives on a simulated clock. Find a moment when at least two patients wait with a current
        # estimate (local order, no Cohere call), then ask for the Cohere-reranked queue at that moment.
        from datetime import datetime, timedelta
        clock = c.ok(c.http.get("/simulation-clock"))
        params = {"rerank": "false", "limit": 20}
        if clock.get("starts_at") and clock.get("ends_at"):
            at, end = (datetime.fromisoformat(clock[k].replace("Z", "+00:00")) for k in ("starts_at", "ends_at"))
            while at <= end:
                local = c.ok(c.http.get("/review-queue", params={**params, "as_of": at.isoformat()}))
                if sum(item["waiting"] and item["estimate_status"] == "current" for item in local["items"]) >= 2:
                    params["as_of"] = at.isoformat()
                    break
                at += timedelta(minutes=30)
        body = c.ok(c.http.get("/review-queue", params={**params, "rerank": "true"}))
        expect("as_of" not in params or body["ranking"] == "cohere", f"rerank not applied: {body['ranking']}")
        return f"ranking={body['ranking']} reranked={body['reranked_count']} total={body['total']}"
    c.run("GET /review-queue?rerank", queue)

    def triage_to_model():
        # The Stage 2 bridge: free-text triage -> Cohere vocabulary mapping -> raw HDN tables -> local models.
        from datetime import datetime, timedelta, timezone
        assessed = (datetime.now(timezone.utc) - timedelta(hours=4)).replace(microsecond=0).isoformat()
        state["presented"] = assessed
        triage = {"assessed_at": assessed, "complaint": "SOB since this morning",
                  "narrative": "Diaphoretic and short of breath on exertion. Denies chest pain.",
                  "medical_history": ["Type 2 diabetes mellitus (HbA1c 8.1%)", "Hypertension", "CKD stage 3a",
                                      "Peripheral arterial disease"],
                  "systolic_bp": 158, "diastolic_bp": 94, "heart_rate": 102, "respiratory_rate": 22,
                  "temperature_c": 36.9, "oxygen_saturation": 94}
        case = c.ok(c.http.post("/cases", json={"intake_note": NOTE, "triage": triage}))
        state["triage_case"] = case["case_id"]
        deadline = time.monotonic() + args.score_wait
        status = {}
        while time.monotonic() < deadline:
            status = c.ok(c.http.get(f"/cases/{case['case_id']}/score-status"))
            if status["status"] in ("ready", "failed"):
                break
            time.sleep(2)
        snap = c.http.get(f"/cases/{case['case_id']}/snapshot")
        mapped = snap.json() if snap.status_code == 200 else {}
        expect({"Diabetes", "Chronic kidney disease", "Peripheral vascular disease"} <= set(mapped.get("comorbidities", [])),
               f"comorbidities not mapped: {mapped.get('comorbidities')} (snapshot HTTP {snap.status_code})")
        expect({"Shortness of breath", "Sweating"} <= set(mapped.get("admission_reasons", [])),
               f"reasons not mapped: {mapped.get('admission_reasons')}")
        expect("Chest discomfort" not in mapped.get("admission_reasons", []), "a denied symptom was mapped")
        expect(status.get("status") == "ready", f"local scoring {status}")
        scores = {p["model"]: round(p["probability"], 3) for p in mapped.get("predictions", []) if p.get("probability") is not None}
        expect(scores, "no model predictions")
        state["scores"] = scores
        return f"reasons={mapped['admission_reasons']} comorbidities={mapped['comorbidities']} scores={scores}"
    c.run("triage -> vocab -> model", triage_to_model)

    def wait_ready(case_id, revision_after=0):
        deadline = time.monotonic() + args.score_wait
        status = {}
        while time.monotonic() < deadline:
            status = c.ok(c.http.get(f"/cases/{case_id}/score-status"))
            if status["status"] in ("ready", "failed") and (status["revision"] or 0) > revision_after:
                break
            time.sleep(2)
        return status

    def evidence_to_rescore():
        # Note -> Cohere evidence draft -> clinician-confirmed reviewed evidence -> local rescoring.
        from datetime import datetime, timedelta
        expect("scores" in state, "triage case was not scored")
        case_id = state["triage_case"]
        presented = datetime.fromisoformat(state["presented"])
        drafts = c.ok(c.http.post(f"/cases/{case_id}/evidence-draft", json={"text": FOLLOW_UP}))
        before = c.ok(c.http.get(f"/cases/{case_id}/score-status"))["revision"]
        saved = 0
        for index, lab in enumerate(drafts["labs"]):
            collected = datetime.fromisoformat(lab["collected_at"]) if lab["collected_at"] else presented + timedelta(hours=1)
            evidence = {"kind": "lab", "result_id": f"live-check-{index}", "test_name": lab["test_name"],
                        "value": lab["value"], "collected_at": collected.isoformat(),
                        "resulted_at": (collected + timedelta(minutes=40)).isoformat()}
            c.ok(c.http.post(f"/cases/{case_id}/reviewed-evidence", json=evidence))
            saved += 1
        for ecg in drafts["ecgs"]:
            performed = datetime.fromisoformat(ecg["performed_at"]) if ecg["performed_at"] else presented + timedelta(minutes=15)
            c.ok(c.http.post(f"/cases/{case_id}/reviewed-evidence",
                             json={"kind": "ecg", "performed_at": performed.isoformat(), "findings": ecg["findings"]}))
            saved += 1
        status = wait_ready(case_id, before)
        expect(status.get("status") == "ready", f"rescoring {status}")
        snap = c.ok(c.http.get(f"/cases/{case_id}/snapshot"))
        after = {p["model"]: round(p["probability"], 3) for p in snap["predictions"] if p.get("probability") is not None}
        return f"{saved} drafts confirmed; scores {state['scores']} -> {after}"
    c.run("evidence draft -> rescore", evidence_to_rescore)

    for key in ("case", "triage_case"):
        if key in state:
            c.run(f"DELETE {key} (cleanup)", lambda key=key: expect(c.ok(c.http.delete(f"/cases/{state[key]}"))["ok"], "not deleted"))

    print(f"\n{len(c.rows) - c.failed}/{len(c.rows)} passed; slowest: "
          + ", ".join(f"{name} {t:.1f}s" for _, name, t, _ in sorted(c.rows, key=lambda r: -r[2])[:3]))
    return int(bool(c.failed))


if __name__ == "__main__":
    sys.exit(main())
