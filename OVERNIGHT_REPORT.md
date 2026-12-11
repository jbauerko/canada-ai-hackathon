# Overnight report: Cohere integration check and backend hardening (Dec 11)

Nothing is committed. All changes are uncommitted edits in the working tree. My changes alone, separate from the
uncommitted work that was already there, are in `OVERNIGHT_CHANGES.patch` at the repo root (17 files).

**Someone else was editing the repo during the night**, around 08:35 UTC: `review_queue.py`, `outcomes.py`, the
demo patients, `make_cohere_patients.py`, `docs/review-queue.md` and the frontend. I left all of those alone. I
checked that their work and mine sit together cleanly: the suite (160 tests, including theirs) passes.

## Result

`backend/scripts/live_check.py` calls every Cohere-backed HTTP route on a running server with a synthetic
patient. Run against live Cohere at the end of the night, it passed **19/19 checks**, twice in a row. The first runs had
2 real failures, and the existing smoke test had 1:

| Route | Before | After | Latency (live) |
|---|---|---|---|
| `GET /cases/{id}/guidance` (Embed → Chroma → Rerank → Command A+) | **502 every time** (`MAX_TOKENS`) | PASS, 4–5 verbatim citations | 10–12 s |
| `POST /cases/{id}/brief` | **502** (`MAX_TOKENS`), then a false hallucination flag | PASS | 1.3 s |
| `POST /transcribe` with silence | 200, text **"Thank you."** (invented) | 422 "No speech detected", no Cohere call | 0 s |
| `/intake-parse`, `/entry-parse`, `/triage-map`, `/triage-parse` (Parse), `/vision`, `/translate` ×2 | PASS | PASS | 0.2–7 s |
| `POST /cases`, `POST /cases/{id}/entries` | PASS, but quotes were never checked | PASS, every stored quote verified in the note | 5 s |
| `GET /review-queue?rerank=true` | PASS (Rerank applied when ≥ 2 eligible) | PASS | 0.3 s |
| **New:** triage free text → model vocabulary → local models | the model received no complaint category and no comorbidities | Shortness of breath + Sweating; Diabetes, CKD, PVD | 17 s incl. scoring |
| **New:** `POST /cases/{id}/evidence-draft` → reviewed evidence → rescore | did not exist | troponin 61→212 + ECG drafted, confirmed, rescored | 4 s + scoring |

All 159 unit tests pass offline (136 before, plus 23 new ones in `tests/test_cohere_kit.py`). `scripts/smoke_test.py`
now passes every check; guidance used to fail.

**The number for the demo:** take the same synthetic patient (67M, "SOB", diaphoretic, T2DM, CKD 3a, PAD).
With exact matching only, the embedding model scored **7.9%**, under the 10% investigate threshold. With the
Cohere vocabulary mapping it scored **20.5%**. After the note's troponin rise and ECG were drafted by Cohere and
confirmed, it scored **67.8%**. The narrow model (blind to ECG and troponin) stayed at 29.9%, as designed.

## What I changed, and why

1. **Thinking budgets (the two 502s).** `command-a-plus-05-2026` always reasons, and it refuses
   `thinking: disabled`. Its thinking tokens count against `max_tokens`, so guidance (1800) and brief (500) ran
   out before writing their answers. Each call now gives thinking a bounded budget plus its own room to answer
   (`guidance.THINKING_BUDGET`, `patient_brief.THINKING_BUDGET`). Every other structured call now defaults to a
   2,048-token thinking budget (`cohere_kit.extract.DEFAULT_THINKING`): one live risk-factor extraction thought
   for 32 s, hit its token limit and returned a 502. Set `COHERE_THINKING_BUDGET=0` in the environment if you
   switch to a model without reasoning. I tried turning thinking off for the brief on the fast model, but it then
   copied the prompt's example age ("68-year-old") instead of the patient's, so thinking stays on.
2. **Quote provenance (`cohere_kit/grounding.py`, `agent.ground`).** The store treated `quote` as evidence but
   never checked it against the note. Each quote is now found in the note before it is stored, and the stored
   quote is the note's own span. Whitespace, typographic quotes and dashes, and case are tolerated; a paraphrase
   is not. A quote that isn't in the note is dropped, and its factor counts as not mentioned. Guidance citations
   use the same matcher.
3. **Extraction repair turn (`cohere_kit/extract.py`).** If a structured reply fails JSON or Pydantic validation,
   the model gets one retry that sees its reply and the exact errors. A second failure is still a 502. Extra
   keyword arguments (such as `thinking`) are passed through.
4. **Rerank v5 relevant spans (`cohere_kit/rerank.py`, `rag.retrieve(spans=True)`).** Guidance asks Rerank for
   each passage's most relevant spans. A span is a character-offset slice, so it is verbatim by construction. When
   the model paraphrases a quote, a span that holds 70% or more of the quote's words is cited instead of dropping
   the citation. If an account or model rejects `relevant_spans`, the code falls back to a plain rerank once and
   remembers that.
5. **Guideline index freshness (`rag.ensure_index`).** The index used to skip rebuilding whenever it was
   non-empty, so changing the embed model or corpus silently queried vectors from the wrong space. It now records
   a fingerprint (embed model + every chunk) and rebuilds when that changes. New vectors are computed before the
   old collection is dropped, so a failed rebuild keeps serving the old index. Your existing index was adopted
   without re-embedding. Recall is wider (8 → 30 candidates before Rerank).
6. **Triage vocabulary mapping (`app/vocabulary.py`, the biggest demo gap).** Exact string matching mapped
   "SOB", "Type 2 diabetes mellitus (HbA1c 8.1%)", "CKD stage 3a" and "PAD" to nothing. Exact matches still go
   first, then one enum-constrained Cohere call maps the rest. Each mapped reason must quote its evidence from the
   record, and each comorbidity must name a listed history item. Denied symptoms are not mapped. On failure, exact
   matches are used alone. The call runs in parallel with the note's risk-factor extraction, so creating a chart
   is no slower.
7. **Evidence drafts (`app/evidence_draft.py`, `POST /cases/{id}/evidence-draft`).** Cohere reads labs and ECG
   findings from a note into the exact reviewed-evidence shape. Nothing is saved. Every quote is checked as
   verbatim. Lab values must appear in their quote and are converted to the model's unit (troponin ng/mL→ng/L,
   creatinine mg/dL→µmol/L, Hb g/dL→g/L, glucose mg/dL→mmol/L). "No ST elevation" leaves the ST segment unknown
   instead of setting it to Normal. Times are filled only from "at 3 h" or a clock time. Anything that fails a
   check is returned in `rejected` with a reason. **The frontend isn't wired to this yet:** the
   `ReviewedEvidence` form could call it to prefill (see next steps).
8. **Silence guard (`transcribe.is_silent`).** A 16-bit WAV with no sample above about -40 dBFS is refused with a
   422 before any call.
9. **Prompt fixes found by live runs:**
   - extraction now treats dyslipidemia as hyperlipidemia (it was inconsistent);
   - "drinks alcohol rarely" is no longer counted as an alcohol-use risk factor;
   - smoking counts current and former smokers;
   - the brief's hallucination check no longer flags a family-history MI as a prior MI.
10. **Docs:** `docs/api-contract.md` (new route, provenance, silence, vocabulary mapping, thinking, spans) and
    `README.md` (new modules and the live check).

## How to verify in the morning (about 3 minutes)

```bash
cd backend && source .venv/bin/activate
python -m unittest discover -s tests                     # 160 tests, offline
uvicorn app.main:app --port 8000                         # terminal 1
python scripts/live_check.py                             # terminal 2: 19 checks, ~2-3 min, ~25 Cohere calls
python scripts/live_check.py --only " -> "               # just the note -> model -> rescore chain
```

`live_check` creates two synthetic patients in your configured database and deletes them at the end. To keep
`demo.sqlite3` clean, point `DATABASE_PATH` at a copy for the run.

## Open issues I did not fix

- **Guidance can still recommend smoking-cessation drugs to a former smoker.** A prompt rule was added and it
  still happened once. A fix is to drop former-smoker facts from the retrieval query, or to pass "former" as a
  hard constraint.
- **Guidance only ever retrieved the ACS secondary-prevention pathway.** Neither the STEMI focused update nor the
  AMI classification surfaced for these factors. For an acute-MI demo, consider a second retrieval with
  `purpose="acute_assessment"` once a troponin or ECG is on record.
- **The fast model (`north-internal-experimental`) is not fully deterministic at temperature 0.** In one of four
  runs it skipped "Sweating". Grounding and checks keep outputs safe, but they can vary between runs.
- **A stray `backend/.chroma_db/chroma.sqlite3-journal`** was left by a failed open from the Linux test VM (Chroma
  can't use SQLite on the mounted folder). SQLite rolls it back automatically the next time the app opens the
  index on your Mac. All my index tests ran on a copy.
- Out of scope: the frontend prefill for evidence drafts, and frontend error messages for the new 422 (silence).

## Where Cohere could be used better next

1. **Wire the evidence-draft prefill into `ReviewedEvidence.tsx`.** This closes the note → model loop in the UI
   with a human confirming each value. It's the strongest "Use of Cohere" and clinical-impact story.
2. **Show Rerank's relevant spans as highlights** inside each guidance passage. The data is already returned by
   `rag.retrieve(spans=True)`.
3. **Use Embed v5 for patient-similarity search** (only on synthetic data on the laptop, never inside HDN).
4. **Translate the evidence and brief with `north-small-translate`** in the same batched path as the UI (already
   supported).
