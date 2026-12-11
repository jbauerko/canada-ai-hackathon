"""Clinician copilot: a Command A+ tool-use loop over the patient case.

The model never computes a probability itself. Every number comes from a
tool backed by the Stage 1 model, and every guideline statement is grounded in
retrieved passages, which Cohere's native citations link back to (tool results
are returned as documents). The tool trace is returned so the UI can show the
agent's steps.

Tools:
  get_patient_case       demographics, history, measurements, ECG, entries
  get_risk_assessment    score, baseline, trajectory, top drivers, groups
  simulate_scenario      what-if: re-score with hypothetical labs/vitals/ECG
  rank_missing_tests     which missing tests would move the estimate most
  search_guidelines      Embed v5 -> Chroma -> Rerank v5 over the CCS corpus
  translate_for_patient  Cohere translate model, for patient-facing wording
"""
from __future__ import annotations

import json
import logging
import time

import cohere
from cohere.errors import TooManyRequestsError, UnprocessableEntityError

from . import config, ml_tool, rag, translate
from .observations import BY_KEY as OBS_BY_KEY
from .schemas import (
    CopilotCitation,
    CopilotReply,
    CopilotSource,
    CopilotStep,
    CopilotTurn,
    PatientCase,
    WhatIfRequest,
)

logger = logging.getLogger(__name__)

MAX_STEPS = 8
MAX_RETRIES = 3

SYSTEM_PROMPT = """You are a clinical decision-support copilot for emergency physicians assessing
possible acute myocardial infarction (heart attack). You work on ONE patient case through tools.

Rules:
- Every number you state (probabilities, lab values, score changes) must come from a tool result in
  this conversation. Call get_risk_assessment before discussing risk. Never estimate a probability
  yourself.
- The model's probability is a statistical estimate from a model trained on Ontario emergency
  encounters (GEMINI-Vital); present it as decision support, not a diagnosis.
- Ground guideline statements in search_guidelines results (Canadian Cardiovascular Society
  documents). If the guidelines retrieved do not cover something, say so rather than guessing.
- For "what if" questions use simulate_scenario; for "what test next" use rank_missing_tests.
- Lab values use Canadian SI units (troponin ng/L, creatinine umol/L, glucose mmol/L, hemoglobin g/L).
- Be concise and clinically structured (short headings or bullets). Address the clinician unless
  asked to write for the patient; patient-facing text is plain language at a grade-6 reading level,
  and translate_for_patient produces other languages.
- Flag safety-critical findings (e.g. ST elevation, rising troponin) explicitly. Do not call the
  presentation a STEMI or recommend reperfusion (primary PCI or fibrinolysis) unless ST elevation is
  documented; otherwise frame it as possible NSTE-ACS and say what would change the pathway.
- A treatment or test recommendation that no retrieved passage supports must be labelled
  "general practice (not in retrieved guidelines)"; say "per CCS" only for cited passages.
- The evidence-group points are contributions to the model estimate, not test results: keep them
  separate from measured values.
- Call independent tools together in one step (e.g. get_patient_case and get_risk_assessment), and
  prefer one or two specific guideline searches over many generic ones."""

TOOLS = [
    {"type": "function", "function": {
        "name": "get_patient_case",
        "description": "The patient's demographics, documented history, measurements (vitals, labs "
                       "with times), ECG readings, imaging, presenting complaint and note list.",
        "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {
        "name": "get_risk_assessment",
        "description": "Stage 1 model output: calibrated probability of acute MI within 6 hours, "
                       "baseline (average patient), how the estimate evolved by hour, top drivers "
                       "(signed log-odds) and contributions by evidence group (probability points).",
        "parameters": {"type": "object", "properties": {
            "as_of_hours": {"type": "number",
                            "description": "Score with only the evidence available by this hour "
                                           "after presentation (0-6). Omit for now."}}}}},
    {"type": "function", "function": {
        "name": "simulate_scenario",
        "description": "Re-score a hypothetical copy of the case with added results. Use for "
                       "'what if the repeat troponin is X' or 'what if the ECG shows ST "
                       "elevation'. The real case is unchanged.",
        "parameters": {"type": "object", "properties": {
            "observations": {"type": "array", "description": "Hypothetical labs/vitals.",
                             "items": {"type": "object", "properties": {
                                 "key": {"type": "string", "enum": [
                                     "hs_troponin_i", "creatinine", "glucose", "hemoglobin",
                                     "potassium", "sodium", "urea", "wbc", "heart_rate",
                                     "systolic_bp", "diastolic_bp", "respiratory_rate",
                                     "temperature"]},
                                 "value": {"type": "number", "description": "Canonical SI units."},
                                 "time_hours": {"type": "number",
                                                "description": "Hours after presentation the "
                                                               "result is available."}},
                                 "required": ["key", "value"]}},
            "ecg": {"type": "object", "description": "A hypothetical new ECG.", "properties": {
                "time_hours": {"type": "number"},
                "rhythm": {"type": "string", "enum": ["Atrial fibrillation", "Normal sinus",
                                                      "Sinus bradycardia", "Sinus tachycardia"]},
                "st_segment": {"type": "string", "enum": ["Depression", "Elevation", "Normal"]},
                "t_wave": {"type": "string", "enum": ["Inverted", "Nonspecific abnormality",
                                                      "Normal", "Peaked"]},
                "q_wave": {"type": "string", "enum": ["Normal", "Pathological"]}}},
            "as_of_hours": {"type": "number"}}}}},
    {"type": "function", "function": {
        "name": "rank_missing_tests",
        "description": "Tests not yet available, ranked by how much a normal vs abnormal result "
                       "would move the model's estimate (includes a repeat troponin when only "
                       "one has been drawn).",
        "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {
        "name": "search_guidelines",
        "description": "Search Canadian Cardiovascular Society guidelines (STEMI 2019 focused "
                       "update, CCS AMI classification, 2023 antiplatelet update, ACS secondary "
                       "prevention pathway). Returns citable passages.",
        "parameters": {"type": "object", "properties": {
            "query": {"type": "string", "description": "A focused clinical question."}},
            "required": ["query"]}}},
    {"type": "function", "function": {
        "name": "translate_for_patient",
        "description": "Translate patient-facing text (write it in plain English first).",
        "parameters": {"type": "object", "properties": {
            "text": {"type": "string"},
            "language": {"type": "string", "description": "ISO-639-1 code, e.g. hi, pa, fr."}},
            "required": ["text", "language"]}}},
]


# ---------------------------------------------------------------- tools ---

def _case_summary(case: PatientCase) -> dict:
    enc = case.encounter
    return {
        "profile": case.profile.model_dump(),
        "risk_factors_present": [{"factor": f.label, "detail": f.value} for f in case.risk_factors
                                 if f.present],
        "risk_factors_denied": [f.label for f in case.risk_factors if not f.present and f.quote],
        "comorbidities_model_categories": [c.value for c in enc.comorbidities],
        "admission_reasons": [r.value for r in enc.admission_reasons],
        "presenting_complaint": " ".join(c.text for c in enc.complaints) or None,
        "measurements": [{"test": o.label, "value": o.value, "unit": o.unit,
                          "hours_after_presentation": o.time_hours} for o in case.observations],
        "ecgs": [e.model_dump(exclude={"entry_id"}) for e in enc.ecgs],
        "imaging": [i.value for i in enc.imaging],
        "notes": [{"type": e.type.value, "title": e.title} for e in case.entries],
    }


def _risk_summary(risk) -> dict:
    labels = risk.feature_labels
    return {
        "model": risk.model,
        "probability": risk.score,
        "baseline_probability": risk.baseline,
        "as_of_hours": risk.as_of_hours,
        "trajectory": [{"hours": p.hours, "probability": p.score} for p in risk.trajectory],
        "evidence_groups_probability_points": risk.driver_groups,
        "top_drivers": [{"input": labels.get(d.feature, d.feature), "value": d.value,
                         risk.driver_unit: d.contribution} for d in risk.drivers[:10]],
        "missing_evidence": [labels.get(k, k) for k in risk.imputed_fields],
        "caveats": risk.notes,
    }


def _run_tool(name: str, args: dict, case: PatientCase) -> tuple[list[dict], str]:
    """-> (Cohere document list, short human summary for the trace)."""
    if name == "get_patient_case":
        return [_doc("patient_case", _case_summary(case))], "Read the patient case"
    if name == "get_risk_assessment":
        as_of = args.get("as_of_hours")
        risk = case.risk if as_of is None and case.risk is not None else \
            ml_tool.what_if(case, WhatIfRequest(as_of_hours=as_of))
        return ([_doc("risk_assessment", _risk_summary(risk))],
                f"Model estimate {risk.score:.0%} as of {risk.as_of_hours}h")
    if name == "simulate_scenario":
        body = WhatIfRequest(observations=[o for o in args.get("observations") or []
                                           if o.get("key") in OBS_BY_KEY],
                             ecg=args.get("ecg"), as_of_hours=args.get("as_of_hours"))
        # compare like with like: the live model on the unchanged case at the same cutoff
        base = ml_tool.what_if(case, WhatIfRequest(as_of_hours=body.as_of_hours)).score
        risk = ml_tool.what_if(case, body)
        out = _risk_summary(risk)
        out["scenario"] = args
        out["current_probability"] = base
        return [_doc("scenario", out)], f"Simulated scenario: {base:.0%} -> {risk.score:.0%}"
    if name == "rank_missing_tests":
        ranked = ml_tool.missing_inputs(case)
        rows = [{"test": m.label, "probability_if_normal_or_low": m.score_low,
                 "probability_if_abnormal_or_high": m.score_high, "swing": m.swing}
                for m in ranked[:8]]
        return ([_doc("missing_tests", {"ranked_tests": rows})],
                f"Ranked {len(ranked)} missing tests")
    if name == "search_guidelines":
        query = str(args.get("query", ""))[:500]
        passages = rag.retrieve(query, candidates=12, top_n=4)
        docs = [{"id": f"guideline:{p['source']}|{p['section']}|{i}",
                 "data": {"source": p["source"], "section": p["section"], "url": p["url"],
                          "text": p["text"]}} for i, p in enumerate(passages)]
        return ([{"type": "document", "document": d} for d in docs] or
                [_doc("no_results", {"message": "no passages found"})],
                f"Searched guidelines: \"{query}\" ({len(passages)} passages)")
    if name == "translate_for_patient":
        lang = str(args.get("language", "en")).strip().lower()[:2]
        text = str(args.get("text", ""))
        out = translate.translate_texts([text], lang)[0] if text.strip() else ""
        return [_doc("translation", {"language": lang, "text": out})], f"Translated to {lang}"
    return [_doc("error", {"error": f"unknown tool {name}"})], f"Unknown tool {name}"


def _doc(doc_id: str, data: dict) -> dict:
    return {"type": "document", "document": {"id": doc_id, "data": json.loads(json.dumps(data, default=str))}}


# ---------------------------------------------------------------- loop ---

class _InvalidToolCalls(Exception):
    """Cohere rejected every tool call the model generated (HTTP 422)."""


def _chat(client, messages, use_tools: bool):
    """use_tools=False forces a text answer. The tools stay declared (tool_choice NONE): with tool
    calls in the history and no tools declared, Cohere rejects the turn as hallucinated (422)."""
    delay = 2.0
    rejected = 0
    for attempt in range(MAX_RETRIES + 1):
        try:
            kwargs = {"model": config.CHAT_MODEL, "messages": messages, "temperature": 0.2,
                      "tools": TOOLS}
            if not use_tools:
                kwargs["tool_choice"] = "NONE"
            return client.chat(**kwargs)
        except TooManyRequestsError:
            if attempt == MAX_RETRIES:
                raise
            time.sleep(delay)
            delay *= 2
        except UnprocessableEntityError as e:
            # Intermittent: the model emits a call that does not match any tool schema.
            if not use_tools or "HALLUCINATED" not in str(e):
                raise
            rejected += 1
            logger.warning("copilot: Cohere rejected generated tool calls (%d)", rejected)
            if rejected >= 2:
                raise _InvalidToolCalls() from e
    raise AssertionError("unreachable")


def ask(case: PatientCase, history: list[CopilotTurn]) -> CopilotReply:
    client = cohere.ClientV2()
    messages: list = [{"role": "system", "content": SYSTEM_PROMPT}]
    messages += [{"role": t.role, "content": t.content} for t in history]
    steps: list[CopilotStep] = []
    sources: dict[str, dict] = {}
    response = None
    for step in range(MAX_STEPS + 1):
        try:
            response = _chat(client, messages, use_tools=step < MAX_STEPS)
        except _InvalidToolCalls:
            # answer from what the tools have returned so far
            response = _chat(client, messages, use_tools=False)
            steps.append(CopilotStep(tool="(answer)", arguments={}, plan=None,
                                     summary="Answered without further tool calls after an "
                                             "invalid tool call was rejected"))
            break
        msg = response.message
        if not msg.tool_calls:
            break
        messages.append(msg.model_dump(exclude_none=True))
        for tc in msg.tool_calls:
            try:
                args = json.loads(tc.function.arguments or "{}")
            except json.JSONDecodeError:
                args = {}
            try:
                docs, summary = _run_tool(tc.function.name, args, case)
            except Exception as e:  # a failing tool is reported to the model, not raised
                logger.exception("copilot tool %s failed", tc.function.name)
                docs, summary = [_doc("error", {"error": str(e)})], f"{tc.function.name} failed"
            for d in docs:
                sources[d["document"]["id"]] = d["document"]["data"]
            steps.append(CopilotStep(tool=tc.function.name, arguments=args, summary=summary,
                                     plan=msg.tool_plan))
            messages.append({"role": "tool", "tool_call_id": tc.id, "content": docs})
    text = "".join(getattr(b, "text", "") for b in (response.message.content or [])
                   if b.type == "text").strip()
    citations = []
    for c in response.message.citations or []:
        cited = []
        for s in c.sources or []:
            sid = getattr(s, "id", None) or ""
            # tool-result sources carry the document id inside tool_output
            out = getattr(s, "tool_output", None) or getattr(s, "document", None) or {}
            sid = out.get("id", sid) if isinstance(out, dict) else sid
            data = sources.get(sid, out if isinstance(out, dict) else {})
            cited.append(CopilotSource(
                id=sid, kind="guideline" if sid.startswith("guideline:") else "tool",
                source=data.get("source"), section=data.get("section"), url=data.get("url") or None,
                excerpt=(data.get("text") or "")[:600] if sid.startswith("guideline:") else None))
        citations.append(CopilotCitation(start=c.start, end=c.end, text=c.text, sources=cited))
    return CopilotReply(answer=text, citations=citations, steps=steps, model=config.CHAT_MODEL)
