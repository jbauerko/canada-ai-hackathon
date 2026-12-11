# MI Risk Assessment — Canada–India AI Hackathon

Stage 2 application: an explainable heart-attack risk system. Patient
information arrives in three clinical stages — **A: risk factors/demographics →
B: reason for arrival → C: diagnostic tests** — and the system re-scores after
each, showing the risk estimate and confidence interval evolving as evidence
accumulates.

## Layout

```
backend/    FastAPI + Cohere (Python 3.12)
  app/
    config.py       Env-var configuration (.env)
    schemas.py      Contract types + 10-key risk-factor taxonomy
    agent.py        Cohere extraction: structured JSON + provenance quotes + note language
    ml_tool.py      Mock Stage 1 scorer (real artifact swaps in, same shape)
    case_store.py    SQLite case store: merge rules (quotes = evidence)
    main.py         Case API per docs/api-contract.md (intake -> entries -> risk)
    rag.py          Guideline RAG: chunk -> Embed v5 index (Chroma) -> Rerank v5
    guidance.py     Command+ context card: RAG passages -> cited narrative;
                    citations machine-validated verbatim, score never sent
    transcribe.py   Cohere Transcribe: audio -> text (POST /transcribe, dictation)
    vision.py       Command+ vision: ECG/lab photo -> text (POST /vision, photo intake)
    translate.py    Cohere translation: batched display text -> target locale (POST /translate)
  data/guidelines/  CCS corpus dev seeds (see its README; copyright CCS/CJC)
  scripts/smoke_test.py   Handbook §5.2 API verification (passes)
frontend/   Next.js patient profile UI (growing profile, risk panel, mock
  fallback, dictation + ECG/lab photo intake; i18n in en/fr/hi/pa via
  lib/i18n + POST /translate)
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
