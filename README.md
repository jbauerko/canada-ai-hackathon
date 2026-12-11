# MI Risk Assessment — Canada–India AI Hackathon

Second Look is an ED review queue for patients with possible acute myocardial
infarction. It shows the latest local model estimate and the recorded evidence
that contributed to it. Cohere Rerank helps order eligible synthetic cases
within clinician-defined priority. Clinicians control escalation and review
status. See the [review queue workflow and evaluation](docs/review-queue.md).

## Layout

```
backend/    FastAPI + Cohere (Python 3.12)
  app/
    config.py       Env-var configuration (.env)
    schemas.py      Contract types + 10-key risk-factor taxonomy
    agent.py        Cohere extraction: structured JSON + provenance quotes (checked against the note) + note language
    vocabulary.py   Triage free text -> the model's admission-reason/comorbidity vocabulary (exact, then grounded Cohere mapping)
    evidence_draft.py  Note -> lab/ECG drafts in the reviewed-evidence shape (verbatim quotes, unit conversion)
    ml_tool.py      Mock Stage 1 scorer (real artifact swaps in, same shape)
    db.py           SQLite: connections, versioned checksummed migrations, integrity checks
    case_store.py   SQLite case store: atomic writes, merge rules (quotes = evidence), patient search
    hdn_schema.py   The raw schema the models were trained on: vocabularies, units, RawRecord
    gemmi_mapping.py Maps one synthetic-dataset encounter into that raw schema (nothing guessed)
    importer.py     Imports a GEMMI-shaped synthetic cohort (CSV tables) as patients, raw tables included
    model_input.py  Dumps the database's raw tables to the CSV files the kit reads (no mapping)
    predictions.py  Parses the runner's output files into stored predictions
    flags.py        Binary calls and the narrow-vs-embedding disagreement flag (two configurable thresholds)
    evaluation.py   Aggregate accuracy against ground-truth outcomes (never stored)
    main.py         Case API per docs/api-contract.md (patients -> cases -> entries -> risk)
    rag.py          Guideline RAG: chunk -> Embed v5 index (Chroma) -> Rerank v5
    guidance.py     Command+ context card: RAG passages -> cited narrative;
                    citations machine-validated verbatim, score never sent
    transcribe.py   Cohere Transcribe: audio -> text (POST /transcribe, dictation)
    vision.py       Command+ vision: ECG/lab photo -> text (POST /vision, photo intake)
    translate.py    Cohere translation: batched display text -> target locale (POST /translate)
    alerting.py     SMS alerting (Twilio): threshold rule -> on-call texts (GET /cases/{id}/alerts)
  data/guidelines/  CCS corpus dev seeds (see its README; copyright CCS/CJC)
  scripts/smoke_test.py   Handbook §5.2 API verification (passes)
  scripts/live_check.py   Live end-to-end check of every Cohere-backed HTTP route against a running server
                          (synthetic patient; provenance, citations, note -> model -> rescore). ~2 min
  scripts/import_synthetic.py   Load the synthetic cohort into the patient database (idempotent)
  scripts/score_patients.py     Run the models on every imported patient, store predictions and cache the flags, report accuracy
  scripts/recompute_flags.py    Re-cache the disagreement flags after changing INVESTIGATE_THRESHOLD or DISAGREEMENT_MARGIN
  tests/          Database, import and API tests (python -m unittest discover -s tests)
  model/          Second Look models (embedding, embedding-narrow) and their runner (run_models.py)
frontend/   Next.js patient profile UI in the printed-chart design system
  (DESIGN.md; shared primitives in components/chart.tsx): patient sidebar
  with search, risk-first profile, dictation + ECG/lab photo intake, mock
  fallback; i18n in en/fr/hi/pa via lib/i18n + POST /translate
```

## Quick start

```powershell
# Backend
cd backend
python -m venv .venv; .\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env   # then paste your CO_API_KEY
.\.venv\Scripts\uvicorn.exe app.main:app --reload --port 8000

# Frontend
cd frontend
npm install
npm run dev   # http://localhost:3000
```

API docs at http://localhost:8000/docs.

## Patient database

The app opens the checked-in `backend/data/demo.sqlite3` by default. It contains 100 synthetic patients and stored predictions. The bundled `backend/data/demo_labels/labels_train.csv` supplies the processed queue and outcome reveal. Each clone starts with the same snapshot and stores its own edits locally.

Set `DATABASE_PATH` to open a different database. To import and score the separate 15,000-encounter synthetic cohort, set it to the local `patients.sqlite3` before running the scripts and starting the app:

```bash
cd backend
export DATABASE_PATH=./data/patients.sqlite3
export SYNTHETIC_DATA_DIR=/path/to/gemmi_synth_fresh2   # the dataset folder (CSV tables + label files)
python scripts/import_synthetic.py            # safe to re-run; skips patients already present
                                              # (a database from before schema v3 loses its imported patients on
                                              # upgrade: they are derived data, so just run this again)
python scripts/score_patients.py              # both models, all cutoff hours; stores predictions, prints accuracy
python -m unittest discover -s tests          # database, import and API tests
```

The model runner (both `score_patients.py` and the live rescore behind the UI) needs its own
requirements — `pip install -r model/requirements.txt` (pandas, xgboost, scikit-learn, onnxruntime;
the versions the models were trained with). On macOS, xgboost also needs OpenMP: `brew install libomp`.
`score_patients.py` needs the model artifacts in `backend/model/models/` and downloads BGE-large on first
use (about 1.3 GB). It stores every model's prediction for every patient and cutoff hour; the case and
patient list show the `embedding` and `embedding-narrow` models side by side (embedding first). The ground-truth outcome is used only for the printed
accuracy report (`backend/model/output/accuracy_report.json`, aggregates only) and is never stored. The same run also scores every patient with the unmasked baseline (`base-unmasked`), stored with the other models'
predictions and drawn only as muted "comparison only" bars in the trend chart, with cohort-wide percentages kept in
`backend/model/benchmarks/`.
