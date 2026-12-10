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
    main.py         FastAPI app shell + CORS (/health works)
    schemas.py      TODO: contracts (features, case, risk result, stages)
    agent.py        TODO: Cohere extraction + cited synthesis
    ml_tool.py      TODO: Stage 1 model tool (loads exported artifact)
    case_store.py   TODO: case state + stage machine
    rag.py          Guideline RAG: chunk -> Embed v5 index (Chroma) -> Rerank v5
  data/guidelines/  CCS corpus dev seeds (see its README; copyright CCS/CJC)
  scripts/smoke_test.py   Handbook §5.2 API verification (passes)
frontend/   Next.js (TypeScript + Tailwind, Turbopack) — create-next-app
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
